"""Execution-accuracy comparison: do two queries return the same ANSWER?

Deliberately separate from `verification.agreement`. The verifier is one of the things we
are grading; it must not also be the grader. This comparator is stricter and simpler:

* same number of columns and the same multiset of rows,
* column ORDER and column NAMES are ignored (aliases are cosmetic),
* row order matters only when the reference query is ordered (`ordered=True`),
* numbers compare with a small tolerance (averages differ in the last digits),
* timestamps compare by instant; a date and the midnight timestamp of that date match.

Extra columns are a MISMATCH here: an answer with surprising extra columns is not the
answer that was asked for. (The verifier's agreement signal is more forgiving on purpose.)
"""

from __future__ import annotations

import datetime as dt
import math
from decimal import Decimal
from itertools import combinations, permutations
from typing import Any

REL_TOL = 1e-3
# Half a unit in the first decimal place: ROUND(x, 1) vs the unrounded reference is a presentation
# choice, not a wrong answer. (Counts are integers, so this never hides an off-by-one.)
ABS_TOL = 0.05


def norm(v: Any) -> Any:
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    if isinstance(v, dt.datetime):
        return v.replace(tzinfo=None) if v.tzinfo is None else v.astimezone(dt.timezone.utc).replace(tzinfo=None)
    if isinstance(v, dt.date):
        return dt.datetime(v.year, v.month, v.day)
    if isinstance(v, str):
        return v.strip()
    return v


def _eq(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=REL_TOL, abs_tol=ABS_TOL)
    return a == b


def _sortable(v: Any) -> tuple:
    # None sorts first; mixed types never compare directly. Floats are rounded so that values
    # equal within tolerance usually sort the same way on both sides.
    if v is None:
        return (0, "")
    if isinstance(v, bool):
        return (1, int(v))
    if isinstance(v, float):
        return (2, round(v, 1))
    if isinstance(v, dt.datetime):
        return (3, v.isoformat())
    return (4, str(v))


def _rows_equal(a: list[tuple], b: list[tuple], ordered: bool) -> bool:
    if len(a) != len(b):
        return False
    if not ordered:
        key = lambda r: tuple(_sortable(x) for x in r)  # noqa: E731
        a, b = sorted(a, key=key), sorted(b, key=key)
    return all(len(x) == len(y) and all(_eq(p, q) for p, q in zip(x, y)) for x, y in zip(a, b))


def results_match(pred_rows: list[list[Any]], gold_rows: list[list[Any]], ordered: bool = False) -> bool:
    """True if `pred_rows` answers the same as `gold_rows` (see module docstring)."""
    p = [tuple(norm(x) for x in r) for r in pred_rows]
    g = [tuple(norm(x) for x in r) for r in gold_rows]
    if len(p) != len(g):
        return False
    if not g:
        return True  # both empty
    ncol = len(g[0])
    if len(p[0]) != ncol:
        return False
    if _rows_equal(p, g, ordered):
        return True
    if ncol > 6:  # permutations explode; same-order only for very wide results
        return False
    for perm in permutations(range(ncol)):
        if perm == tuple(range(ncol)):
            continue
        if _rows_equal([tuple(r[i] for i in perm) for r in p], g, ordered):
            return True
    return False


def results_match_lenient(pred_rows: list[list[Any]], gold_rows: list[list[Any]], ordered: bool = False) -> bool:
    """Like `results_match`, but the prediction may carry EXTRA columns (e.g. the count next to
    the name when asked "which team has the most"). True if SOME subset of the predicted
    columns, in some order, reproduces the reference result.

    Reported next to the strict number, never instead of it. It was added after the first
    run showed a pattern of correct answers with an extra column, so it is a judgement
    call made with the results in view; the report says so."""
    if results_match(pred_rows, gold_rows, ordered):
        return True
    if not gold_rows or not pred_rows or len(pred_rows) != len(gold_rows):
        return False
    g, p = len(gold_rows[0]), len(pred_rows[0])
    if p <= g or p > 8:
        return False
    for cols in combinations(range(p), g):
        if results_match([[r[i] for i in cols] for r in pred_rows], gold_rows, ordered):
            return True
    return False


def encode_rows(rows: list[list[Any]]) -> list[list[Any]]:
    """JSON-safe rows that KEEP their types (Decimal -> number, datetime/date -> tagged string).
    A first version stringified them and the scorer then compared '1.17' with 1.17."""
    def enc(v: Any) -> Any:
        if isinstance(v, Decimal):
            return float(v)
        if isinstance(v, dt.datetime):
            return {"$dt": v.isoformat()}
        if isinstance(v, dt.date):
            return {"$d": v.isoformat()}
        return v
    return [[enc(v) for v in r] for r in rows]


def decode_rows(rows: list[list[Any]]) -> list[list[Any]]:
    def dec(v: Any) -> Any:
        if isinstance(v, dict) and "$dt" in v:
            return dt.datetime.fromisoformat(v["$dt"])
        if isinstance(v, dict) and "$d" in v:
            return dt.date.fromisoformat(v["$d"])
        return v
    return [[dec(v) for v in r] for r in rows]
