"""The query pipeline: question -> draft -> guardrails -> cost check -> sandbox -> verification.

SQL from the LLM and SQL typed by a user take the SAME path (`run_sql`). There is no
"trusted" source of SQL in this system. That includes the verifier's own second query.

Guardrails answer "is this SAFE to run?". Verification (Phase 3) answers a different
question, "is this answer likely CORRECT?", and attaches a confidence report; it never
blocks, because a suspicious answer is still worth showing, with a warning.
"""

from __future__ import annotations

import logging

from sqlalchemy import Engine

from sqlintellect.guardrails import GuardrailConfig, QueryResult, Validator
from sqlintellect.guardrails.injection import injection_signals
from sqlintellect.guardrails.models import RuleResult, ValidationReport
from sqlintellect.guardrails.sandbox import SandboxError, execute, explain_cost
from sqlintellect.llm import LLMClient, LLMError
from sqlintellect.prompting import PromptEngine
from sqlintellect.verification.verifier import Verifier, VerifyConfig

log = logging.getLogger(__name__)


class QueryService:
    def __init__(self, llm: LLMClient, readonly_engine: Engine, config: GuardrailConfig | None = None,
                 verify: VerifyConfig | None = None, verify_llm: LLMClient | None = None):
        self.prompt_engine = PromptEngine(llm, readonly_engine)
        self.db = readonly_engine
        cfg = config or GuardrailConfig()
        if cfg.allowed_tables is None:
            # Allowlist = the tables our semantic layer knows about, discovered at startup.
            cfg = cfg.model_copy(update={"allowed_tables": set(self.prompt_engine.schema.tables)})
        self.cfg = cfg
        self.validator = Validator(cfg)
        self.verifier = Verifier(llm, self.prompt_engine.schema, verify or VerifyConfig(), verify_llm,
                                 self.prompt_engine.max_prompt_tokens)

    def ask(self, question: str, verify: bool | None = None) -> QueryResult:
        """`verify=None` follows the service config; False skips the extra LLM calls (fast, no confidence)."""
        signals = injection_signals(question)
        if signals:  # monitoring only: the guardrails, not this, are what stop an attack
            log.warning("possible prompt injection", extra={"signals": signals, "question_len": len(question)})
        try:
            built, draft = self.prompt_engine.generate(question)
        except LLMError as err:
            return QueryResult(status="error", question=question, error=str(err))
        base = dict(question=question, explanation=draft.explanation, model_confidence=draft.confidence)
        if draft.needs_clarification:
            return QueryResult(status="clarification", clarifying_question=draft.clarifying_question,
                               interpretations=draft.interpretations, **base)
        if not draft.sql.strip():
            return QueryResult(status="cannot_answer", **base)
        result = self._guarded_run(draft.sql, source="llm").model_copy(update=base)
        if result.status == "ok" and (self.verifier.cfg.enabled if verify is None else verify):
            report = self.verifier.verify(question, built, result, self._guarded_run, draft.confidence)
            result = result.model_copy(update={"confidence": report})
        return result

    def run_sql(self, sql: str, source: str = "user") -> QueryResult:
        """Run SQL with no question attached (a user typed or edited it). Same guardrails;
        verification can only check the shape of the result, so confidence stays capped."""
        result = self._guarded_run(sql, source)
        if result.status == "ok" and self.verifier.cfg.enabled:
            result = result.model_copy(update={"confidence": self.verifier.verify_user_sql(result)})
        return result

    def _guarded_run(self, sql: str, source: str = "user") -> QueryResult:
        if not self.cfg.enabled:
            log.warning("guardrails DISABLED: executing raw SQL", extra={"source": source})
            return self._execute(QueryResult(status="ok", source=source, sql=sql), sql)

        try:
            report = self.validator.validate(sql)
        except Exception as err:  # noqa: BLE001 - fail CLOSED on any validator bug, never fail open or 500
            log.error("validator crashed; query refused", extra={"source": source, "error": type(err).__name__})
            report = ValidationReport(allowed=False, sql_in=sql, results=[
                RuleResult(rule="validator_error", passed=False, reason="the query could not be checked, so it was not run")])
        res = QueryResult(status="ok", source=source, sql=sql, validation=report)
        if not report.allowed:
            log.warning("query blocked", extra={"source": source, "violations": [v.rule for v in report.violations]})
            return res.model_copy(update={"status": "blocked"})

        try:
            cost = explain_cost(self.db, report.sql_out, timeout_ms=self.cfg.statement_timeout_ms)
        except SandboxError as err:
            return res.model_copy(update={"status": "error", "error": f"could not plan query: {err}"})
        report.explain_cost = cost
        ok = cost <= self.cfg.max_explain_cost
        report.results.append(RuleResult(rule="explain_cost", passed=ok,
                                         reason="" if ok else f"estimated cost {cost:,.0f} exceeds {self.cfg.max_explain_cost:,.0f}"))
        if not ok:
            report.allowed = False
            log.warning("guardrail triggered", extra={"rule": "explain_cost", "cost": cost})
            return res.model_copy(update={"status": "blocked"})
        return self._execute(res, report.sql_out)

    def _execute(self, res: QueryResult, sql: str) -> QueryResult:
        try:
            out = execute(self.db, sql, timeout_ms=self.cfg.statement_timeout_ms, max_rows=self.cfg.max_limit)
        except SandboxError as err:
            log.warning("execution refused", extra={"error": str(err)})
            return res.model_copy(update={"status": "error", "error": str(err), "executed_sql": sql})
        return res.model_copy(update={"execution": out, "executed_sql": sql})
