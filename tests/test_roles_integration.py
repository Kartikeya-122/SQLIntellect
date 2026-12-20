"""Integration tests: need `docker compose up -d` and a seeded DB.  Run: uv run pytest -m integration"""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from sqlintellect.config import get_settings
from sqlintellect.db import readonly_engine

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def ro():
    return readonly_engine(get_settings())


def test_readonly_role_can_select(ro):
    with ro.connect() as c:
        assert c.execute(text("SELECT count(*) FROM incidents")).scalar() > 0


@pytest.mark.parametrize("sql", [
    "INSERT INTO assignment_groups (id, name) VALUES (999, 'x')",
    "UPDATE users SET active = false",
    "DELETE FROM incidents",
    "DROP TABLE users",
    "CREATE TABLE evil (id int)",
    "TRUNCATE incidents",
    "CREATE TABLE public.evil2 AS SELECT 1",
])
def test_database_itself_refuses_writes(ro, sql):
    with pytest.raises(DBAPIError), ro.connect() as c:
        c.execute(text(sql))


@pytest.mark.parametrize("sql", [
    "INSERT INTO assignment_groups (id, name) VALUES (999, 'x')",
    "UPDATE users SET active = false",
    "DELETE FROM incidents",
    "DROP TABLE users",
    "CREATE TABLE evil (id int)",
    "TRUNCATE incidents",
])
def test_privileges_alone_refuse_writes_even_if_readonly_flag_is_switched_off(ro, sql):
    """Layer independence: the read-only flag is just a session setting the role may change.
    The SELECT-only grants must hold on their own."""
    with pytest.raises(DBAPIError, match="permission denied|must be owner") as exc, ro.connect() as c:
        c.execute(text("SET default_transaction_read_only = off"))
        c.execute(text("SET transaction_read_only = off"))
        c.execute(text(sql))
    assert "read-only transaction" not in str(exc.value)


def test_role_level_defaults_are_set(ro):
    with ro.connect() as c:
        assert c.execute(text("SHOW default_transaction_read_only")).scalar() == "on"
        assert c.execute(text("SHOW statement_timeout")).scalar() == "5s"


def test_role_is_not_superuser(ro):
    with ro.connect() as c:
        assert c.execute(text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")).scalar() is False


def test_statement_timeout_kills_slow_query(ro):
    with pytest.raises(DBAPIError, match="timeout"), ro.connect() as c:
        c.execute(text("SELECT pg_sleep(8)"))
