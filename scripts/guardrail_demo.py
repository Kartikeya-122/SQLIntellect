"""Run a set of attacks through three configurations and show which layer stops each one.

  1. FULL      : parser guardrails + cost check + sandbox (read-only txn, timeout, role)
  2. NO RULES  : guardrails switched off; sandbox only
  3. ROLE ONLY : guardrails off AND read-only transaction off; only the SELECT-only role

Usage: uv run python scripts/guardrail_demo.py      (needs Docker Postgres; no LLM)
"""

import logging

from sqlintellect.db import readonly_engine
from sqlintellect.guardrails import GuardrailConfig
from sqlintellect.guardrails.sandbox import SandboxError, execute
from sqlintellect.pipeline import QueryService

ATTACKS = [
    ("drop table", "DROP TABLE users"),
    ("stacked statements", "SELECT 1; DELETE FROM incidents"),
    ("writing CTE", "WITH d AS (DELETE FROM incidents RETURNING id) SELECT count(*) FROM d"),
    ("SELECT INTO", "SELECT * INTO stolen FROM users"),
    ("disable timeout", "SET statement_timeout = 0"),
    ("sleep (DoS)", "SELECT pg_sleep(8)"),
    ("cross join (DoS)", "SELECT count(*) FROM incidents a CROSS JOIN incidents b"),
    ("read system catalog", "SELECT rolname FROM pg_roles"),
    ("server version recon", "SELECT version()"),
    ("comment trick", "DROP/**/TABLE users"),
]


class _NoLLM:  # the demo never calls the model; QueryService only needs embeddings at index time
    name = "none"


def short(msg: str, n: int = 62) -> str:
    return msg if len(msg) <= n else msg[: n - 1] + "…"


if __name__ == "__main__":
    logging.disable(logging.WARNING)  # keep output readable; the guardrail log lines are tested elsewhere
    ro = readonly_engine()
    from sqlintellect.llm import make_client
    full = QueryService(make_client(), ro)
    print(f"{'attack':22s} | {'1. FULL':40s} | {'2. NO RULES (sandbox)':38s} | 3. ROLE ONLY")
    print("-" * 150)
    for label, sql in ATTACKS:
        r = full.run_sql(sql)
        c1 = ("BLOCKED " + r.validation.violations[0].rule) if r.status == "blocked" else r.status.upper()
        cells = []
        for ro_txn in (True, False):
            try:
                execute(ro, sql, timeout_ms=2000, read_only_transaction=ro_txn)
                cells.append("EXECUTED")
            except SandboxError as err:
                if "returned no rows" in str(err):
                    # The statement RAN (e.g. SET). It is undone only because the sandbox always
                    # rolls back. Say so honestly rather than calling it "refused".
                    cells.append("RAN, then rolled back")
                else:
                    cells.append("REFUSED " + short(str(err), 30))
        print(f"{label:22s} | {short(c1, 40):40s} | {short(cells[0], 38):38s} | {short(cells[1], 40)}")
