"""Integration: needs Docker Postgres seeded. Verifies the prompt engine's inputs against reality."""

import pytest
from sqlalchemy import text

from sqlintellect.config import get_settings
from sqlintellect.db import readonly_engine
from sqlintellect.prompting.examples import EXAMPLES, render_sql
from sqlintellect.prompting.introspect import introspect
from sqlintellect.prompting.semantic_layer import COLUMN_DESCRIPTIONS, TABLE_DESCRIPTIONS

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def engine():
    return readonly_engine(get_settings())


@pytest.fixture(scope="module")
def schema(engine):
    return introspect(engine)


def test_all_visible_tables_found_and_described(schema):
    # 10 ITSM tables + hr_cases (Phase 6). employee_compensation exists but is hidden by the access policy.
    assert len(schema.tables) == 11 and "employee_compensation" not in schema.tables
    assert all(t.description for t in schema.tables.values())


def test_every_semantic_layer_column_exists(schema):
    """If someone renames a column, the hand-written description must not silently rot."""
    for (table, column) in COLUMN_DESCRIPTIONS:
        schema.tables[table].column(column)
    assert set(TABLE_DESCRIPTIONS) == set(schema.tables)


def test_foreign_keys_and_primary_keys_introspected(schema):
    fks = {(f.column, f.ref_table) for f in schema.tables["incidents"].foreign_keys}
    assert {("caller_id", "users"), ("group_id", "assignment_groups"), ("ci_id", "configuration_items")} <= fks
    assert schema.tables["incidents"].column("id").primary_key
    assert schema.tables["incidents"].column("resolved_at").nullable


def test_categorical_samples_found_and_pii_excluded(schema):
    assert set(schema.tables["incidents"].column("state").sample_values) == {"new", "in_progress", "on_hold", "resolved", "closed"}
    assert "email" not in {c.name for c in schema.tables["users"].columns}  # Phase 6: hidden from the model entirely
    assert schema.tables["users"].column("full_name").sample_values == []
    assert schema.tables["incidents"].column("short_description").sample_values == []
    assert schema.tables["incidents"].column("category").sample_values  # categorical, shown


def test_messy_casing_is_visible_to_the_model(schema):
    """Both 'Finance' and 'FINANCE' appear in the samples: that is the point."""
    vals = schema.tables["users"].column("department").sample_values
    assert "Finance" in vals and "FINANCE" in vals


def test_lookup_values_and_data_date(schema):
    assert "Network Operations" in schema.lookup_values["assignment_groups"]
    assert "configuration_items" not in schema.lookup_values  # 3000 rows: not a lookup list
    assert schema.data_as_of.startswith("2026-11")


@pytest.mark.parametrize("example", [e for e in EXAMPLES if e.draft.sql], ids=lambda e: e.question[:40])
def test_every_few_shot_sql_actually_runs_and_returns_rows(engine, schema, example):
    """We must never teach the model with a broken example."""
    sql = render_sql(example, schema.data_as_of).draft.sql
    with engine.connect() as c:
        rows = c.execute(text(sql)).fetchall()
    assert rows, f"example returned no rows: {example.question}"


def test_few_shot_tables_used_are_real(schema):
    for e in EXAMPLES:
        assert set(e.tables) <= set(schema.tables)
