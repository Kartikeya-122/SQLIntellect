"""Extract checkable FACTS from a SQL statement's syntax tree.

The deterministic hallucination checks (grounding, coverage) never ask the model what its
SQL does; they read the parse tree. "Which columns does this touch? Which literal values
does it compare against? Is there a time window? Is anything aggregated?" are questions
a parser answers exactly, for free, in microseconds.

Honest limits: column resolution is best-effort. A qualified column (i.opened_at) is
resolved through the table aliases; an unqualified one is attributed to EVERY table in
the query that has a column of that name (over-inclusive on purpose: for "did the SQL
touch incidents.state?" a false 'yes' only costs a missed warning, never a false alarm).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

import sqlglot
from sqlglot import exp

from sqlintellect.prompting.models import SchemaInfo

TIME_TYPES = ("TIMESTAMP", "DATE", "TIME")
AGGREGATES = (exp.Count, exp.Sum, exp.Avg, exp.Min, exp.Max)
_NOW = (exp.CurrentDate, exp.CurrentTimestamp, exp.CurrentTime)
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")


@dataclass
class Comparison:
    """`column <op> literal(s)`, e.g. incidents.state IN ('new', 'on_hold')."""

    columns: set[str]           # resolved "table.column" candidates
    column_name: str
    values: list[str]
    case_insensitive: bool      # the column was wrapped in lower()/upper()


@dataclass
class SQLFacts:
    tables: set[str] = field(default_factory=set)
    columns: set[str] = field(default_factory=set)          # "table.column"
    comparisons: list[Comparison] = field(default_factory=list)
    time_filters: list[str] = field(default_factory=list)   # SQL text of each time-window predicate
    uses_now: bool = False      # now()/current_date: the real clock, not the dataset's date
    aggregates: list[str] = field(default_factory=list)
    group_by: list[str] = field(default_factory=list)
    limit: int | None = None
    n_joins: int = 0
    distinct: bool = False
    # Equi-join conditions `a.x = b.y` where both sides resolve to exactly one real column.
    join_pairs: list[tuple[str, str]] = field(default_factory=list)


def _alias_map(tree: exp.Expression) -> dict[str, str]:
    out: dict[str, str] = {}
    for t in tree.find_all(exp.Table):
        if t.name:
            out[t.alias_or_name.lower()] = t.name.lower()
            out[t.name.lower()] = t.name.lower()
    return out


def _resolve(col: exp.Column, aliases: dict[str, str], tables: set[str], schema: SchemaInfo) -> set[str]:
    name = col.name.lower()
    if col.table:
        real = aliases.get(col.table.lower())
        if real and real in schema.tables:
            return {f"{real}.{name}"}
        # Qualifier is a CTE/subquery alias: fall back to any query table with that column.
    return {f"{t}.{name}" for t in tables
            if t in schema.tables and any(c.name == name for c in schema.tables[t].columns)}


def _is_time_column(cols: set[str], schema: SchemaInfo) -> bool:
    for full in cols:
        t, c = full.split(".", 1)
        info = schema.tables.get(t)
        if info and any(ci.name == c and ci.type.upper().startswith(TIME_TYPES) for ci in info.columns):
            return True
    return False


def _literal_text(node: exp.Expression) -> str | None:
    if isinstance(node, exp.Literal):
        return str(node.this)
    if isinstance(node, exp.Cast) and isinstance(node.this, exp.Literal):
        return str(node.this.this)
    return None


def _column_side(node: exp.Expression) -> tuple[exp.Column | None, bool]:
    """The column inside `col`, `lower(col)` or `upper(col)`; and whether case was folded."""
    if isinstance(node, exp.Column):
        return node, False
    if isinstance(node, (exp.Lower, exp.Upper)) and isinstance(node.this, exp.Column):
        return node.this, True
    return None, False


def extract(sql: str, schema: SchemaInfo) -> SQLFacts:
    tree = sqlglot.parse_one(sql, read="postgres")
    ctes = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
    facts = SQLFacts()
    facts.tables = {t.name.lower() for t in tree.find_all(exp.Table)
                    if t.name and t.name.lower() not in ctes and t.name.lower() in schema.tables}
    aliases = _alias_map(tree)

    for col in tree.find_all(exp.Column):
        facts.columns |= _resolve(col, aliases, facts.tables, schema)
    # `count(*)` or `SELECT * FROM t` touches the table but names no column; record t.*
    facts.columns |= {f"{t}.*" for t in facts.tables}

    # Literal comparisons: the raw material for "is this value real?"
    for node in tree.find_all(exp.EQ, exp.NEQ, exp.In):
        left = node.this
        right = node.args.get("expressions") if isinstance(node, exp.In) else [node.expression]
        col, folded = _column_side(left)
        if col is None and not isinstance(node, exp.In):  # 'new' = state
            col, folded = _column_side(node.expression)
            right = [left]
        if col is None or not right:
            continue
        values = [v for v in (_literal_text(r) for r in right) if v is not None]
        if values:
            facts.comparisons.append(Comparison(_resolve(col, aliases, facts.tables, schema),
                                                col.name.lower(), values, folded))

    # Time windows: a predicate in WHERE/HAVING that compares a time column (possibly inside
    # EXTRACT/date_trunc/cast) with a literal, an interval or the clock. `resolved_at IS NOT
    # NULL` and `completed_at > due_at` are NOT windows: they don't restrict the period.
    preds = (exp.GT, exp.GTE, exp.LT, exp.LTE, exp.EQ, exp.Between)
    for clause in [*tree.find_all(exp.Where), *tree.find_all(exp.Having)]:
        for p in clause.find_all(*preds):
            cols = set().union(*(_resolve(c, aliases, facts.tables, schema) for c in p.find_all(exp.Column)))
            if not _is_time_column(cols, schema):
                continue
            has_anchor = any(isinstance(n, (exp.Literal, exp.Interval, *_NOW)) for n in p.walk())
            if has_anchor:
                facts.time_filters.append(p.sql(dialect="postgres"))
    facts.uses_now = any(True for _ in tree.find_all(*_NOW)) or any(
        isinstance(f, exp.Anonymous) and f.name.lower() == "now" for f in tree.find_all(exp.Anonymous))

    facts.aggregates = sorted({type(a).__name__.lower() for a in tree.find_all(*AGGREGATES)})
    group = tree.args.get("group") if isinstance(tree, exp.Select) else None
    if group:
        facts.group_by = [g.sql(dialect="postgres") for g in group.expressions]
    limit = tree.args.get("limit")
    if isinstance(limit, exp.Limit) and isinstance(limit.expression, exp.Literal) and limit.expression.is_int:
        facts.limit = int(limit.expression.this)
    facts.n_joins = len(list(tree.find_all(exp.Join)))
    for j in tree.find_all(exp.Join):
        on = j.args.get("on")
        for eq in (on.find_all(exp.EQ) if on is not None else []):
            if isinstance(eq.this, exp.Column) and isinstance(eq.expression, exp.Column):
                left = _resolve(eq.this, aliases, facts.tables, schema)
                right = _resolve(eq.expression, aliases, facts.tables, schema)
                if len(left) == 1 and len(right) == 1:
                    facts.join_pairs.append((next(iter(left)), next(iter(right))))
    facts.distinct = any(True for _ in tree.find_all(exp.Distinct))
    return facts


def looks_like_date(value: str) -> bool:
    return bool(_DATE_RE.match(value))
