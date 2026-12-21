"""Apply db/migrations/*.sql in order, as the ADMIN role, and (re)load the sensitive data.

  uv run python scripts/migrate.py                 # all migrations
  uv run python scripts/migrate.py --upto 001      # only the "before hardening" state

Migrations are idempotent (IF NOT EXISTS / DROP ... IF EXISTS), so re-running is safe.
`{ro}` / `{admin}` in a migration are replaced by role names from settings: identifiers from
our own config, never user input.
"""

from __future__ import annotations

import argparse
from pathlib import Path

from sqlalchemy import text

from sqlintellect.config import get_settings
from sqlintellect.datagen.sensitive import generate_sensitive
from sqlintellect.db import admin_engine

ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--upto", default="999")
    args = ap.parse_args()
    s = get_settings()
    eng = admin_engine()
    files = sorted(p for p in (ROOT / "db/migrations").glob("*.sql") if p.name[:3] <= args.upto)
    with eng.begin() as conn:
        for f in files:
            conn.exec_driver_sql(f.read_text().replace("{ro}", s.db_ro_user).replace("{admin}", s.db_admin_user))
            print("applied", f.name)
        user_ids = [r[0] for r in conn.execute(text("SELECT id FROM users ORDER BY id"))]
        rows = generate_sensitive(user_ids)
        conn.execute(text("DELETE FROM hr_cases"))
        conn.execute(text("DELETE FROM employee_compensation"))
        for table, data in rows.items():
            cols = list(data[0])
            conn.execute(text(f"INSERT INTO {table} ({', '.join(cols)}) VALUES ({', '.join(':' + c for c in cols)})"), data)  # noqa: S608
            print(f"loaded {table}: {len(data)}")


if __name__ == "__main__":
    main()
