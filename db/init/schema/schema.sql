-- Synthetic IT service management (ITSM) schema.
-- Loosely modelled on ITSM concepts; table and column names are our own.
-- Run by 01_bootstrap.sh as the admin role, so the admin owns every table.

CREATE TABLE assignment_groups (
    id          integer PRIMARY KEY,
    name        text NOT NULL UNIQUE,
    description text
);

CREATE TABLE users (
    id          integer PRIMARY KEY,
    full_name   text NOT NULL,
    email       text NOT NULL UNIQUE,
    department  text,
    location    text,
    manager_id  integer REFERENCES users(id),
    group_id    integer REFERENCES assignment_groups(id),  -- NULL for ordinary employees
    active      boolean NOT NULL DEFAULT true
);

CREATE TABLE configuration_items (
    id             integer PRIMARY KEY,
    name           text NOT NULL,
    ci_type        text NOT NULL,       -- server, laptop, application, network_device, database
    environment    text,                -- production, staging, development
    status         text NOT NULL,       -- in_use, retired, in_maintenance
    owner_group_id integer REFERENCES assignment_groups(id)
);

CREATE TABLE sla_definitions (
    id             integer PRIMARY KEY,
    name           text NOT NULL,
    priority       smallint NOT NULL UNIQUE,   -- 1 = critical ... 4 = low
    target_minutes integer NOT NULL            -- time allowed to resolve
);

CREATE TABLE incidents (
    id                integer PRIMARY KEY,
    number            text NOT NULL UNIQUE,    -- e.g. INC0001234
    caller_id         integer NOT NULL REFERENCES users(id),
    assigned_to_id    integer REFERENCES users(id),            -- NULL while unassigned
    group_id          integer REFERENCES assignment_groups(id),
    ci_id             integer REFERENCES configuration_items(id), -- often NULL
    priority          smallint NOT NULL,      -- 1 critical .. 4 low
    category          text NOT NULL,
    state             text NOT NULL,          -- new, in_progress, on_hold, resolved, closed
    short_description text NOT NULL,
    opened_at         timestamptz NOT NULL,
    resolved_at       timestamptz             -- NULL while still open
);

CREATE TABLE incident_slas (
    id           integer PRIMARY KEY,
    incident_id  integer NOT NULL REFERENCES incidents(id),
    sla_id       integer NOT NULL REFERENCES sla_definitions(id),
    due_at       timestamptz NOT NULL,
    completed_at timestamptz,
    breached     boolean NOT NULL
);

CREATE TABLE catalog_items (
    id               integer PRIMARY KEY,
    name             text NOT NULL UNIQUE,
    category         text NOT NULL,
    fulfilment_hours integer NOT NULL
);

CREATE TABLE requests (
    id              integer PRIMARY KEY,
    number          text NOT NULL UNIQUE,     -- e.g. REQ0001234
    requested_by_id integer NOT NULL REFERENCES users(id),
    group_id        integer REFERENCES assignment_groups(id),
    state           text NOT NULL,            -- submitted, approved, in_fulfilment, delivered, cancelled
    opened_at       timestamptz NOT NULL,
    closed_at       timestamptz
);

CREATE TABLE request_items (
    id              integer PRIMARY KEY,
    request_id      integer NOT NULL REFERENCES requests(id),
    catalog_item_id integer NOT NULL REFERENCES catalog_items(id),
    quantity        integer NOT NULL DEFAULT 1,
    state           text NOT NULL
);

CREATE TABLE changes (
    id              integer PRIMARY KEY,
    number          text NOT NULL UNIQUE,     -- e.g. CHG0001234
    ci_id           integer REFERENCES configuration_items(id),
    requested_by_id integer NOT NULL REFERENCES users(id),
    change_type     text NOT NULL,            -- standard, normal, emergency
    risk            text NOT NULL,            -- low, medium, high
    state           text NOT NULL,            -- draft, approved, implemented, failed, cancelled
    planned_start   timestamptz NOT NULL,
    planned_end     timestamptz NOT NULL
);

-- Foreign keys are not indexed automatically in Postgres; index the hot ones.
CREATE INDEX ix_incidents_opened_at   ON incidents(opened_at);
CREATE INDEX ix_incidents_group_id    ON incidents(group_id);
CREATE INDEX ix_incidents_caller_id   ON incidents(caller_id);
CREATE INDEX ix_incident_slas_inc     ON incident_slas(incident_id);
CREATE INDEX ix_request_items_req     ON request_items(request_id);
CREATE INDEX ix_requests_requested_by ON requests(requested_by_id);
CREATE INDEX ix_changes_ci            ON changes(ci_id);
