"""Data structures for the prompt engine."""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator


class ColumnInfo(BaseModel):
    name: str
    type: str
    nullable: bool
    primary_key: bool = False
    description: str = ""
    sample_values: list[str] = Field(default_factory=list)  # only for low-cardinality categoricals


class ForeignKey(BaseModel):
    column: str
    ref_table: str
    ref_column: str


class TableInfo(BaseModel):
    name: str
    description: str = ""
    columns: list[ColumnInfo]
    foreign_keys: list[ForeignKey] = Field(default_factory=list)

    def column(self, name: str) -> ColumnInfo:
        return next(c for c in self.columns if c.name == name)


class SchemaInfo(BaseModel):
    tables: dict[str, TableInfo]
    data_as_of: str  # the latest date in the data; "today" for relative-date questions
    data_start: str = ""  # the earliest date in the data; results far outside [start, as_of] are suspicious
    # Names in small lookup tables (teams, catalog items): lets us link 'Network Operations' to its table.
    lookup_values: dict[str, list[str]] = Field(default_factory=dict)


class GlossaryEntry(BaseModel):
    term: str
    aliases: list[str] = Field(default_factory=list)
    definition: str
    tables: list[str] = Field(default_factory=list)  # tables needed to apply this definition
    # A term is "ambiguous" when the business meaning is genuinely undecided.
    interpretations: list[str] = Field(default_factory=list)
    # Columns that SQL applying this definition must touch (any one is enough). Used by the
    # Phase 3 coverage check: "open incidents" with no state/resolved_at column is suspicious.
    # "table.*" means "this table appears at all".
    evidence_columns: list[str] = Field(default_factory=list)


class FewShotExample(BaseModel):
    question: str
    draft: "SQLDraft"
    tables: list[str] = Field(default_factory=list)  # for tests and retrieval


class SQLDraft(BaseModel):
    """What we ask the LLM to return. Flat on purpose: small local models follow flat
    schemas far more reliably than nested/optional ones.

    `confidence`, `tables_used` and `columns_used` are the MODEL'S CLAIMS. The guardrails
    derive the real tables/columns from the parsed SQL, and Phase 3 replaces the
    self-reported confidence with a verified one. Nothing here is trusted.
    """

    reasoning: str = Field(description="One or two sentences: which tables/joins/filters and why.")
    needs_clarification: bool = Field(description="True only if the question has several materially different meanings.")
    clarifying_question: str = Field(default="", description="Short question to the user; empty unless needs_clarification.")
    interpretations: list[str] = Field(default_factory=list, description="2-4 concrete readings; empty unless needs_clarification.")
    sql: str = Field(default="", description="One PostgreSQL SELECT statement; empty if needs_clarification or unanswerable.")
    explanation: str = Field(default="", description="One plain-English sentence for a non-technical user: what the query returns.")
    confidence: float = Field(default=0.5, ge=0.0, le=1.0, description="Your confidence (0-1) that the SQL answers the question as asked.")
    tables_used: list[str] = Field(default_factory=list)
    columns_used: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _consistent(self) -> "SQLDraft":
        if self.needs_clarification:
            if not self.clarifying_question or len(self.interpretations) < 2:
                raise ValueError("clarification needs a question and at least 2 interpretations")
            if self.sql:
                raise ValueError("do not return SQL when asking for clarification")
        return self


FewShotExample.model_rebuild()
