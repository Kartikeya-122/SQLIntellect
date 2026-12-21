"""Guardrail configuration. Every rule can be tuned or switched off, and every decision is logged.

Defaults are deliberately strict. Loosening a rule should be a visible, reviewed change.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from sqlintellect.guardrails.policy import AccessPolicy

# Functions we explicitly name as dangerous. The allowlist below already blocks them
# (they are not on it); this list exists so the log says WHY in plain words, and so
# they stay blocked even if someone switches the allowlist off.
DANGEROUS_FUNCTIONS = {
    # time / denial of service
    "pg_sleep", "pg_sleep_for", "pg_sleep_until",
    # server file system and large objects
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file", "pg_ls_logdir", "pg_ls_waldir",
    "lo_import", "lo_export", "lo_get", "lo_put", "lo_from_bytea", "lo_unlink",
    # changing settings or other sessions
    "set_config", "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf", "pg_rotate_logfile",
    "pg_advisory_lock", "pg_advisory_xact_lock", "pg_try_advisory_lock",
    # remote connections and code execution
    "dblink", "dblink_exec", "dblink_connect",
    # reconnaissance / information disclosure
    "current_setting", "version", "current_version",  # sqlglot renames version() to current_version "inet_server_addr", "inet_server_port", "pg_backend_pid",
    "current_user", "session_user", "user", "current_database", "current_schema", "current_query",
    # can run arbitrary SQL text
    "query_to_xml", "query_to_json", "cursor_to_xml", "table_to_xml",
}

# Canonical names as sqlglot reports them (upper case). sqlglot normalises some names,
# e.g. date_trunc -> TIMESTAMP_TRUNC, so this list is in sqlglot's vocabulary.
ALLOWED_FUNCTIONS = {
    # aggregates
    "COUNT", "SUM", "AVG", "MIN", "MAX", "STRING_AGG", "ARRAY_AGG", "GROUP_CONCAT", "BOOL_AND", "BOOL_OR",
    "STDDEV", "STDDEV_POP", "STDDEV_SAMP", "VARIANCE", "VARIANCE_POP", "PERCENTILE_CONT", "PERCENTILE_DISC",
    "MODE", "APPROX_DISTINCT",
    # window functions
    "ROW_NUMBER", "RANK", "DENSE_RANK", "NTILE", "LAG", "LEAD", "FIRST_VALUE", "LAST_VALUE", "PERCENT_RANK", "CUME_DIST",
    # conditionals and casts
    "COALESCE", "NULLIF", "GREATEST", "LEAST", "CAST", "TRY_CAST", "IF", "CASE", "EXISTS",
    # maths
    "ROUND", "ABS", "CEIL", "FLOOR", "SQRT", "POWER", "POW", "MOD", "LN", "LOG", "EXP", "SIGN", "TRUNC",
    # text
    "LOWER", "UPPER", "LENGTH", "TRIM", "LTRIM", "RTRIM", "CONCAT", "CONCAT_WS", "SUBSTRING", "REPLACE",
    "SPLIT_PART", "LEFT", "RIGHT", "INITCAP", "STRPOS", "POSITION", "LPAD", "RPAD", "REVERSE", "STR_POSITION",
    # dates
    "TIMESTAMP_TRUNC", "DATE_TRUNC", "EXTRACT", "DATE_PART", "AGE", "TO_CHAR", "TO_DATE", "TO_TIMESTAMP",
    "CURRENT_DATE", "CURRENT_TIMESTAMP", "NOW", "DATE", "MAKE_DATE", "MAKE_INTERVAL", "TIME_TO_STR", "STR_TO_TIME",
    "DATE_ADD", "DATE_SUB", "TS_OR_DS_TO_DATE", "TIMESTAMP_DIFF", "DATEDIFF",
}


class GuardrailConfig(BaseModel):
    enabled: bool = True  # master switch: ONLY for demonstrating that the database is the last line
    default_limit: int = 100      # added when a row-returning query has no LIMIT
    max_limit: int = 1000         # larger LIMITs are clamped to this
    max_subquery_depth: int = 3   # nested SELECT levels, the outer query counts as 1
    max_joins: int = 6
    allow_recursive_cte: bool = False  # WITH RECURSIVE can loop until the timeout
    allowed_schemas: set[str] = Field(default_factory=lambda: {"public"})
    allowed_tables: set[str] | None = None  # None = must be supplied from introspection
    use_function_allowlist: bool = True
    allowed_functions: set[str] = Field(default_factory=lambda: set(ALLOWED_FUNCTIONS))
    blocked_functions: set[str] = Field(default_factory=lambda: set(DANGEROUS_FUNCTIONS))
    max_explain_cost: float = 50_000.0  # planner cost units; calibrated in docs/learning/phase-02
    statement_timeout_ms: int = 5_000
    access_policy: AccessPolicy = Field(default_factory=AccessPolicy)  # Phase 6: column/table/row rules
