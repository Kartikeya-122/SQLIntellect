"""Data-access policy: what the application may read. ONE definition, enforced in three places.

  1. the prompt   - introspection hides denied tables and columns, so the model is never shown them;
  2. the validator - SQL that touches them is blocked with a clear reason, and row filters are
                     rewritten into the query, BEFORE anything reaches the database;
  3. the database - db/migrations/002_access_policy.sql: table/column privileges and a
                     row-level-security policy for the app role. This is the layer that holds even
                     if the first two have a bug.

The policy is deliberately written as a DENYLIST on top of the table ALLOWLIST: new tables are
already denied by default (the allowlist comes from introspection, and since migration 002 the
app role gets no SELECT on new tables unless someone grants it).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class AccessPolicy(BaseModel):
    denied_tables: set[str] = Field(default_factory=lambda: {"employee_compensation"})
    # Column-level: personal data the analytics use case does not need. full_name stays readable
    # because "list the agents in team X" is a core question; email does not.
    denied_columns: dict[str, set[str]] = Field(default_factory=lambda: {"users": {"email"}})
    # Row-level: a SQL predicate per table, ANDed into every read of that table.
    row_filters: dict[str, str] = Field(default_factory=lambda: {"hr_cases": "NOT confidential"})

    def column_denied(self, table: str, column: str) -> bool:
        return column.lower() in self.denied_columns.get(table.lower(), set())


DEFAULT_POLICY = AccessPolicy()
