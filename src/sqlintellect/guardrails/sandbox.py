"""Execution sandbox: the layers that do NOT depend on our parser being right.

Every query runs:
  1. as the SELECT-only role            (database privileges: writes are impossible)
  2. inside a READ ONLY transaction     (a second, independent write barrier)
  3. with a statement_timeout set by OUR code for this transaction only
     (the role default can be overridden by the session: finding T-001)
  4. as a server-side PREPARED statement (Postgres refuses multiple statements
     in one prepared statement, so 'SELECT 1; SET ...' cannot run even if the
     parser were bypassed)
  5. with a hard cap on rows fetched     (memory safety even if LIMIT were missing)
and the transaction is always ROLLED BACK, never committed.
"""

from __future__ import annotations

import json
import time

from sqlalchemy import Engine

from sqlintellect.guardrails.models import ExecutionResult


class SandboxError(RuntimeError):
    """The database refused or failed the query. Message is safe to show to users."""


def _cursor_session(engine: Engine, timeout_ms: int, read_only: bool):
    raw = engine.raw_connection()
    cur = raw.cursor()
    # read_only=False exists ONLY to demonstrate that the privilege layer holds by itself;
    # it explicitly switches the transaction to READ WRITE (overriding the role default).
    cur.execute("SET TRANSACTION READ ONLY" if read_only else "SET TRANSACTION READ WRITE")
    # set_config(..., true) == SET LOCAL: applies to this transaction only. Our code sets
    # it, with a bound parameter; the LLM's SQL cannot touch it (SET/set_config are blocked,
    # and multi-statement input is refused by the prepared-statement protocol).
    cur.execute("SELECT set_config('statement_timeout', %s, true)", (str(int(timeout_ms)),))
    return raw, cur


def execute(engine: Engine, sql: str, *, timeout_ms: int = 5000, max_rows: int = 1000,
            read_only_transaction: bool = True) -> ExecutionResult:
    raw, cur = _cursor_session(engine, timeout_ms, read_only_transaction)
    try:
        start = time.perf_counter()
        cur.execute(sql, prepare=True)
        if cur.description is None:
            raise SandboxError("statement returned no rows")
        cols = [d.name for d in cur.description]
        rows = cur.fetchmany(max_rows + 1)  # one extra row tells us whether we truncated
        elapsed = (time.perf_counter() - start) * 1000
        truncated = len(rows) > max_rows
        rows = [list(r) for r in rows[:max_rows]]
        return ExecutionResult(columns=cols, rows=rows, row_count=len(rows), truncated=truncated,
                               elapsed_ms=round(elapsed, 1))
    except SandboxError:
        raise
    except Exception as err:  # psycopg errors: permission denied, read-only, timeout, syntax
        raise SandboxError(f"{type(err).__name__}: {str(err).splitlines()[0]}") from err
    finally:
        raw.rollback()  # never commit, whatever happened
        raw.close()


def explain_cost(engine: Engine, sql: str, *, timeout_ms: int = 5000) -> float:
    """Planner's estimated total cost. Plain EXPLAIN plans the query WITHOUT running it.
    Only ever called with SQL that has already passed the validator (EXPLAIN ANALYZE
    would execute it, which is why we build the EXPLAIN text ourselves)."""
    raw, cur = _cursor_session(engine, timeout_ms, read_only=True)
    try:
        cur.execute(f"EXPLAIN (FORMAT JSON) {sql}", prepare=True)  # noqa: S608 - validated SQL only
        plan = cur.fetchone()[0]
        plan = json.loads(plan) if isinstance(plan, str) else plan
        return float(plan[0]["Plan"]["Total Cost"])
    except Exception as err:
        raise SandboxError(f"{type(err).__name__}: {str(err).splitlines()[0]}") from err
    finally:
        raw.rollback()
        raw.close()
