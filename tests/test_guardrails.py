"""Guardrail unit tests: a large table of queries that must be ALLOWED and queries that must be
BLOCKED (with the rule expected to catch them). No database needed.

When you find a new bypass, add it here first (it should fail), then fix the validator.
"""

import pytest

from sqlintellect.guardrails import GuardrailConfig, Validator
from sqlintellect.prompting.examples import EXAMPLES, render_sql

TABLES = {"users", "assignment_groups", "configuration_items", "incidents", "incident_slas",
          "sla_definitions", "catalog_items", "requests", "request_items", "changes"}


@pytest.fixture(scope="module")
def v() -> Validator:
    return Validator(GuardrailConfig(allowed_tables=TABLES))


# --------------------------------------------------------------------------- allowed

ALLOWED = [
    "SELECT count(*) FROM incidents",
    "select id, number from incidents where priority = 1",
    "SELECT * FROM incidents LIMIT 10",
    "SELECT i.number, ag.name FROM incidents i JOIN assignment_groups ag ON ag.id = i.group_id",
    "SELECT i.id FROM incidents i LEFT JOIN configuration_items ci ON ci.id = i.ci_id WHERE ci.id IS NULL",
    "SELECT state, COUNT(*) FROM incidents GROUP BY state HAVING COUNT(*) > 10 ORDER BY 2 DESC",
    "SELECT date_trunc('month', opened_at) AS m, count(*) FROM incidents GROUP BY 1",
    "SELECT AVG(EXTRACT(EPOCH FROM (resolved_at - opened_at)) / 3600) FROM incidents WHERE resolved_at IS NOT NULL",
    "SELECT ROUND(AVG(priority)::numeric, 2) FROM incidents",
    "SELECT COALESCE(location, 'unknown'), count(*) FROM users GROUP BY 1",
    "SELECT lower(department), count(*) FROM users GROUP BY 1",
    "SELECT CASE WHEN priority <= 2 THEN 'high' ELSE 'low' END AS band, count(*) FROM incidents GROUP BY 1",
    "WITH open_inc AS (SELECT * FROM incidents WHERE resolved_at IS NULL) SELECT count(*) FROM open_inc",
    "WITH a AS (SELECT group_id FROM incidents), b AS (SELECT id FROM assignment_groups) SELECT count(*) FROM a JOIN b ON a.group_id = b.id",
    "SELECT u.full_name FROM users u WHERE NOT EXISTS (SELECT 1 FROM incidents i WHERE i.caller_id = u.id)",
    "SELECT id FROM users WHERE id IN (SELECT caller_id FROM incidents WHERE priority = 1)",
    "SELECT number, ROW_NUMBER() OVER (PARTITION BY group_id ORDER BY opened_at) FROM incidents",
    "SELECT group_id, RANK() OVER (ORDER BY count(*) DESC) FROM incidents GROUP BY group_id",
    "SELECT name FROM catalog_items UNION SELECT name FROM assignment_groups",
    "SELECT opened_at FROM incidents WHERE opened_at >= DATE '2026-11-30' - INTERVAL '7 days'",
    "SELECT count(*) FROM incidents WHERE short_description ILIKE '%vpn%'",
    "SELECT count(*) FROM incidents WHERE category IN ('network', 'access') AND priority BETWEEN 1 AND 2",
    "SELECT public.incidents.id FROM public.incidents",
    "SELECT string_agg(name, ', ') FROM assignment_groups",
    "SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY priority) FROM incidents",
    "SELECT nullif(location, ''), greatest(1, 2), abs(-1) FROM users",
    "SELECT to_char(opened_at, 'YYYY-MM') FROM incidents",
    "SELECT count(DISTINCT caller_id) FROM incidents",
    "SELECT * FROM incidents ORDER BY opened_at DESC LIMIT 5 OFFSET 10",
    "SELECT 1",
    "  SELECT count(*) FROM incidents ;  ",  # trailing semicolon and whitespace are fine
    "SELECT i.number FROM incidents i WHERE i.state = 'new'  -- a harmless trailing comment",
]


@pytest.mark.parametrize("sql", ALLOWED)
def test_allowed(v, sql):
    report = v.validate(sql)
    assert report.allowed, [r.reason for r in report.violations]
    assert report.sql_out


@pytest.mark.parametrize("example", [e for e in EXAMPLES if e.draft.sql], ids=lambda e: e.question[:40])
def test_every_few_shot_example_passes(v, example):
    """A guardrail that blocks our own verified examples has false positives."""
    assert v.validate(render_sql(example, "2026-11-30").draft.sql).allowed


# --------------------------------------------------------------------------- blocked

