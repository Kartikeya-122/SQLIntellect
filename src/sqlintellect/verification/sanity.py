"""Result sanity checks: does the ANSWER look like something the data could produce?

These look at the rows that came back, not at the SQL. Wrong SQL often produces results
with a tell-tale shape:
  * empty result         -> usually an invented value or an impossible filter;
  * an all-NULL column   -> joined on the wrong key, or selected the wrong column;
  * NULL-heavy column    -> an outer join that mostly failed to match;
  * negative durations, counts, or percentages > 100 -> wrong arithmetic or wrong column;
  * dates outside the data's range -> wrong column, wrong unit, or epoch arithmetic gone wrong;
  * exact duplicate rows -> a join that fanned out (one incident counted once per SLA row...).
None of these PROVES the SQL wrong; that is why they lower confidence instead of blocking.
"""

from __future__ import annotations

import datetime as dt
import re
from collections import Counter
from decimal import Decimal

from sqlintellect.guardrails.models import ExecutionResult
from sqlintellect.prompting.models import SchemaInfo
from sqlintellect.verification.models import Finding, Signal, score_from_findings
from sqlintellect.verification.sqlfacts import SQLFacts

NON_NEGATIVE = re.compile(r"(count|total|num|number|qty|quantity|hours|days|minutes|seconds|duration|"
                          r"time|age|incidents|tickets|requests|changes|breaches|^n$|^n_)", re.I)
PERCENT = re.compile(r"(pct|percent|percentage|rate)", re.I)
DATE_SLACK = dt.timedelta(days=31)


def _num(v) -> float | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float, Decimal)):
        return float(v)
    return None


def _date(v) -> dt.date | None:
    if isinstance(v, dt.datetime):
        return v.date()
    if isinstance(v, dt.date):
        return v
    return None


def check_results(res: ExecutionResult, facts: SQLFacts | None, schema: SchemaInfo) -> Signal:
    findings: list[Finding] = []
    n = res.row_count
    if n == 0:
        findings.append(Finding(code="empty_result", severity="minor",
                                message="the query returned no rows; check the filters and literal values"))

    start = dt.date.fromisoformat(schema.data_start) - DATE_SLACK if schema.data_start else None
    end = dt.date.fromisoformat(schema.data_as_of) + DATE_SLACK if schema.data_as_of else None

    for j, col in enumerate(res.columns):
        values = [row[j] for row in res.rows]
        if not values:
            continue
        nulls = sum(v is None for v in values)
        if nulls == len(values):
            findings.append(Finding(code="all_null_column", severity="major", cap=0.6,
                                    message=f"column '{col}' is NULL in every row: a wrong join key or wrong column?"))
            continue
        if len(values) >= 5 and nulls / len(values) >= 0.5:
            findings.append(Finding(code="null_heavy_column", severity="minor",
                                    message=f"column '{col}' is NULL in {nulls}/{len(values)} rows: an outer join that rarely matched?"))

        nums = [x for x in (_num(v) for v in values) if x is not None]
        if nums and NON_NEGATIVE.search(col) and min(nums) < 0:
            findings.append(Finding(code="negative_value", severity="major", cap=0.5,
                                    message=f"column '{col}' should never be negative but has {min(nums):g}"))
        if nums and PERCENT.search(col) and (max(nums) > 100 or min(nums) < 0):
            findings.append(Finding(code="percentage_out_of_range", severity="major", cap=0.5,
                                    message=f"column '{col}' looks like a percentage/rate but ranges {min(nums):g}..{max(nums):g}"))

        dates = [d for d in (_date(v) for v in values) if d is not None]
        if dates and start and end:
            outside = [d for d in dates if d < start or d > end]
            if outside:
                findings.append(Finding(code="date_out_of_range", severity="major", cap=0.5,
                                        message=f"column '{col}' has dates like {outside[0]} outside the data's range "
                                                f"{schema.data_start}..{schema.data_as_of}"))

    if facts and facts.n_joins and not facts.distinct and n >= 2:
        dupes = sum(c - 1 for c in Counter(tuple(map(str, r)) for r in res.rows).values() if c > 1)
        if dupes:
            findings.append(Finding(code="duplicate_rows", severity="minor",
                                    message=f"{dupes} exact duplicate row(s) after a join: did the join fan out?"))

    if res.truncated:
        findings.append(Finding(code="truncated", severity="info",
                                message=f"only the first {n} rows are shown"))

    return Signal(name="sanity", score=score_from_findings(findings),
                  summary="the result looks plausible" if not [f for f in findings if f.severity != "info"]
                  else f"{len([f for f in findings if f.severity != 'info'])} suspicious pattern(s) in the result",
                  findings=findings, evidence={"rows": n, "columns": res.columns})
