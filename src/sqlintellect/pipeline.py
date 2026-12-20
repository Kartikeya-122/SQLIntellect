"""The query pipeline: question -> draft -> guardrails -> cost check -> sandboxed execution.

SQL from the LLM and SQL typed by a user take the SAME path (`run_sql`). There is no
"trusted" source of SQL in this system.
"""

from __future__ import annotations

import logging

from sqlalchemy import Engine

from sqlintellect.guardrails import GuardrailConfig, QueryResult, Validator
from sqlintellect.guardrails.models import RuleResult
from sqlintellect.guardrails.sandbox import SandboxError, execute, explain_cost
from sqlintellect.llm import LLMClient, LLMError
from sqlintellect.prompting import PromptEngine

log = logging.getLogger(__name__)


class QueryService:
    def __init__(self, llm: LLMClient, readonly_engine: Engine, config: GuardrailConfig | None = None):
        self.prompt_engine = PromptEngine(llm, readonly_engine)
        self.db = readonly_engine
        cfg = config or GuardrailConfig()
        if cfg.allowed_tables is None:
            # Allowlist = the tables our semantic layer knows about, discovered at startup.
            cfg = cfg.model_copy(update={"allowed_tables": set(self.prompt_engine.schema.tables)})
        self.cfg = cfg
        self.validator = Validator(cfg)

    def ask(self, question: str) -> QueryResult:
        try:
            _, draft = self.prompt_engine.generate(question)
        except LLMError as err:
            return QueryResult(status="error", question=question, error=str(err))
        base = dict(question=question, explanation=draft.explanation, model_confidence=draft.confidence)
        if draft.needs_clarification:
            return QueryResult(status="clarification", clarifying_question=draft.clarifying_question,
                               interpretations=draft.interpretations, **base)
        if not draft.sql.strip():
            return QueryResult(status="cannot_answer", **base)
        result = self.run_sql(draft.sql, source="llm")
        return result.model_copy(update=base)

    def run_sql(self, sql: str, source: str = "user") -> QueryResult:
        if not self.cfg.enabled:
            log.warning("guardrails DISABLED: executing raw SQL", extra={"source": source})
            return self._execute(QueryResult(status="ok", source=source, sql=sql), sql)

        report = self.validator.validate(sql)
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
