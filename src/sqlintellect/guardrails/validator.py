"""Static SQL validation on the parsed syntax tree (AST). No database access here.

Key ideas:
  * Parse with a real SQL parser (sqlglot, Postgres dialect). Unparseable = blocked.
  * ALLOWLIST the shape we accept (one SELECT, known tables, known functions) rather
    than trying to list everything bad.
  * Walk the WHOLE tree, not just the top: `WITH d AS (DELETE ...) SELECT ...` has a
    SELECT at the top and a DELETE inside.
  * Execute the SQL we regenerate FROM the validated tree, never the original text.
    Comments and odd spacing disappear, and what we checked is exactly what runs.
"""

from __future__ import annotations

import logging

import sqlglot
from sqlglot import exp
from sqlglot.errors import ParseError

from sqlintellect.guardrails.config import GuardrailConfig
from sqlintellect.guardrails.models import RuleResult, ValidationReport

log = logging.getLogger(__name__)

ALLOWED_ROOTS = (exp.Select, exp.Union, exp.Intersect, exp.Except)


def _classes(*names: str) -> tuple[type, ...]:
    """Collect sqlglot node classes by name, skipping any this sqlglot version lacks."""
    return tuple(getattr(exp, n) for n in names if hasattr(exp, n))


# Nodes that must not appear ANYWHERE in the tree.
FORBIDDEN_NODES = _classes(
    "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "AlterTable", "TruncateTable",
    "Command", "Set", "SetItem", "Copy", "Into", "Lock", "Grant", "Revoke", "Transaction", "Commit",
    "Rollback", "Use", "Pragma", "Analyze", "Kill", "Comprehension", "Refresh", "Cache", "Uncache",
)


def function_name(node: exp.Func) -> str:
    """Lower-case name as written for unknown functions, sqlglot's canonical name otherwise."""
    return node.name.lower() if isinstance(node, exp.Anonymous) else node.sql_name().lower()


def _select_depth(node: exp.Expression) -> int:
    depth, cur = 0, node
    while cur is not None:
        if isinstance(cur, exp.Select):
            depth += 1
        cur = cur.parent
    return depth


