from datetime import datetime

import pytest

from sqlintellect.datagen import generate
from sqlintellect.datagen.generator import NOW

SMALL = dict(n_users=200, n_cis=300, n_incidents=2000, n_requests=600, n_changes=200)


@pytest.fixture(scope="module")
def rows():
    return generate(seed=1, **SMALL)


def test_same_seed_is_identical():
    assert generate(seed=7, **SMALL) == generate(seed=7, **SMALL)


def test_different_seed_differs():
    assert generate(seed=7, **SMALL) != generate(seed=8, **SMALL)


def ids(rows, table):
    return {r["id"] for r in rows[table]}


@pytest.mark.parametrize("child,col,parent", [
    ("users", "manager_id", "users"), ("users", "group_id", "assignment_groups"),
    ("incidents", "caller_id", "users"), ("incidents", "assigned_to_id", "users"),
    ("incidents", "group_id", "assignment_groups"), ("incidents", "ci_id", "configuration_items"),
    ("incident_slas", "incident_id", "incidents"), ("incident_slas", "sla_id", "sla_definitions"),
    ("requests", "requested_by_id", "users"), ("request_items", "request_id", "requests"),
    ("request_items", "catalog_item_id", "catalog_items"), ("changes", "ci_id", "configuration_items"),
    ("changes", "requested_by_id", "users"), ("configuration_items", "owner_group_id", "assignment_groups"),
])
def test_foreign_keys_resolve(rows, child, col, parent):
    parent_ids = ids(rows, parent)
    assert all(r[col] in parent_ids for r in rows[child] if r[col] is not None)


def test_unique_columns_are_unique(rows):
    for table, col in [("users", "email"), ("incidents", "number"), ("requests", "number"), ("changes", "number")]:
        values = [r[col] for r in rows[table]]
        assert len(values) == len(set(values)), (table, col)


def test_manager_graph_has_no_cycles(rows):
    # Managers always have a lower id than their reports, so no cycle is possible.
    assert all(u["manager_id"] < u["id"] for u in rows["users"] if u["manager_id"])


def test_messy_data_is_present(rows):
    assert any(i["resolved_at"] is None for i in rows["incidents"])
    assert any(i["ci_id"] is None for i in rows["incidents"])
    assert any(u["location"] is None for u in rows["users"])
    assert any(u["department"].isupper() for u in rows["users"])


def test_resolution_never_before_opening_or_in_future(rows):
    for i in rows["incidents"]:
        assert i["opened_at"] <= NOW
        if i["resolved_at"]:
            assert i["opened_at"] <= i["resolved_at"] <= NOW


def test_open_state_matches_null_resolved_at(rows):
    for i in rows["incidents"]:
        assert (i["resolved_at"] is None) == (i["state"] in ("new", "in_progress", "on_hold"))


def test_breached_flag_is_consistent_with_dates(rows):
    for s in rows["incident_slas"]:
        assert s["breached"] == ((s["completed_at"] or NOW) > s["due_at"])


def test_distribution_is_skewed_not_uniform(rows):
    p3 = sum(i["priority"] == 3 for i in rows["incidents"]) / len(rows["incidents"])
    p1 = sum(i["priority"] == 1 for i in rows["incidents"]) / len(rows["incidents"])
    assert p3 > 0.4 and p1 < 0.08


def test_planned_end_after_start(rows):
    assert all(c["planned_end"] > c["planned_start"] for c in rows["changes"])
    assert isinstance(rows["changes"][0]["planned_start"], datetime)
