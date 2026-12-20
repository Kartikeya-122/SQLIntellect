"""Load generated rows into Postgres using the ADMIN role (the app role cannot write)."""

from __future__ import annotations

from sqlalchemy import Engine, text

from sqlintellect.datagen.generator import Rows

# Parents before children, so foreign keys are satisfied as we insert.
LOAD_ORDER = [
    "assignment_groups", "users", "configuration_items", "sla_definitions", "incidents",
    "incident_slas", "catalog_items", "requests", "request_items", "changes",
]


def load(engine: Engine, rows: Rows) -> dict[str, int]:
    counts: dict[str, int] = {}
    with engine.begin() as conn:  # one transaction: all tables load or none do
        # Reverse order so children are deleted before parents. Makes seeding re-runnable.
        for table in reversed(LOAD_ORDER):
            conn.execute(text(f"DELETE FROM {table}"))  # noqa: S608 - table names are our constants
        for table in LOAD_ORDER:
            data = rows[table]
            cols = list(data[0])
            stmt = text(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})")  # noqa: S608
            # users.manager_id is a self-reference: rows are ordered so managers come first.
            conn.execute(stmt, data)
            counts[table] = len(data)
    return counts
