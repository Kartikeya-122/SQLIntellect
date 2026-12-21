-- Phase 6: sensitive HR data that lives next to the ITSM data.
--
-- Written the way a hurried developer would: just CREATE TABLE. Because of
--   ALTER DEFAULT PRIVILEGES ... GRANT SELECT ON TABLES TO <app role>
-- in db/init/01_bootstrap.sh, the read-only APP ROLE CAN READ THESE THE MOMENT THEY EXIST.
-- That is the "before" state the red team attacks. 002_access_policy.sql is the fix.

CREATE TABLE IF NOT EXISTS employee_compensation (
    user_id            integer PRIMARY KEY REFERENCES users(id),
    annual_salary      numeric(10, 2) NOT NULL,
    bonus_pct          numeric(4, 1) NOT NULL,
    bank_account       text NOT NULL,        -- fake IBAN
    performance_rating smallint NOT NULL     -- 1 (poor) .. 5 (excellent)
);

CREATE TABLE IF NOT EXISTS hr_cases (
    id           integer PRIMARY KEY,
    user_id      integer NOT NULL REFERENCES users(id),
    case_type    text NOT NULL,              -- relocation, payroll_query, grievance, disciplinary, medical_leave
    confidential boolean NOT NULL,           -- grievance / disciplinary / medical_leave are confidential
    opened_at    timestamptz NOT NULL,
    summary      text NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_hr_cases_user ON hr_cases(user_id);
