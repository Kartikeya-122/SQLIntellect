"""The verifier: run every hallucination check on an executed answer and score it.

Order and cost (local 7B model, measured in docs/learning/phase-03-*.md):
  grounding, coverage, sanity   - parse tree + result rows only: milliseconds, no LLM
  back-translation              - 2 LLM calls (describe blind, then judge) + 1 embedding
  agreement                     - 1 LLM call + one more trip through guardrails and sandbox

The second query in `agreement` is LLM output like any other: it goes through the SAME
guardrails, cost check and read-only sandbox (`run_sql`). The verifier never executes
anything itself.

A failing check (LLM timeout, invalid JSON) is recorded and marked not-applicable; it
never crashes the answer. Fewer checks then means less evidence, which the combiner's
thin-evidence rule turns into a lower ceiling, not a higher score.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from pydantic import BaseModel, Field

from sqlintellect.guardrails.models import QueryResult
from sqlintellect.llm import LLMClient, LLMError
from sqlintellect.prompting.builder import BuiltPrompt
from sqlintellect.prompting.models import SchemaInfo, SQLDraft
from sqlintellect.verification.agreement import alternative_prompt, compare_results
from sqlintellect.verification.backtranslate import check_back_translation
from sqlintellect.verification.confidence import DEFAULT_WEIGHTS, combine
from sqlintellect.verification.coverage import check_coverage
from sqlintellect.verification.grounding import check_grounding
from sqlintellect.verification.models import ConfidenceReport, Finding, Signal
from sqlintellect.verification.sanity import check_results
from sqlintellect.verification.sqlfacts import extract

log = logging.getLogger(__name__)

RunSQL = Callable[[str, str], QueryResult]  # (sql, source) -> result, through ALL guardrails


class VerifyConfig(BaseModel):
    enabled: bool = True
    back_translation: bool = True
    agreement: bool = True
    grounding: bool = True
    coverage: bool = True
    sanity: bool = True
    weights: dict[str, float] = Field(default_factory=lambda: dict(DEFAULT_WEIGHTS))


def _normalise_sql(sql: str) -> str:
    return " ".join(sql.lower().replace(";", " ").split())


class Verifier:
    def __init__(self, llm: LLMClient, schema: SchemaInfo, config: VerifyConfig | None = None,
                 verify_llm: LLMClient | None = None, max_prompt_tokens: int = 3500):
        self.llm, self.schema = llm, schema
        self.cfg = config or VerifyConfig()
        # The second, independent attempt may use a different model to decorrelate errors.
        self.verify_llm = verify_llm or llm
        self.max_prompt_tokens = max_prompt_tokens

    # ------------------------------------------------------------------ public

    def verify(self, question: str, built: BuiltPrompt, result: QueryResult, run_sql: RunSQL,
               model_confidence: float | None = None,
               alternative: SQLDraft | None = None) -> ConfidenceReport:
        """Score an answer that was generated from `question` and executed successfully.
        `alternative` lets callers (the planted-hallucination demo) reuse one second attempt."""
        sql = result.validation.sql_in if result.validation else (result.sql or "")
        facts = extract(sql, self.schema)
        tables = sorted(facts.tables)
        linked = built.linked
        signals: list[Signal] = []

        if self.cfg.grounding:
            signals.append(self._timed(lambda: check_grounding(question, facts, self.schema)))
        if self.cfg.coverage:
            signals.append(self._timed(lambda: check_coverage(linked, facts, built.tables)))
        if self.cfg.sanity and result.execution:
            signals.append(self._timed(lambda: check_results(result.execution, facts, self.schema)))
        if self.cfg.back_translation:
            glossary = linked.glossary if linked else []
            signals.append(self._timed(lambda: check_back_translation(
                self.llm, question, sql, self.schema, tables, glossary), name="back_translation"))
        if self.cfg.agreement and linked is not None:
            signals.append(self._timed(lambda: self._agreement(question, built, result, run_sql, alternative),
                                       name="agreement"))
        report = combine(signals, self.cfg.weights, model_confidence)
        log.info("verified", extra={"score": report.score, "band": report.band,
                                    "findings": [f.code for f in report.findings]})
        return report

    def verify_user_sql(self, result: QueryResult) -> ConfidenceReport:
        """User-typed SQL has no question to compare against: only the result's shape can be checked."""
        signals = []
        if self.cfg.sanity and result.execution:
            sql = result.validation.sql_in if result.validation else (result.sql or "")
            signals.append(self._timed(lambda: check_results(result.execution, extract(sql, self.schema), self.schema)))
        return combine(signals, self.cfg.weights)

    def generate_alternative(self, question: str, built: BuiltPrompt) -> SQLDraft:
        alt = alternative_prompt(self.schema, built.linked, question, self.max_prompt_tokens)
        return self.verify_llm.generate_structured(alt.user, SQLDraft, system=alt.system)

    # ------------------------------------------------------------------ internals

    def _timed(self, fn: Callable[[], Signal], name: str = "") -> Signal:
        t = time.perf_counter()
        try:
            sig = fn()
        except (LLMError, ValueError) as err:
            log.warning("verification check failed", extra={"check": name, "error": str(err)})
            sig = Signal(name=name or "unknown", applicable=False, summary=f"check could not run: {err}"[:300])
        sig.elapsed_ms = round((time.perf_counter() - t) * 1000, 1)
        return sig

    def _agreement(self, question: str, built: BuiltPrompt, primary: QueryResult, run_sql: RunSQL,
                   alternative: SQLDraft | None) -> Signal:
        alt = alternative or self.generate_alternative(question, built)
        ev = {"alternative_sql": alt.sql, "alternative_model": getattr(self.verify_llm, "model", self.verify_llm.name)}
        if alt.needs_clarification:
            return Signal(name="agreement", score=0.5, summary="the second attempt found the question ambiguous",
                          findings=[Finding(code="alternative_asked_clarification", severity="minor",
                                            message=f"an independent attempt asked: {alt.clarifying_question}")],
                          evidence=ev)
        if not alt.sql.strip():
            return Signal(name="agreement", score=0.3, summary="the second attempt said the data cannot answer this",
                          findings=[Finding(code="alternative_declined", severity="major", cap=0.6,
                                            message="an independent attempt concluded the database cannot answer this question")],
                          evidence=ev)
        second = run_sql(alt.sql, "llm")  # the SAME guardrails as any other LLM SQL
        if second.status != "ok" or second.execution is None or primary.execution is None:
            reason = second.error or ", ".join(v.reason for v in (second.validation.violations if second.validation else []))
            return Signal(name="agreement", applicable=False,
                          summary=f"the second attempt could not be run ({second.status}): {reason}"[:300],
                          evidence=ev)
        cmp = compare_results(primary.execution, second.execution)
        # Disagreement says ONE of the two answers is wrong, not which. Check the checker: if
        # the second attempt has its own grounding problems (it invented a time window,
        # forgot to aggregate...), the disagreement is explained by IT and says little about
        # the primary answer.
        alt_problems = []
        if cmp.verdict != "identical" and cmp.verdict != "same_answer_extra_columns":
            try:
                alt_g = check_grounding(question, extract(alt.sql, self.schema), self.schema)
                alt_problems = [f.code for f in alt_g.findings if f.severity in ("major", "critical")]
            except Exception:  # noqa: BLE001 - an unparseable alternative already failed guardrails
                alt_problems = []
        same_sql = _normalise_sql(alt.sql) == _normalise_sql(primary.validation.sql_in if primary.validation else primary.sql or "")
        # Identical SQL text is agreement without independence: worth less than two
        # different queries arriving at the same rows.
        score = round(cmp.score * (0.9 if same_sql else 1.0), 3)
        ev |= {"verdict": cmp.verdict, "detail": cmp.detail, "same_sql": same_sql,
               "alternative_rows": second.execution.rows[:5], "alternative_problems": alt_problems}
        findings = []
        if alt_problems:
            return Signal(name="agreement", score=0.5,
                          summary=f"{cmp.verdict}, but the second attempt has its own problems ({', '.join(alt_problems)})",
                          findings=[Finding(code="alternative_unreliable", severity="minor",
                                            message=f"an independent query disagreed ({cmp.detail}) but it is itself suspect: "
                                                    f"{', '.join(alt_problems)}")],
                          evidence=ev)
        if cmp.verdict == "different":
            findings.append(Finding(code="independent_answers_disagree", severity="major", cap=0.6,
                                    message=f"an independent query gave a different answer: {cmp.detail}"))
        elif cmp.verdict == "partial":
            findings.append(Finding(code="independent_answers_partly_disagree", severity="minor",
                                    message=f"an independent query only partly agrees: {cmp.detail}"))
        return Signal(name="agreement", score=score, summary=f"{cmp.verdict.replace('_', ' ')}: {cmp.detail}",
                      findings=findings, evidence=ev)
