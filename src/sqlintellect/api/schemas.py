"""Request and response models: the public contract of the API.

These are separate from the internal models on purpose. `QueryResult` is what the pipeline
produces; `QueryResponse` is what we promise to clients. Changing internals must not
silently change the contract (and the OpenAPI docs are generated from THESE).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from sqlintellect.guardrails.models import QueryResult

MAX_QUESTION = 500
MAX_SQL = 5000


class QueryRequest(BaseModel):
    """Ask a question in English, OR submit SQL (typically an edit of an earlier answer)."""

    question: str | None = Field(default=None, min_length=3, max_length=MAX_QUESTION,
                                 description="A question in English. The model writes the SQL.")
    sql: str | None = Field(default=None, min_length=1, max_length=MAX_SQL,
                            description="SQL to run directly. It passes through EXACTLY the same guardrails as model SQL.")
    parent_id: int | None = Field(default=None, description="History id of the answer this SQL edits (for feedback and evals).")
    verify: bool = Field(default=True, description="Run hallucination checks (adds ~10-20 s on a local model). Ignored for `sql`.")

    @model_validator(mode="after")
    def _exactly_one(self) -> "QueryRequest":
        if (self.question is None) == (self.sql is None):
            raise ValueError("send exactly one of `question` or `sql`")
        if self.parent_id is not None and self.sql is None:
            raise ValueError("`parent_id` only makes sense together with `sql`")
        return self


class QueryResponse(QueryResult):
    """The pipeline's result plus the history id, so a client can attach feedback or an edit to it."""

    id: int


class FeedbackRequest(BaseModel):
    verdict: Literal["correct", "incorrect"]
    corrected_sql: str | None = Field(default=None, max_length=MAX_SQL,
                                      description="Optional, for `incorrect`: the SQL you believe is right. Must pass the guardrails.")
    note: str = Field(default="", max_length=MAX_QUESTION)

    @model_validator(mode="after")
    def _only_for_incorrect(self) -> "FeedbackRequest":
        if self.corrected_sql and self.verdict != "incorrect":
            raise ValueError("`corrected_sql` is only accepted with verdict 'incorrect'")
        return self


class FeedbackResponse(BaseModel):
    feedback_id: int
    review_status: Literal["pending"] = "pending"
    message: str = "Recorded. It becomes an eval case or example only after a human approves it."


class ColumnOut(BaseModel):
    name: str
    type: str
    nullable: bool
    primary_key: bool
    description: str


class ForeignKeyOut(BaseModel):
    column: str
    ref_table: str
    ref_column: str


class TableOut(BaseModel):
    name: str
    description: str
    columns: list[ColumnOut]
    foreign_keys: list[ForeignKeyOut]


class SchemaResponse(BaseModel):
    data_start: str
    data_as_of: str
    tables: list[TableOut]


class ErrorResponse(BaseModel):
    detail: str


def jsonable_rows(result: QueryResult) -> QueryResult:
    """Decimal -> float so numeric columns stay numbers in JSON (pydantic would make them strings)."""
    if result.execution is None:
        return result
    rows = [[float(v) if isinstance(v, Decimal) else v for v in row] for row in result.execution.rows]
    return result.model_copy(update={"execution": result.execution.model_copy(update={"rows": rows})})
