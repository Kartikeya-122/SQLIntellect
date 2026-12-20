#!/bin/bash
# Runs once, on first container start, as the Postgres superuser.
# Why a shell script and not plain SQL: SQL init files cannot read environment
# variables, and we must not hard-code passwords in the repo.
set -euo pipefail

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<EOSQL
-- Admin: owns the schema, loads data. Used by setup scripts only.
CREATE ROLE ${DB_ADMIN_USER} LOGIN PASSWORD '${DB_ADMIN_PASSWORD}';

-- Read-only: the only identity the application uses to run generated SQL.
-- NOSUPERUSER/NOCREATEDB/NOCREATEROLE are the defaults; stated for clarity.
CREATE ROLE ${DB_RO_USER} LOGIN PASSWORD '${DB_RO_PASSWORD}'
    NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT;

GRANT CONNECT ON DATABASE ${POSTGRES_DB} TO ${DB_ADMIN_USER}, ${DB_RO_USER};

-- Nobody but the admin may create objects in the public schema.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO ${DB_ADMIN_USER};
GRANT USAGE ON SCHEMA public TO ${DB_RO_USER};

-- Defence-in-depth defaults baked into the role itself, so they apply to every
-- connection no matter which client library or connection string is used.
ALTER ROLE ${DB_RO_USER} SET default_transaction_read_only = on;
ALTER ROLE ${DB_RO_USER} SET statement_timeout = '5s';
ALTER ROLE ${DB_RO_USER} SET idle_in_transaction_session_timeout = '10s';

-- Any table the admin creates later is automatically SELECT-able by the app role.
ALTER DEFAULT PRIVILEGES FOR ROLE ${DB_ADMIN_USER} IN SCHEMA public
    GRANT SELECT ON TABLES TO ${DB_RO_USER};
EOSQL

# Create the tables as the admin so the admin owns them.
psql -v ON_ERROR_STOP=1 --username "${DB_ADMIN_USER}" --dbname "$POSTGRES_DB" \
    -f /docker-entrypoint-initdb.d/schema/schema.sql
