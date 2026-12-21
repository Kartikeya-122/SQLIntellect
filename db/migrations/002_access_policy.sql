-- Phase 6 hardening: the database enforces the access policy itself
-- (mirrors src/sqlintellect/guardrails/policy.py). Idempotent.

-- 1. TABLE level: the app role cannot read compensation at all.
REVOKE ALL ON employee_compensation FROM {ro};

-- 2. COLUMN level: every users column except email.
--    Postgres checks column privileges for every column a query mentions anywhere (SELECT list,
--    WHERE, JOIN, ORDER BY), and a whole-row reference (SELECT u FROM users u) needs them all.
REVOKE SELECT ON users FROM {ro};
GRANT SELECT (id, full_name, department, location, manager_id, group_id, active) ON users TO {ro};

-- 3. ROW level: the app role sees only non-confidential HR cases. Even count(*) cannot see the rest.
ALTER TABLE hr_cases ENABLE ROW LEVEL SECURITY;
DROP POLICY IF EXISTS hr_cases_app_non_confidential ON hr_cases;
CREATE POLICY hr_cases_app_non_confidential ON hr_cases FOR SELECT TO {ro} USING (NOT confidential);

-- 4. Root cause: tables created from now on are NOT readable by the app role until granted.
--    (001 showed the trap: two sensitive tables became readable the moment they were created.)
ALTER DEFAULT PRIVILEGES FOR ROLE {admin} IN SCHEMA public REVOKE SELECT ON TABLES FROM {ro};