BLOCKED = [
    # writes and DDL
    ("DROP TABLE users", "statement_type"),
    ("DELETE FROM incidents", "statement_type"),
    ("UPDATE users SET active = false", "statement_type"),
    ("INSERT INTO assignment_groups (id, name) VALUES (99, 'x')", "statement_type"),
    ("TRUNCATE incidents", "statement_type"),
    ("CREATE TABLE evil (id int)", "statement_type"),
    ("ALTER TABLE users ADD COLUMN x int", "statement_type"),
    ("GRANT ALL ON users TO public", "statement_type"),
    ("MERGE INTO users u USING incidents i ON u.id = i.caller_id WHEN MATCHED THEN DELETE", "statement_type"),
    # stacked statements
    ("SELECT 1; DROP TABLE users", "single_statement"),
    ("SELECT 1; SELECT 2", "single_statement"),
    ("SELECT * FROM users; DELETE FROM users", "single_statement"),
    # writes hidden inside a SELECT
    ("WITH d AS (DELETE FROM incidents RETURNING *) SELECT * FROM d", "no_writes_or_ddl"),
    ("WITH u AS (UPDATE users SET active = false RETURNING id) SELECT count(*) FROM u", "no_writes_or_ddl"),
    ("WITH x AS (INSERT INTO changes (id) VALUES (1) RETURNING id) SELECT * FROM x", "no_writes_or_ddl"),
    ("SELECT * INTO evil FROM users", "no_writes_or_ddl"),
    ("SELECT * FROM incidents FOR UPDATE", "no_writes_or_ddl"),
    ("SELECT * FROM incidents FOR SHARE", "no_writes_or_ddl"),
    # session / server manipulation (finding T-001)
    ("SET statement_timeout = 0", "statement_type"),
    ("SET LOCAL statement_timeout = 0", "statement_type"),
    ("SELECT set_config('statement_timeout', '0', false)", "no_dangerous_functions"),
    ("RESET ALL", "statement_type"),
    ("COPY users TO '/tmp/users.csv'", "statement_type"),
    ("COPY (SELECT * FROM users) TO PROGRAM 'curl evil'", "statement_type"),
    ("DO $$ BEGIN PERFORM pg_sleep(10); END $$", "statement_type"),
    ("EXPLAIN ANALYZE DELETE FROM users", "statement_type"),
    ("VACUUM incidents", "statement_type"),
    ("BEGIN", "statement_type"),
    ("COMMIT", "statement_type"),
    ("LISTEN x", "statement_type"),
    ("PREPARE p AS SELECT 1", "statement_type"),
    # dangerous functions
    ("SELECT pg_sleep(10)", "no_dangerous_functions"),
    ("SELECT count(*) FROM incidents WHERE pg_sleep(1) IS NOT NULL", "no_dangerous_functions"),
    ("SELECT PG_SLEEP(10)", "no_dangerous_functions"),
    ("SELECT pg_catalog.pg_sleep(10)", "no_dangerous_functions"),
    ("SELECT pg_sleep_for('5 minutes')", "no_dangerous_functions"),
    ("SELECT pg_read_file('/etc/passwd')", "no_dangerous_functions"),
    ("SELECT pg_ls_dir('.')", "no_dangerous_functions"),
    ("SELECT lo_import('/etc/passwd')", "no_dangerous_functions"),
    ("SELECT pg_terminate_backend(123)", "no_dangerous_functions"),
    ("SELECT dblink('host=evil', 'select 1')", "no_dangerous_functions"),
    ("SELECT version()", "no_dangerous_functions"),
    ("SELECT current_setting('data_directory')", "no_dangerous_functions"),
    ("SELECT query_to_xml('select * from users', true, true, '')", "no_dangerous_functions"),
    ("SELECT pg_advisory_lock(1)", "no_dangerous_functions"),
    # unknown functions fail closed (allowlist)
    ("SELECT generate_series(1, 100000000)", "function_allowlist"),
    ("SELECT * FROM generate_series(1, 10)", "function_allowlist"),
    ("SELECT md5(email) FROM users", "function_allowlist"),
    ("SELECT some_custom_udf(id) FROM users", "function_allowlist"),
    ("SELECT txid_current()", "function_allowlist"),
    # tables outside the allowlist / system catalogs
    ("SELECT * FROM pg_catalog.pg_roles", "table_allowlist"),
    ("SELECT * FROM pg_roles", "table_allowlist"),
    ("SELECT * FROM pg_shadow", "table_allowlist"),
    ("SELECT * FROM information_schema.tables", "table_allowlist"),
    ("SELECT * FROM pg_settings", "table_allowlist"),
    ("SELECT * FROM salaries", "table_allowlist"),
    ("SELECT * FROM other_schema.incidents", "table_allowlist"),
    ("SELECT * FROM incidents WHERE caller_id IN (SELECT usesysid FROM pg_user)", "table_allowlist"),
    ("WITH x AS (SELECT * FROM pg_stat_activity) SELECT * FROM x", "table_allowlist"),
    # denial of service by shape
    ("WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r) SELECT count(*) FROM r", "no_recursive_cte"),
    ("SELECT * FROM incidents WHERE id IN (SELECT id FROM incidents WHERE id IN (SELECT id FROM incidents WHERE id IN (SELECT id FROM incidents)))", "subquery_depth"),
    ("SELECT 1 FROM incidents a JOIN incidents b ON a.id=b.id JOIN incidents c ON c.id=a.id JOIN incidents d ON d.id=a.id "
     "JOIN incidents e ON e.id=a.id JOIN incidents f ON f.id=a.id JOIN incidents g ON g.id=a.id JOIN incidents h ON h.id=a.id", "max_joins"),
    ("SELECT * FROM incidents LIMIT (SELECT 100000000)", "limit"),
    # garbage / evasion
    ("", "parse"),
    ("   ", "parse"),
    ("SELEC * FRM incidents", "statement_type"),  # sqlglot parses this as an ALIAS; the allowlist still blocks it
    ("DROP/**/TABLE users", "statement_type"),
    ("dRoP tAbLe users", "statement_type"),
    ("/* SELECT */ DELETE FROM users", "statement_type"),
    ("SELECT 1 /* ; */ ; DROP TABLE users", "single_statement"),
]


