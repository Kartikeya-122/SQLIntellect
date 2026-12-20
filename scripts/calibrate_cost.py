"""Measure planner cost of known-good vs known-expensive queries, to choose max_explain_cost.

Usage: uv run python scripts/calibrate_cost.py
Every number in docs/learning/phase-02 about cost comes from this script.
"""

import time

from sqlintellect.db import readonly_engine
from sqlintellect.guardrails import GuardrailConfig, Validator
from sqlintellect.guardrails.sandbox import SandboxError, execute, explain_cost
from sqlintellect.prompting.examples import EXAMPLES, render_sql
from sqlintellect.prompting.introspect import introspect

EXPENSIVE = {
    "cross join incidents x incidents": "SELECT count(*) FROM incidents a CROSS JOIN incidents b",
    "cross join incidents x slas": "SELECT count(*) FROM incidents a, incident_slas b",
    "3-way cross join (small tables)": "SELECT count(*) FROM users a, users b, assignment_groups c",
    "self-join on non-key column": "SELECT count(*) FROM incidents a JOIN incidents b ON a.category = b.category",
    "correlated subquery per row": "SELECT i.id, (SELECT count(*) FROM incidents j WHERE j.opened_at < i.opened_at) FROM incidents i",
}

if __name__ == "__main__":
    engine = readonly_engine()
    schema = introspect(engine)
    v = Validator(GuardrailConfig(allowed_tables=set(schema.tables), max_explain_cost=float("inf")))
    print(f"{'query':58s} {'valid':>5s} {'cost':>14s} {'runtime':>10s}")
    for e in [e for e in EXAMPLES if e.draft.sql]:
        sql = render_sql(e, schema.data_as_of).draft.sql
        r = v.validate(sql)
        cost = explain_cost(engine, r.sql_out) if r.allowed else float("nan")
        t = time.perf_counter(); execute(engine, r.sql_out); ms = (time.perf_counter() - t) * 1000
        print(f"GOOD {e.question[:53]:53s} {str(r.allowed):>5s} {cost:>14,.0f} {ms:>8.0f}ms"
              + ("" if r.allowed else f"  {[x.reason for x in r.violations]}"))
    for label, sql in EXPENSIVE.items():
        r = v.validate(sql)
        cost = explain_cost(engine, r.sql_out)
        t = time.perf_counter()
        try:
            execute(engine, r.sql_out, timeout_ms=5000); ms = f"{(time.perf_counter() - t) * 1000:.0f}ms"
        except SandboxError as err:
            ms = "TIMEOUT" if "timeout" in str(err).lower() or "cancel" in str(err).lower() else "ERR"
        print(f"BAD  {label:53s} {str(r.allowed):>5s} {cost:>14,.0f} {ms:>10s}")
