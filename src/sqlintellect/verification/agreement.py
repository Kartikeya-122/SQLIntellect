"""Multi-query agreement: solve the question twice, independently, and compare the ANSWERS.

Why results and not SQL text: there are many correct ways to write the same query (JOIN vs
subquery, COUNT(*) vs COUNT(id), different aliases). Two different queries that return
the same rows are strong evidence; two queries that disagree mean at least one is wrong.

Why "independently": if both attempts share the same prompt, examples and model, they
share the same blind spots, and agreement proves little (self-consistency only reduces
RANDOM errors, not systematic ones). We make the second attempt as different as we can
afford: a different system prompt, no worked SQL examples to copy from, and optionally a
different model (settings: VERIFY_LLM_MODEL).

The comparison is tolerant of what does not matter (column names, column order, row order,
extra columns, float rounding) and strict about what does (the values).
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import math
from decimal import Decimal

from sqlintellect.guardrails.models import ExecutionResult
from sqlintellect.prompting.builder import SYSTEM_PROMPT, BuiltPrompt, build_prompt
from sqlintellect.prompting.models import SchemaInfo
from sqlintellect.prompting.retrieval import Linked

ALT_SYSTEM_PROMPT = SYSTEM_PROMPT.replace(
    "Reply with JSON only.",
    "You are working independently as a second analyst: derive the query yourself from the schema and "
    "the business definitions. Prefer the most direct formulation.\nReply with JSON only.")


def alternative_prompt(schema: SchemaInfo, linked: Linked, question: str, max_tokens: int = 3500) -> BuiltPrompt:
    """Same schema and definitions, but none of the worked SQL examples (only the
    clarification/decline demos), so the second attempt cannot copy a pattern."""
    alt = dataclasses.replace(linked, examples=[e for e in linked.examples if not e.draft.sql])
    built = build_prompt(schema, alt, question, max_tokens)
    built.system = ALT_SYSTEM_PROMPT
    return built


# ------------------------------------------------------------------ result comparison

def _norm(v):
    """Comparable form of a cell: numbers as float, dates as ISO date, text case-folded."""
    if v is None:
        return None
    if isinstance(v, bool):
        return str(v).lower()
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    if isinstance(v, dt.datetime):
        # date_trunc returns a timestamp, '::date' a date: midnight timestamps compare as dates.
        if (v.hour, v.minute, v.second, v.microsecond) == (0, 0, 0, 0):
            return v.date().isoformat()
        return v.isoformat()[:19]
    if isinstance(v, dt.date):
        return v.isoformat()
    return str(v).strip().lower()


def _eq(a, b) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        # 1% relative OR 0.051 absolute: tolerates ROUND(x, 1) vs unrounded, rejects real differences.
        return math.isclose(a, b, rel_tol=0.01, abs_tol=0.051)
    return a == b


def _sort_key(v):
    return (v is None, isinstance(v, float), v if isinstance(v, float) else str(v))


def _column_matches(a: list, b: list) -> bool:
    if len(a) != len(b):
        return False
    return all(_eq(x, y) for x, y in zip(sorted(a, key=_sort_key), sorted(b, key=_sort_key)))


@dataclasses.dataclass
class Comparison:
    score: float
    verdict: str        # "identical" | "same_answer_extra_columns" | "partial" | "different"
    detail: str


def compare_results(a: ExecutionResult, b: ExecutionResult) -> Comparison:
    if a.row_count == 0 and b.row_count == 0:
        return Comparison(1.0, "identical", "both queries returned no rows")
    if a.truncated or b.truncated:
        # We only fetched a prefix; comparing prefixes of differently-ordered results is noise.
        detail_trunc = " (results truncated: compared on the fetched rows only)"
    else:
        detail_trunc = ""

    A = [[_norm(v) for v in r] for r in a.rows]
    B = [[_norm(v) for v in r] for r in b.rows]
    narrow, wide = (A, B) if len(a.columns) <= len(b.columns) else (B, A)
    n_cols_narrow = min(len(a.columns), len(b.columns))
    n_cols_wide = max(len(a.columns), len(b.columns))

    # Map each narrow column to an unused wide column with the same multiset of values.
    ncol = [[r[j] for r in narrow] for j in range(n_cols_narrow)]
    wcol = [[r[j] for r in wide] for j in range(n_cols_wide)]
    mapping: dict[int, int] = {}
    for j, col in enumerate(ncol):
        for k, other in enumerate(wcol):
            if k not in mapping.values() and _column_matches(col, other):
                mapping[j] = k
                break
    exact_columns = len(mapping) == n_cols_narrow and len(narrow) == len(wide)
    if not exact_columns:
        # Row counts differ (e.g. one query keeps a NULL group): map columns by value OVERLAP instead.
        mapping = _overlap_mapping(ncol, wcol)

    if not mapping:
        if len(a.rows) == 1 and len(b.rows) == 1:
            return Comparison(0.0, "different", f"different values: {_fmt(a.rows[0])} vs {_fmt(b.rows[0])}")
        return Comparison(0.0, "different", f"no column agrees; {len(a.rows)} vs {len(b.rows)} rows{detail_trunc}")

    # Row correspondence on the mapped columns.
    keys = sorted(mapping)
    remaining = [[r[mapping[j]] for j in keys] for r in wide]
    matched = 0
    for r in narrow:
        row = [r[j] for j in keys]
        for i, cand in enumerate(remaining):
            if all(_eq(x, y) for x, y in zip(row, cand)):
                matched += 1
                remaining.pop(i)
                break

    if exact_columns and matched == len(narrow):
        if n_cols_narrow == n_cols_wide:
            return Comparison(1.0, "identical", f"same {len(narrow)} row(s){detail_trunc}")
        return Comparison(0.95, "same_answer_extra_columns",
                          f"same values; one query adds {n_cols_wide - n_cols_narrow} extra column(s){detail_trunc}")
    row_frac = matched / max(len(A), len(B), 1)
    col_frac = len(mapping) / max(n_cols_narrow, 1)
    score = round(0.5 * row_frac * col_frac, 3)
    # "Partial" only if every column has a counterpart and most rows line up. If a column has
    # NO counterpart, the keys may match (same 6 categories) while the measure differs in
    # every row: that is two different answers, not a near-miss.
    partial = col_frac == 1.0 and row_frac >= 0.5
    return Comparison(score, "partial" if partial else "different",
                      f"{matched} of {max(len(A), len(B))} rows agree on {len(mapping)}/{n_cols_narrow} columns"
                      f" ({len(a.rows)} vs {len(b.rows)} rows){detail_trunc}")


def _key(v):
    return round(v, 1) if isinstance(v, float) else v


def _overlap_mapping(ncol: list[list], wcol: list[list]) -> dict[int, int]:
    """Greedy: pair each narrow column with the wide column sharing most of its values (>= 50%)."""
    pairs = []
    for j, col in enumerate(ncol):
        cset = {_key(v) for v in col}
        for k, other in enumerate(wcol):
            oset = {_key(v) for v in other}
            if cset:
                pairs.append((len(cset & oset) / len(cset), j, k))
    mapping: dict[int, int] = {}
    for frac, j, k in sorted(pairs, reverse=True):
        if frac >= 0.5 and j not in mapping and k not in mapping.values():
            mapping[j] = k
    return mapping


def _fmt(row: list) -> str:
    return ", ".join(str(v) for v in row)
