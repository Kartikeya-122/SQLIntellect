"""Schema coverage: does the SQL touch what the question needs?

Schema linking (Phase 1) already decided, deterministically, what a question requires:
  * each business term it used ("open incidents", "breached SLA") has evidence columns
    that any correct SQL must touch;
  * each named entity ("Network Operations") pins the table that holds it.
Here we hold the generated SQL to those expectations. The SQL's tables and columns come
from the PARSE TREE, not from the model's `tables_used` claim.

If linking found nothing to expect, the check is NOT APPLICABLE rather than a perfect
1.0: "I had nothing to check" must not raise anyone's confidence.
"""

from __future__ import annotations

from sqlintellect.prompting.retrieval import Linked
from sqlintellect.verification.models import Finding, Signal
from sqlintellect.verification.sqlfacts import SQLFacts


def check_coverage(linked: Linked | None, facts: SQLFacts, shown_tables: list[str] | None = None) -> Signal:
    if linked is None:
        return Signal(name="coverage", applicable=False, summary="no schema-linking result to compare with")

    expectations: list[tuple[str, bool, str]] = []  # (label, satisfied, what was needed)
    for g in linked.glossary:
        if g.evidence_columns:
            ok = any(c in facts.columns for c in g.evidence_columns)
            expectations.append((f"term '{g.term}'", ok, " or ".join(g.evidence_columns)))
    for table, value in linked.value_hits.items():
        expectations.append((f"entity '{value}'", table in facts.tables, f"table {table}"))

    findings: list[Finding] = []
    for label, ok, needed in expectations:
        if not ok:
            findings.append(Finding(code="missing_expected_column", severity="major", cap=0.6,
                                    message=f"{label} needs {needed}, which the SQL never touches"))

    # Tables the model was never shown: it used a name from memory or from an example.
    unexpected = sorted(facts.tables - set(shown_tables or facts.tables))
    for t in unexpected:
        findings.append(Finding(code="table_not_in_prompt", severity="minor",
                                message=f"the SQL uses table {t}, which schema linking did not select for this question"))

    if not expectations and not unexpected:
        return Signal(name="coverage", applicable=False,
                      summary="the question used no glossary term or named entity, so there was nothing to check",
                      evidence={"sql_tables": sorted(facts.tables)})

    met = sum(ok for _, ok, _ in expectations)
    base = met / len(expectations) if expectations else 1.0
    score = max(0.0, base - 0.15 * len(unexpected))
    return Signal(name="coverage", score=score,
                  summary=f"{met}/{len(expectations)} expected terms/entities covered" if expectations
                  else "uses tables outside the linked schema",
                  findings=findings,
                  evidence={"expected": [{"what": l, "needs": n, "covered": ok} for l, ok, n in expectations],
                            "sql_tables": sorted(facts.tables)})