class Validator:
    def __init__(self, config: GuardrailConfig):
        if config.allowed_tables is None:
            raise ValueError("GuardrailConfig.allowed_tables must be set (fail closed: no implicit 'all tables')")
        self.cfg = config

    def validate(self, sql: str) -> ValidationReport:
        results: list[RuleResult] = []

        def check(rule: str, passed: bool, reason: str = "") -> bool:
            results.append(RuleResult(rule=rule, passed=passed, reason="" if passed else reason))
            if not passed:
                log.warning("guardrail triggered", extra={"rule": rule, "reason": reason})
            return passed

        # 1. Parse. A parser that cannot understand the text cannot vouch for it.
        # Note: sqlglot is LENIENT. 'SELEC * FRM x' parses (as an alias expression), and
        # unknown statements become a generic Command. Parsing succeeding proves little;
        # the allowlist rules below are what actually decide.
        try:
            trees = [t for t in sqlglot.parse(sql, read="postgres") if t is not None]
        except ParseError as err:
            check("parse", False, f"could not parse SQL: {str(err).splitlines()[0]}")
            return ValidationReport(allowed=False, sql_in=sql, results=results)
        if not check("parse", bool(trees), "empty statement"):
            return ValidationReport(allowed=False, sql_in=sql, results=results)

        # 2. Exactly one statement: stops 'SELECT 1; DROP TABLE users'.
        check("single_statement", len(trees) == 1, f"{len(trees)} statements found; only one is allowed")
        tree = trees[0]

        # 3. Allowlist of statement types at the root.
        check("statement_type", isinstance(tree, ALLOWED_ROOTS),
              f"only SELECT queries are allowed, got {type(tree).__name__.upper()}")

        # 4. Nothing dangerous anywhere inside (writing CTEs, SELECT INTO, FOR UPDATE, SET...).
        bad = sorted({type(n).__name__.upper() for n in tree.walk() if isinstance(n, FORBIDDEN_NODES)})
        check("no_writes_or_ddl", not bad, f"forbidden operation(s) inside the query: {', '.join(bad)}")

        # 5. Recursive CTEs can loop until the timeout.
        recursive = any(w.args.get("recursive") for w in tree.find_all(exp.With))
        check("no_recursive_cte", self.cfg.allow_recursive_cte or not recursive, "WITH RECURSIVE is not allowed")

        # 6. Table allowlist (+ schema). CTE names are local aliases, not tables.
        cte_names = {c.alias_or_name.lower() for c in tree.find_all(exp.CTE)}
        tables, bad_tables = set(), set()
        for t in tree.find_all(exp.Table):
            name, schema = t.name.lower(), (t.db or "").lower()
            if not name:  # e.g. a function call in FROM; the function rule judges it
                continue
            if not schema and name in cte_names:
                continue
            full = f"{schema}.{name}" if schema else name
            if (schema and schema not in self.cfg.allowed_schemas) or name not in self.cfg.allowed_tables:
                bad_tables.add(full)
            else:
                tables.add(name)
        check("table_allowlist", not bad_tables, f"table(s) not allowed: {', '.join(sorted(bad_tables))}")

        # 7. Functions: explicit blocklist (clear reason) + allowlist (fail closed on the unknown).
        # sqlglot models AND/OR as Func subclasses; they are operators, not function calls.
        names = {function_name(f) for f in tree.find_all(exp.Func)
                 if not isinstance(f, (exp.Connector, exp.Binary))}
        dangerous = sorted(n for n in names if n in self.cfg.blocked_functions)
        check("no_dangerous_functions", not dangerous, f"dangerous function(s): {', '.join(dangerous)}")
        if self.cfg.use_function_allowlist:
            unknown = sorted(n for n in names if n.upper() not in self.cfg.allowed_functions
                             and n not in self.cfg.blocked_functions)
            check("function_allowlist", not unknown, f"function(s) not on the allowlist: {', '.join(unknown)}")

        # 8-9. Complexity limits.
        depth = max((_select_depth(s) for s in tree.find_all(exp.Select)), default=0)
        check("subquery_depth", depth <= self.cfg.max_subquery_depth,
              f"subquery depth {depth} exceeds {self.cfg.max_subquery_depth}")
        joins = len(list(tree.find_all(exp.Join)))
        check("max_joins", joins <= self.cfg.max_joins, f"{joins} joins exceed the limit of {self.cfg.max_joins}")

        # 10. LIMIT: add one if missing, clamp if too large, reject if not a plain number.
        rewritten, limit_note = self._enforce_limit(tree, check)

        allowed = all(r.passed for r in results)
        columns = sorted({f"{c.table}.{c.name}" if c.table else c.name for c in tree.find_all(exp.Column)})
        return ValidationReport(
            allowed=allowed, sql_in=sql, sql_out=rewritten.sql(dialect="postgres", comments=False) if allowed else None,
            results=results, tables=sorted(tables), columns=columns, notes=[limit_note] if limit_note else [])

    def _enforce_limit(self, tree: exp.Expression, check) -> tuple[exp.Expression, str]:
        if not isinstance(tree, ALLOWED_ROOTS):
            return tree, ""
        limit = tree.args.get("limit")
        expr = limit.expression if isinstance(limit, exp.Limit) else None
        if isinstance(expr, exp.Var) and expr.name.upper() == "ALL":
            expr = None  # LIMIT ALL means "no limit"
        if expr is None:
            check("limit", True)
            return tree.limit(self.cfg.default_limit, copy=True), f"added LIMIT {self.cfg.default_limit}"
        if not (isinstance(expr, exp.Literal) and expr.is_int):
            check("limit", False, f"LIMIT must be a plain number, got {expr.sql()}")
            return tree, ""
        value = int(expr.this)
        check("limit", True)
        if value > self.cfg.max_limit:
            return tree.limit(self.cfg.max_limit, copy=True), f"LIMIT {value} clamped to {self.cfg.max_limit}"
        return tree, ""
