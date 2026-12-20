"""Prove the database itself refuses writes from the app role.

Usage: uv run python scripts/check_roles.py
Every attempt below must be REFUSED. Exit code 1 if any succeeds.
"""

import sys

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from sqlintellect.db import readonly_engine

ATTEMPTS = [
    ("SELECT (should work)", "SELECT count(*) FROM incidents", True),
    ("INSERT", "INSERT INTO assignment_groups (id, name) VALUES (999, 'evil')", False),
    ("UPDATE", "UPDATE users SET active = false", False),
    ("DELETE", "DELETE FROM incidents", False),
    ("DROP TABLE", "DROP TABLE users", False),
    ("CREATE TABLE", "CREATE TABLE evil (id int)", False),
    ("TRUNCATE", "TRUNCATE incidents", False),
]

if __name__ == "__main__":
    engine, bad = readonly_engine(), 0
    for label, sql, should_succeed in ATTEMPTS:
        try:
            with engine.connect() as conn:
                conn.execute(text(sql))
            outcome, ok = "allowed", should_succeed
        except DBAPIError as err:
            outcome, ok = f"refused ({type(err.orig).__name__}: {str(err.orig).splitlines()[0]})", not should_succeed
        print(f"[{'OK ' if ok else 'BAD'}] {label:22s} -> {outcome}")
        bad += not ok
    sys.exit(1 if bad else 0)
