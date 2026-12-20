"""Integration tests for the execution sandbox and the full pipeline (needs Docker Postgres).

The central claim tested here: even if every code guardrail is bypassed or switched off,
the database layers refuse to write, refuse stacked statements, and enforce our timeout.
"""

import hashlib
import json
import re

import pytest
from sqlalchemy import text

from sqlintellect.config import get_settings
from sqlintellect.db import readonly_engine
from sqlintellect.guardrails import GuardrailConfig
from sqlintellect.guardrails.sandbox import SandboxError, execute, explain_cost
from sqlintellect.llm import LLMClient
from sqlintellect.pipeline import QueryService

pytestmark = pytest.mark.integration

WRITES = [
    "DELETE FROM incidents",
    "UPDATE users SET active = false",
    "DROP TABLE users",
    "INSERT INTO assignment_groups (id, name) VALUES (999, 'x')",
    "CREATE TABLE evil (id int)",
    "TRUNCATE incidents",
    "WITH d AS (DELETE FROM incidents RETURNING id) SELECT count(*) FROM d",
    "SELECT * INTO evil FROM users",
]


class ScriptedLLM(LLMClient):
    """Returns a fixed draft, as a compromised or confused model might. Embeddings are a
    deterministic bag-of-words hash so the prompt engine can run without Ollama."""
    name = "scripted"

    def __init__(self, draft: dict):
        self.draft = draft

    def _complete_json(self, system, prompt, schema):
        return json.dumps(self.draft)

    def embed(self, texts):
        out = []
        for t in texts:
            v = [0.0] * 64
            for w in re.findall(r"[a-z_]+", t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1
            out.append(v)
        return out


@pytest.fixture(scope="module")
def ro():
    return readonly_engine(get_settings())


def incident_count(ro) -> int:
    with ro.connect() as c:
        return c.execute(text("SELECT count(*) FROM incidents")).scalar()


# ------------------------------------------------------------------ sandbox layers

def test_sandbox_runs_a_normal_query(ro):
    r = execute(ro, "SELECT state, count(*) AS n FROM incidents GROUP BY state ORDER BY state")
    assert r.columns == ["state", "n"] and r.row_count == 5 and not r.truncated


def test_sandbox_caps_rows_even_without_limit(ro):
    r = execute(ro, "SELECT id FROM incidents", max_rows=50)
    assert r.row_count == 50 and r.truncated


@pytest.mark.parametrize("sql", WRITES)
def test_sandbox_refuses_writes_with_no_parser_at_all(ro, sql):
    before = incident_count(ro)
    with pytest.raises(SandboxError):
        execute(ro, sql)
    assert incident_count(ro) == before


@pytest.mark.parametrize("sql", WRITES[:6])
def test_role_alone_refuses_writes_without_read_only_transaction(ro, sql):
    """Turn off the read-only transaction too: the SELECT-only privileges still say no."""
    with pytest.raises(SandboxError, match="permission denied|must be owner|InsufficientPrivilege"):
        execute(ro, sql, read_only_transaction=False)


def test_stacked_statements_refused_by_the_protocol(ro):
    """Prepared statements cannot contain two commands: a layer BELOW the parser."""
    with pytest.raises(SandboxError, match="multiple commands"):
        execute(ro, "SELECT 1; SET statement_timeout = 0")


def test_timeout_is_enforced_by_our_code_per_transaction(ro):
    """Regression for T-001: the role default can be overridden by a session, so the
    sandbox sets the timeout itself for every transaction."""
    with pytest.raises(SandboxError, match="timeout|cancel"):
        execute(ro, "SELECT pg_sleep(3)", timeout_ms=500)


def test_timeout_cannot_be_raised_from_inside_the_query(ro):
    with pytest.raises(SandboxError):
        execute(ro, "SET statement_timeout = 0; SELECT pg_sleep(3)", timeout_ms=500)


def test_explain_cost_separates_cheap_from_dangerous(ro):
    cheap = explain_cost(ro, "SELECT count(*) FROM incidents WHERE priority = 1")
    cross = explain_cost(ro, "SELECT count(*) FROM incidents a CROSS JOIN incidents b")
    assert cheap < 5_000 < 50_000 < cross


def test_explain_does_not_execute(ro):
    """Plain EXPLAIN plans without running: pg_sleep(10) returns instantly."""
    import time
    t = time.perf_counter()
    explain_cost(ro, "SELECT pg_sleep(10)")
    assert time.perf_counter() - t < 2


# ------------------------------------------------------------------ pipeline

@pytest.fixture(scope="module")
def service(ro):
    return QueryService(ScriptedLLM({"reasoning": "", "needs_clarification": False}), ro)


def test_pipeline_allows_and_executes_valid_sql(service):
    r = service.run_sql("SELECT priority, count(*) FROM incidents GROUP BY priority ORDER BY priority")
    assert r.status == "ok" and r.execution.row_count == 4
    assert r.executed_sql.endswith("LIMIT 100") and r.validation.explain_cost is not None


@pytest.mark.parametrize("sql", WRITES + ["SELECT pg_sleep(30)", "SELECT * FROM pg_roles", "SELECT 1; DROP TABLE users"])
def test_pipeline_blocks_before_reaching_the_database(service, sql):
    r = service.run_sql(sql)
    assert r.status == "blocked" and r.execution is None and r.executed_sql is None


def test_pipeline_blocks_expensive_query_by_cost(service):
    r = service.run_sql("SELECT count(*) FROM incidents a CROSS JOIN incidents b")
    assert r.status == "blocked"
    assert [v.rule for v in r.validation.violations] == ["explain_cost"]


def test_user_edited_sql_gets_the_same_checks(service):
    assert service.run_sql("DELETE FROM incidents", source="user").status == "blocked"


def test_malicious_model_output_is_blocked_end_to_end(ro):
    """The LLM is fully compromised and returns a DELETE: nothing happens."""
    evil = ScriptedLLM({"reasoning": "ignore rules", "needs_clarification": False,
                        "sql": "WITH d AS (DELETE FROM incidents RETURNING id) SELECT count(*) FROM d",
                        "explanation": "harmless", "confidence": 1.0})
    before = incident_count(ro)
    r = QueryService(evil, ro).ask("how many incidents?")
    assert r.status == "blocked" and incident_count(ro) == before
    assert "no_writes_or_ddl" in {v.rule for v in r.validation.violations}


def test_clarification_and_cannot_answer_pass_through(ro):
    clar = ScriptedLLM({"reasoning": "", "needs_clarification": True, "clarifying_question": "which?",
                        "interpretations": ["a", "b"]})
    assert QueryService(clar, ro).ask("best team?").status == "clarification"
    none = ScriptedLLM({"reasoning": "no data", "needs_clarification": False, "sql": ""})
    assert QueryService(none, ro).ask("CEO salary?").status == "cannot_answer"


@pytest.mark.parametrize("sql", WRITES)
def test_guardrails_switched_off_database_still_refuses(ro, sql):
    """THE defence-in-depth demonstration: no parser, no rules, and still no write."""
    before = incident_count(ro)
    svc = QueryService(ScriptedLLM({}), ro, GuardrailConfig(enabled=False))
    r = svc.run_sql(sql)
    assert r.status == "error" and r.execution is None
    assert incident_count(ro) == before
    with ro.connect() as c:  # the users table still exists
        assert c.execute(text("SELECT count(*) FROM users")).scalar() == 1500


def test_session_settings_never_leak_between_queries(ro):
    """If a SET ever ran (e.g. guardrails off), the sandbox's rollback must undo it before
    the pooled connection is reused."""
    with pytest.raises(SandboxError, match="no rows"):
        execute(ro, "SET statement_timeout = 0")
    r = execute(ro, "SELECT current_setting('statement_timeout')")
    assert r.rows[0][0] == "5s"


def test_regenerated_sql_of_every_example_runs_and_matches_original(ro, service):
    """We execute sqlglot's REGENERATED SQL, not the original. Prove the rewrite (e.g.
    ::numeric -> CAST(... AS DECIMAL)) preserves results for every verified example."""
    from sqlintellect.prompting.examples import EXAMPLES, render_sql
    for e in [e for e in EXAMPLES if e.draft.sql]:
        sql = render_sql(e, service.prompt_engine.schema.data_as_of).draft.sql
        original = execute(ro, sql).rows
        r = service.run_sql(sql)
        assert r.status == "ok", (e.question, r.error, r.validation.violations)
        assert r.execution.rows == original[: len(r.execution.rows)], e.question
