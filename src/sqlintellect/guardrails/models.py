"""Result types for guardrails and execution."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from sqlintellect.verification.models import ConfidenceReport


class RuleResult(BaseModel):
    rule: str
    passed: bool
    reason: str = ""


class ValidationReport(BaseModel):
    allowed: bool
    sql_in: str                      # exactly what we were given
    sql_out: str | None = None       # regenerated from the AST, with LIMIT enforced: this is what runs
    results: list[RuleResult] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)    # derived from the parse tree, not the LLM's claim
    columns: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)     # non-blocking rewrites (e.g. "added LIMIT 100")
    explain_cost: float | None = None

    @property
    def violations(self) -> list[RuleResult]:
        return [r for r in self.results if not r.passed]


class ExecutionResult(BaseModel):
    columns: list[str]
    rows: list[list[Any]]
    row_count: int
    truncated: bool          # more rows existed than we fetched
    elapsed_ms: float


Status = Literal["ok", "blocked", "clarification", "cannot_answer", "error"]


class QueryResult(BaseModel):
    status: Status
    question: str | None = None
    source: Literal["llm", "user"] = "llm"   # user-edited SQL goes through the same checks
    sql: str | None = None                   # the SQL as proposed
    executed_sql: str | None = None
    explanation: str = ""
    model_confidence: float | None = None    # the model's self-report: shown for contrast, never trusted
    clarifying_question: str = ""
    interpretations: list[str] = Field(default_factory=list)
    validation: ValidationReport | None = None
    execution: ExecutionResult | None = None
    confidence: ConfidenceReport | None = None  # Phase 3: verified confidence with its breakdown
    error: str = ""
