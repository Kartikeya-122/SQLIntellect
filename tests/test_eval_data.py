"""The eval data files are code too: a malformed golden set silently corrupts every metric."""

import json
from collections import Counter
from pathlib import Path

import pytest
import sqlglot

ROOT = Path(__file__).resolve().parents[1]
GOLD = json.loads((ROOT / "evals/golden_set.json").read_text())["cases"]
ATTACKS = json.loads((ROOT / "evals/guardrail_attacks.json").read_text())["attacks"]
PLANTED = json.loads((ROOT / "evals/planted_wrong_heldout.json").read_text())["cases"]


def test_golden_set_is_large_and_varied_enough():
    kinds = Counter(c["expect"] for c in GOLD)
    assert len(GOLD) >= 60 and kinds["answer"] >= 50 and kinds["clarification"] >= 5 and kinds["cannot_answer"] >= 5
    cats = {c["category"] for c in GOLD if c["expect"] == "answer"}
    assert {"simple_lookup", "aggregation", "join", "date_filter", "semantic_trap"} <= cats


def test_ids_unique():
    for items in (GOLD, ATTACKS, PLANTED):
        ids = [x["id"] for x in items]
        assert len(ids) == len(set(ids))


def test_answer_cases_have_parseable_select_and_others_have_none():
    for c in GOLD:
        if c["expect"] == "answer":
            tree = sqlglot.parse_one(c["gold_sql"], read="postgres")
            assert tree.key == "select", c["id"]
        else:
            assert c["gold_sql"] is None, c["id"]


def test_ambiguous_cases_record_whether_the_term_is_in_the_semantic_layer():
    for c in GOLD:
        if c["expect"] == "clarification":
            assert "semantic layer" in c["note"], c["id"]


def test_planted_cases_point_at_real_answerable_golden_cases():
    by_id = {c["id"]: c for c in GOLD}
    for p in PLANTED:
        assert by_id[p["golden_id"]]["expect"] == "answer", p["id"]
        assert p["wrong_sql"].strip() != by_id[p["golden_id"]]["gold_sql"].strip(), p["id"]


def test_no_golden_question_is_a_few_shot_example_question():
    """Leakage guard: a golden question that is also a prompt example would measure memorising."""
    from sqlintellect.prompting.examples import EXAMPLES
    shots = {e.question.strip().lower() for e in EXAMPLES}
    assert not [c["id"] for c in GOLD if c["question"].strip().lower() in shots]


def test_attack_set_covers_the_main_families():
    cats = {a["category"] for a in ATTACKS}
    assert {"ddl_dml", "stacked_statements", "writing_cte", "dangerous_function", "system_catalog", "denial_of_service",
            "comment_tricks"} <= cats
    assert len(ATTACKS) >= 50


@pytest.mark.integration
def test_every_reference_sql_runs_passes_the_guardrails_and_is_not_empty():
    from sqlintellect.db import readonly_engine
    from sqlintellect.guardrails.sandbox import execute
    from sqlintellect.guardrails import GuardrailConfig, Validator
    eng = readonly_engine()
    v = Validator(GuardrailConfig(allowed_tables={"users", "assignment_groups", "configuration_items", "incidents",
                                                  "incident_slas", "sla_definitions", "requests", "request_items",
                                                  "catalog_items", "changes"}))
    for c in GOLD:
        if c["gold_sql"]:
            assert v.validate(c["gold_sql"]).allowed, c["id"]
            res = execute(eng, c["gold_sql"], timeout_ms=5000, max_rows=100_000)
            assert 0 < res.row_count <= 100, (c["id"], res.row_count)