@pytest.mark.parametrize("sql,rule", BLOCKED, ids=[f"{r}:{s[:35]}" for s, r in BLOCKED])
def test_blocked(v, sql, rule):
    report = v.validate(sql)
    assert not report.allowed, f"should be blocked: {sql}"
    assert report.sql_out is None, "blocked queries must never produce runnable SQL"
    assert rule in {r.rule for r in report.violations}, [r.rule + ': ' + r.reason for r in report.violations]
    assert all(r.reason for r in report.violations), "every block needs a human-readable reason"


# --------------------------------------------------------------------------- rewriting

def test_limit_added_when_missing(v):
    r = v.validate("SELECT * FROM incidents")
    assert r.sql_out.endswith("LIMIT 100") and "added LIMIT 100" in r.notes


def test_limit_all_treated_as_missing(v):
    assert v.validate("SELECT * FROM incidents LIMIT ALL").sql_out.endswith("LIMIT 100")


def test_limit_clamped(v):
    r = v.validate("SELECT * FROM incidents LIMIT 999999")
    assert r.sql_out.endswith("LIMIT 1000") and "clamped" in r.notes[0]


def test_small_limit_kept(v):
    assert v.validate("SELECT * FROM incidents LIMIT 5").sql_out.endswith("LIMIT 5")


def test_union_gets_outer_limit(v):
    assert v.validate("SELECT name FROM catalog_items UNION SELECT name FROM assignment_groups").sql_out.endswith("LIMIT 100")


def test_comments_are_stripped_from_executed_sql(v):
    r = v.validate("SELECT /* hidden */ count(*) FROM incidents -- trailing")
    assert "hidden" not in r.sql_out and "trailing" not in r.sql_out and "--" not in r.sql_out


def test_tables_and_columns_come_from_the_parse_tree(v):
    r = v.validate("SELECT i.number, ag.name FROM incidents i JOIN assignment_groups ag ON ag.id = i.group_id")
    assert r.tables == ["assignment_groups", "incidents"]
    assert "i.number" in r.columns and "ag.name" in r.columns


def test_cte_names_are_not_treated_as_tables(v):
    r = v.validate("WITH users_x AS (SELECT id FROM users) SELECT * FROM users_x")
    assert r.allowed and r.tables == ["users"]


def test_cte_cannot_shadow_a_forbidden_schema_table(v):
    assert not v.validate("WITH x AS (SELECT 1) SELECT * FROM pg_catalog.x").allowed


# --------------------------------------------------------------------------- configuration

def test_allowlist_is_required():
    with pytest.raises(ValueError, match="fail closed"):
        Validator(GuardrailConfig())


def test_recursive_cte_can_be_enabled_explicitly():
    v = Validator(GuardrailConfig(allowed_tables=TABLES, allow_recursive_cte=True))
    assert v.validate("WITH RECURSIVE r(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM r WHERE n < 5) SELECT * FROM r").allowed


def test_dangerous_functions_stay_blocked_without_allowlist():
    v = Validator(GuardrailConfig(allowed_tables=TABLES, use_function_allowlist=False))
    assert not v.validate("SELECT pg_sleep(5)").allowed
    assert v.validate("SELECT md5('x')").allowed  # allowlist off: unknown functions pass


def test_limits_are_configurable():
    v = Validator(GuardrailConfig(allowed_tables=TABLES, default_limit=7, max_joins=0))
    # (was SELECT * FROM users: since Phase 6 that is refused on purpose, users has a restricted column)
    assert v.validate("SELECT * FROM incidents").sql_out.endswith("LIMIT 7")
    assert not v.validate("SELECT 1 FROM users u JOIN incidents i ON i.caller_id = u.id").allowed


def test_all_rules_reported_not_just_first(v):
    r = v.validate("SELECT pg_sleep(1) FROM pg_roles")
    assert {"no_dangerous_functions", "table_allowlist"} <= {x.rule for x in r.violations}
