"""Grounding: is every concrete thing in the SQL traceable to the question or to the data?

Catches three hallucination types without any LLM call:
  * INVENTED VALUES  - `state = 'open'` when the stored values are new/in_progress/...;
                       the query runs fine and silently returns nothing.
  * INVENTED FILTERS - a time window nobody asked for ("last 1 month" added on its own).
  * DROPPED FILTERS  - the question says "in 2026" and the SQL has no time window at all.
plus a "wrong aggregation" smell: "how many ..." answered by listing rows.

Every rule here was motivated by a failure we actually observed from the local model in
Phase 1/2 (see docs/learning/phase-03-hallucination-detection.md).
"""

from __future__ import annotations

import re

from sqlintellect.prompting.models import SchemaInfo
from sqlintellect.verification.models import Finding, Signal, score_from_findings
from sqlintellect.verification.sqlfacts import SQLFacts

MONTHS = r"january|february|march|april|may|june|july|august|september|october|november|december"
# Any reference to time at all. If none is present, a time window in the SQL was invented.
# NOT "hours"/"minutes": in "resolution time in hours" they are units, not a period.
TEMPORAL_CUE = re.compile(
    rf"\b((19|20)\d{{2}}|{MONTHS}|jan|feb|mar|apr|jun|jul|aug|sep|sept|oct|nov|dec|"
    r"day|days|daily|week|weeks|weekly|month|months|monthly|year|years|yearly|annual|annually|"
    r"quarter|quarters|q[1-4]|today|yesterday|tomorrow|ago|since|before|after|between|until|"
    r"last|past|recent|recently|lately|current|currently|now|date|dates|ytd|mtd|weekend|weekday)\b",
    re.I)
# An explicit WINDOW the answer must respect. 'per month' or 'over time' is grouping, not a window.
WINDOW_CUE = re.compile(
    rf"\b((in|during|for|of|since|from|before|after)\s+((19|20)\d{{2}}|{MONTHS})|"
    rf"({MONTHS})\s+(19|20)\d{{2}}|"
    r"(last|past|previous|this|current)\s+(\d+\s+)?(day|days|week|weeks|month|months|year|years|quarter|quarters)|"
    r"today|yesterday|year[- ]to[- ]date|ytd)\b",
    re.I)
AGG_CUE = re.compile(r"\b(how many|count|number of|total|average|avg|mean|sum|percentage|percent|rate|ratio|proportion)\b", re.I)
TOP_N = re.compile(r"\b(?:top|first|bottom|best|worst)\s+(\d{1,3})\b|\b(\d{1,3})\s+(?:most|least|highest|lowest|largest|smallest|biggest|busiest|slowest|fastest|oldest|newest)\b", re.I)


def _known_values(schema: SchemaInfo, full: str) -> list[str] | None:
    """Values a column can take, if we know them (low-cardinality text or a lookup table name)."""
    table, col = full.split(".", 1)
    info = schema.tables.get(table)
    if info is None:
        return None
    for c in info.columns:
        if c.name == col and c.sample_values:
            return c.sample_values
    if col == "name" and table in schema.lookup_values:
        return schema.lookup_values[table]
    return None


def _fk_target(schema: SchemaInfo, full: str) -> str | None:
    """The table a column points to via a declared foreign key, if any."""
    table, col = full.split(".", 1)
    info = schema.tables.get(table)
    if info:
        for fk in info.foreign_keys:
            if fk.column == col:
                return fk.ref_table
    return None


def check_joins(facts: SQLFacts, schema: SchemaInfo) -> list[Finding]:
    """A join key that is a foreign key to table X must be joined to table X.
    `assignment_groups.id = incidents.assigned_to_id` runs fine (both are integers) and
    returns nonsense: assigned_to_id points at users. Joins with no declared relationship
    either way (incidents.priority = sla_definitions.priority) can be legitimate, so they
    are only a minor note."""
    out = []
    for a, b in facts.join_pairs:
        ta, tb = a.split(".")[0], b.split(".")[0]
        fa, fb = _fk_target(schema, a), _fk_target(schema, b)
        if fa == tb or fb == ta:
            continue  # follows a declared relationship
        if fa or fb:
            src, dst, wrong = (a, fa, b) if fa else (b, fb, a)
            out.append(Finding(code="wrong_join_key", severity="major", cap=0.5,
                               message=f"{src} references {dst}, but is joined to {wrong}"))
        else:
            out.append(Finding(code="undeclared_join", severity="minor",
                               message=f"{a} = {b} is not a declared foreign-key relationship"))
    return out


def check_grounding(question: str, facts: SQLFacts, schema: SchemaInfo) -> Signal:
    findings: list[Finding] = check_joins(facts, schema)

    # 1. Invented values.
    for cmp in facts.comparisons:
        known = None
        for full in sorted(cmp.columns):
            known = _known_values(schema, full)
            if known:
                break
        if not known:
            continue  # numbers, free text, ids: nothing to compare against
        pool = {k.lower() for k in known} if cmp.case_insensitive else set(known)
        for v in cmp.values:
            if (v.lower() if cmp.case_insensitive else v) not in pool:
                near = [k for k in known if k.lower() == v.lower()]
                hint = f" (stored as {near[0]!r}: comparison is case-sensitive)" if near else ""
                findings.append(Finding(
                    code="invented_value", severity="critical", cap=0.4,
                    message=f"{cmp.column_name} = {v!r} matches no stored value{hint}; known values: {', '.join(known[:12])}"))

    # 2. Invented time window.
    has_cue = bool(TEMPORAL_CUE.search(question))
    if facts.time_filters and not has_cue:
        findings.append(Finding(
            code="unrequested_time_filter", severity="major", cap=0.6,
            message=f"the SQL restricts the period ({'; '.join(facts.time_filters)}) but the question mentions no time window"))

    # 3. Dropped time window.
    m = WINDOW_CUE.search(question)
    if m and not facts.time_filters:
        findings.append(Finding(
            code="missing_time_filter", severity="major", cap=0.6,
            message=f"the question asks for '{m.group(0)}' but the SQL has no time filter"))

    # 4. The real clock instead of the dataset's date.
    if facts.uses_now:
        findings.append(Finding(
            code="uses_real_clock", severity="major", cap=0.7,
            message=f"the SQL uses now()/current_date, but the data ends on {schema.data_as_of}; relative windows will be shifted"))

    # 5. Aggregate question answered without aggregating.
    if AGG_CUE.search(question) and not facts.aggregates:
        findings.append(Finding(
            code="missing_aggregation", severity="major", cap=0.6,
            message="the question asks for a count/total/average but the SQL aggregates nothing"))

    # 6. "Top 5" answered with LIMIT 10.
    t = TOP_N.search(question)
    if t:
        n = int(t.group(1) or t.group(2))
        if facts.limit is not None and facts.limit != n:
            findings.append(Finding(code="top_n_mismatch", severity="minor",
                                    message=f"the question asks for {n} but the SQL returns up to {facts.limit}"))

    score = score_from_findings(findings)
    summary = "every value and filter traces back to the question or the data" if not findings else \
        f"{len(findings)} grounding problem(s)"
    return Signal(name="grounding", score=score, summary=summary, findings=findings,
                  evidence={"time_filters": facts.time_filters, "comparisons": [
                      {"column": c.column_name, "values": c.values} for c in facts.comparisons]})
