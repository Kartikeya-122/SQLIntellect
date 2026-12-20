"""Unit tests for Phase 3 verification. No database, no real LLM.

Each hallucination type gets a test that it IS caught and, just as important, a test that
the correct version is NOT flagged: a detector that cries wolf gets switched off.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest

from sqlintellect.guardrails.models import ExecutionResult
from sqlintellect.llm import LLMClient, LLMError
from sqlintellect.prompting.models import ColumnInfo, ForeignKey, SchemaInfo, TableInfo
from sqlintellect.prompting.retrieval import Linked
from sqlintellect.prompting.semantic_layer import GLOSSARY
from sqlintellect.verification.agreement import compare_results
from sqlintellect.verification.backtranslate import check_back_translation
from sqlintellect.verification.calibration import brier_score, expected_calibration_error, reliability_bins
from sqlintellect.verification.confidence import DEFAULT_WEIGHTS, band_for, combine
from sqlintellect.verification.coverage import check_coverage
from sqlintellect.verification.grounding import check_grounding
from sqlintellect.verification.models import Finding, Signal
from sqlintellect.verification.sanity import check_results
from sqlintellect.verification.sqlfacts import extract


def col(name, type_="INTEGER", samples=None, nullable=True):
    return ColumnInfo(name=name, type=type_, nullable=nullable, sample_values=samples or [])


@pytest.fixture(scope="module")
def schema() -> SchemaInfo:
    ts = "TIMESTAMP WITH TIME ZONE"
    return SchemaInfo(
        data_as_of="2026-11-30", data_start="2024-12-01",
        lookup_values={"assignment_groups": ["Network Operations", "Service Desk"]},
        tables={
            "assignment_groups": TableInfo(name="assignment_groups", columns=[col("id"), col("name", "TEXT")]),
            "users": TableInfo(name="users", columns=[
                col("id"), col("department", "TEXT", ["FINANCE", "Finance", "HR"]), col("group_id"), col("active", "BOOLEAN")],
                foreign_keys=[ForeignKey(column="group_id", ref_table="assignment_groups", ref_column="id")]),
            "incidents": TableInfo(name="incidents", columns=[
                col("id"), col("priority", "SMALLINT"), col("group_id"), col("assigned_to_id"), col("caller_id"),
                col("state", "TEXT", ["closed", "in_progress", "new", "on_hold", "resolved"]),
                col("category", "TEXT", ["hardware", "network", "software"]),
                col("opened_at", ts), col("resolved_at", ts)],
                foreign_keys=[ForeignKey(column="group_id", ref_table="assignment_groups", ref_column="id")]),
            "incident_slas": TableInfo(name="incident_slas", columns=[
                col("id"), col("incident_id"), col("due_at", ts), col("completed_at", ts), col("breached", "BOOLEAN")]),
        })


def g(term):
    return next(x for x in GLOSSARY if x.term == term)


def result(columns, rows, truncated=False):
    return ExecutionResult(columns=columns, rows=rows, row_count=len(rows), truncated=truncated, elapsed_ms=1.0)


# ================================================================== sqlfacts

def test_facts_resolve_aliases_and_unqualified_columns(schema):
    f = extract("SELECT g.name, count(*) FROM incidents i JOIN assignment_groups g ON g.id = i.group_id "
                "WHERE state = 'new' GROUP BY g.name", schema)
    assert f.tables == {"incidents", "assignment_groups"}
    assert {"assignment_groups.name", "incidents.state", "incidents.group_id"} <= f.columns
    assert f.aggregates == ["count"] and f.group_by == ["g.name"] and f.n_joins == 1


def test_facts_comparisons_include_in_lists_and_lower(schema):
    f = extract("SELECT 1 FROM incidents WHERE state IN ('new','on_hold') AND lower(category) = 'network'", schema)
    by_col = {c.column_name: c for c in f.comparisons}
    assert by_col["state"].values == ["new", "on_hold"] and not by_col["state"].case_insensitive
    assert by_col["category"].case_insensitive


@pytest.mark.parametrize("where", [
    "opened_at >= DATE '2026-11-30' - INTERVAL '1 month'",
    "opened_at >= '2026-01-01'",
    "EXTRACT(YEAR FROM opened_at) = 2026",
    "opened_at BETWEEN '2026-01-01' AND '2026-02-01'",
    "opened_at > now() - INTERVAL '7 days'",
])
def test_facts_detect_time_windows(schema, where):
    assert extract(f"SELECT count(*) FROM incidents WHERE {where}", schema).time_filters


@pytest.mark.parametrize("where", [
    "resolved_at IS NOT NULL",                       # a definition, not a window
    "priority = 1",
    "state = 'new'",
])
def test_facts_do_not_mistake_definitions_for_windows(schema, where):
    assert not extract(f"SELECT count(*) FROM incidents WHERE {where}", schema).time_filters


def test_facts_column_to_column_time_comparison_is_not_a_window(schema):
    f = extract("SELECT count(*) FROM incident_slas WHERE completed_at > due_at", schema)
    assert not f.time_filters


def test_facts_uses_now_and_limit_and_cte(schema):
    f = extract("WITH x AS (SELECT id FROM incidents WHERE opened_at > current_date) SELECT * FROM x LIMIT 5", schema)
    assert f.uses_now and f.limit == 5 and f.tables == {"incidents"}


# ================================================================== grounding

def codes(sig: Signal) -> list[str]:
    return [f.code for f in sig.findings]


def test_grounding_catches_invented_value(schema):
    q = "How many open incidents are there?"
    s = check_grounding(q, extract("SELECT count(*) FROM incidents WHERE state = 'open'", schema), schema)
    assert codes(s) == ["invented_value"] and s.findings[0].cap == 0.4 and s.score < 0.5


def test_grounding_explains_case_mismatch(schema):
    s = check_grounding("How many network incidents?",
                        extract("SELECT count(*) FROM incidents WHERE category = 'Network'", schema), schema)
    assert "case-sensitive" in s.findings[0].message


def test_grounding_accepts_case_folded_comparison(schema):
    s = check_grounding("How many users are in finance?",
                        extract("SELECT count(*) FROM users WHERE lower(department) = 'finance'", schema), schema)
    assert s.findings == [] and s.score == 1.0


def test_grounding_checks_lookup_table_names(schema):
    sql = "SELECT count(*) FROM incidents i JOIN assignment_groups g ON g.id = i.group_id WHERE g.name = 'Networking Team'"
    assert codes(check_grounding("How many incidents for the networking team?", extract(sql, schema), schema)) == ["invented_value"]


def test_grounding_catches_unrequested_time_filter(schema):
    # The exact failure observed from qwen2.5:7b in Phase 2.
    q = "What is the average resolution time in hours by category for high priority incidents?"
    sql = ("SELECT category, avg(EXTRACT(EPOCH FROM (resolved_at - opened_at))/3600) FROM incidents "
           "WHERE priority IN (1,2) AND resolved_at IS NOT NULL AND opened_at >= DATE '2026-11-30' - INTERVAL '1 month' GROUP BY category")
    assert "unrequested_time_filter" in codes(check_grounding(q, extract(sql, schema), schema))


def test_grounding_catches_dropped_time_filter(schema):
    # The exact failure observed in Phase 1: "in 2026" silently dropped.
    q = "How many incidents did Network Operations receive in 2026?"
    sql = "SELECT count(*) FROM incidents i JOIN assignment_groups g ON g.id = i.group_id WHERE g.name = 'Network Operations'"
    assert codes(check_grounding(q, extract(sql, schema), schema)) == ["missing_time_filter"]


def test_grounding_accepts_requested_window(schema):
    q = "How many incidents did Network Operations receive in 2026?"
    sql = ("SELECT count(*) FROM incidents i JOIN assignment_groups g ON g.id = i.group_id "
           "WHERE g.name = 'Network Operations' AND EXTRACT(YEAR FROM i.opened_at) = 2026")
    assert check_grounding(q, extract(sql, schema), schema).findings == []


def test_grounding_grouping_by_month_is_not_a_window(schema):
    q = "How many incidents were opened per month?"
    sql = "SELECT date_trunc('month', opened_at) AS m, count(*) FROM incidents GROUP BY 1"
    assert check_grounding(q, extract(sql, schema), schema).findings == []


def test_grounding_missing_aggregation_and_top_n(schema):
    s = check_grounding("How many critical incidents are there?",
                        extract("SELECT id FROM incidents WHERE priority = 1", schema), schema)
    assert "missing_aggregation" in codes(s)
    s = check_grounding("Top 5 categories by incident count",
                        extract("SELECT category, count(*) FROM incidents GROUP BY 1 ORDER BY 2 DESC LIMIT 10", schema), schema)
    assert codes(s) == ["top_n_mismatch"]


def test_grounding_flags_real_clock(schema):
    s = check_grounding("Incidents opened in the last 7 days",
                        extract("SELECT count(*) FROM incidents WHERE opened_at > now() - INTERVAL '7 days'", schema), schema)
    assert codes(s) == ["uses_real_clock"]


# ================================================================== coverage

def linked(glossary=(), value_hits=None, tables=("incidents",)):
    return Linked(tables=list(tables), scores={}, glossary=list(glossary), value_hits=value_hits or {})


def test_coverage_met(schema):
    f = extract("SELECT count(*) FROM incidents WHERE state IN ('new','in_progress','on_hold')", schema)
    s = check_coverage(linked([g("open incident")]), f, ["incidents"])
    assert s.applicable and s.score == 1.0 and s.findings == []


def test_coverage_missing_term_evidence(schema):
    f = extract("SELECT count(*) FROM incidents WHERE priority = 1", schema)  # 'breached' never touched
    s = check_coverage(linked([g("breached SLA")], tables=["incidents", "incident_slas"]), f, ["incidents", "incident_slas"])
    assert codes(s) == ["missing_expected_column"] and s.score == 0.0


def test_coverage_named_entity_needs_its_table(schema):
    f = extract("SELECT count(*) FROM incidents WHERE group_id = 2", schema)  # hard-coded id, no join
    s = check_coverage(linked(value_hits={"assignment_groups": "Network Operations"}), f, ["incidents", "assignment_groups"])
    assert codes(s) == ["missing_expected_column"]


def test_coverage_not_applicable_when_nothing_expected(schema):
    s = check_coverage(linked(), extract("SELECT count(*) FROM incidents", schema), ["incidents"])
    assert not s.applicable and s.score is None


def test_coverage_flags_table_not_in_prompt(schema):
    s = check_coverage(linked(), extract("SELECT count(*) FROM users", schema), ["incidents"])
    assert codes(s) == ["table_not_in_prompt"]


# ================================================================== sanity

def test_sanity_clean(schema):
    s = check_results(result(["team", "open_incidents"], [["Service Desk", 120], ["Network Operations", 40]]), None, schema)
    assert s.findings == [] and s.score == 1.0


def test_sanity_empty(schema):
    assert codes(check_results(result(["n"], []), None, schema)) == ["empty_result"]


def test_sanity_all_null_and_null_heavy(schema):
    s = check_results(result(["team", "x"], [[None, 1]] * 3), None, schema)
    assert "all_null_column" in codes(s)
    rows = [["a", None], ["b", None], ["c", None], ["d", 1], ["e", None]]
    assert "null_heavy_column" in codes(check_results(result(["k", "v"], rows), None, schema))


def test_sanity_ranges(schema):
    assert "negative_value" in codes(check_results(result(["avg_hours"], [[-3.5]]), None, schema))
    assert "percentage_out_of_range" in codes(check_results(result(["breach_rate"], [[350]]), None, schema))
    s = check_results(result(["opened"], [[dt.datetime(1970, 1, 1)]]), None, schema)
    assert "date_out_of_range" in codes(s)
    assert check_results(result(["opened"], [[dt.date(2026, 3, 1)]]), None, schema).findings == []


def test_sanity_duplicate_rows_after_join(schema):
    f = extract("SELECT i.id FROM incidents i JOIN incident_slas s ON s.incident_id = i.id", schema)
    assert "duplicate_rows" in codes(check_results(result(["id"], [[1], [1], [2]]), f, schema))


# ================================================================== agreement

def test_agree_identical_despite_names_and_order():
    a = result(["team", "n"], [["A", 3], ["B", 5]])
    b = result(["cnt", "group_name"], [[5, "b"], [3, "a"]])
    assert compare_results(a, b).verdict == "identical"


def test_agree_extra_columns_and_rounding():
    a = result(["category", "avg_hours"], [["hardware", 23.4567], ["network", 10.0]])
    b = result(["category", "id", "avg"], [["hardware", 1, 23.5], ["network", 2, 10.04]])
    c = compare_results(a, b)
    assert c.verdict == "same_answer_extra_columns" and c.score == 0.95


def test_agree_different_scalar():
    c = compare_results(result(["n"], [[853]]), result(["count"], [[4210]]))
    assert c.verdict == "different" and c.score == 0.0


def test_agree_partial_when_one_keeps_a_null_group():
    a = result(["team", "n"], [[f"t{i}", i] for i in range(8)])
    b = result(["team", "n"], [[f"t{i}", i] for i in range(8)] + [[None, 99]])
    c = compare_results(a, b)
    assert c.verdict == "partial" and 0.4 < c.score < 0.5


def test_agree_both_empty():
    assert compare_results(result(["n"], []), result(["m"], [])).score == 1.0


def test_agree_wrong_values_same_shape():
    a = result(["team", "n"], [["A", 3], ["B", 5]])
    b = result(["team", "n"], [["A", 30], ["B", 50]])
    assert compare_results(a, b).score < 0.5


# ================================================================== confidence

def sig(name, score, findings=(), applicable=True):
    return Signal(name=name, score=score if applicable else None, applicable=applicable, findings=list(findings))


def test_combine_weighted_mean_all_clean():
    r = combine([sig(n, 1.0) for n in DEFAULT_WEIGHTS])
    assert r.score == 1.0 and r.band == "high" and r.capped_by == []
    assert abs(sum(s.weight for s in r.signals) - 1.0) < 1e-6


def test_combine_cap_beats_average():
    bad = Finding(code="invented_value", severity="critical", message="x", cap=0.4)
    sigs = [sig(n, 1.0) for n in DEFAULT_WEIGHTS if n != "grounding"] + [sig("grounding", 0.3, [bad])]
    r = combine(sigs)
    assert r.weighted_mean > 0.8 and r.score == 0.4 and r.band == "low" and r.capped_by == ["invented_value"]


def test_combine_ignores_not_applicable_and_renormalises():
    r = combine([sig("agreement", 1.0), sig("back_translation", 0.0), sig("coverage", None, applicable=False)])
    assert r.signals[2].weight == 0.0
    assert r.score == pytest.approx(0.30 / 0.55, abs=1e-3)


def test_combine_thin_evidence_cannot_be_high():
    r = combine([sig("sanity", 1.0)])
    assert r.score == 0.79 and r.band == "medium" and r.capped_by == ["insufficient_evidence"]


def test_combine_unverified_when_nothing_ran():
    r = combine([sig("coverage", None, applicable=False)])
    assert r.score is None and r.band == "unverified"


def test_bands():
    assert [band_for(x) for x in (0.95, 0.8, 0.79, 0.5, 0.49, None)] == ["high", "high", "medium", "medium", "low", "unverified"]


# ================================================================== calibration

def test_calibration_perfect_and_bad():
    scores = [0.9] * 10 + [0.1] * 10
    correct = [True] * 9 + [False] + [False] * 9 + [True]
    assert expected_calibration_error(scores, correct) == pytest.approx(0.0, abs=1e-9)
    over = [0.9] * 10
    assert expected_calibration_error(over, [True] * 5 + [False] * 5) == pytest.approx(0.4)


def test_brier_and_bins():
    assert brier_score([0.5, 0.5], [True, False]) == 0.25
    assert brier_score([1.0, 0.0], [True, False]) == 0.0
    bins = reliability_bins([0.05, 0.95, 1.0], [False, True, True], n_bins=5)
    assert bins[0].count == 1 and bins[-1].count == 2 and bins[-1].accuracy == 1.0
    with pytest.raises(ValueError):
        brier_score([1.2], [True])


# ================================================================== back-translation

class FakeLLM(LLMClient):
    """Replies by schema title and records every prompt, so we can assert what the model SAW."""
    name = "fake"

    def __init__(self, replies: dict[str, dict], fail: bool = False):
        self.replies, self.prompts, self.fail = replies, [], fail

    def _complete_json(self, system, prompt, schema):
        if self.fail:
            raise LLMError("boom")
        self.prompts.append((schema.get("title"), prompt))
        return json.dumps(self.replies[schema["title"]])

    def embed(self, texts):
        return [[1.0, float(len(t) % 7)] for t in texts]


def test_back_translation_describer_never_sees_the_question(schema):
    q = "How many open incidents are there UNIQUEMARKER?"
    llm = FakeLLM({"BackTranslation": {"question": "How many incidents are open?"},
                   "Judgement": {"differences": [], "verdict": "match"}})
    s = check_back_translation(llm, q, "SELECT count(*) FROM incidents WHERE resolved_at IS NULL", schema,
                               ["incidents"], [g("open incident")])
    describe_prompt = next(p for title, p in llm.prompts if title == "BackTranslation")
    judge_prompt = next(p for title, p in llm.prompts if title == "Judgement")
    assert "UNIQUEMARKER" not in describe_prompt      # independence: blind description
    assert "UNIQUEMARKER" in judge_prompt
    assert s.score == 1.0 and s.findings == []


@pytest.mark.parametrize("verdict,score,code,severity", [("partial", 0.4, "back_translation_partial", "minor"),
                                                         ("mismatch", 0.0, "back_translation_mismatch", "critical")])
def test_back_translation_verdicts(schema, verdict, score, code, severity):
    llm = FakeLLM({"BackTranslation": {"question": "Average resolution time last month", "filters": ["last month"]},
                   "Judgement": {"differences": ["adds a last-month window"], "verdict": verdict}})
    s = check_back_translation(llm, "Average resolution time?", "SELECT 1", schema, [], [])
    assert s.score == score and codes(s) == [code] and "last-month" in s.findings[0].message
    assert s.findings[0].severity == severity


def test_combine_corroborated_problems_lower_the_ceiling():
    major = lambda code: Finding(code=code, severity="major", message="x", cap=0.6)  # noqa: E731
    one = combine([sig("grounding", 0.6, [major("a")]), sig("agreement", 1.0), sig("back_translation", 1.0)])
    two = combine([sig("grounding", 0.6, [major("a")]), sig("agreement", 0.6, [major("b")]), sig("back_translation", 1.0)])
    assert one.score == 0.6 and "corroborated_problems" not in one.capped_by
    assert two.score == 0.45 and two.capped_by == ["corroborated_problems"] and two.band == "low"


def test_agree_same_keys_different_measure_is_different():
    # Observed live: same 6 categories, different averages (one query had an extra time filter).
    a = result(["category", "avg_hours"], [["software", 9.1], ["access", 5.5], ["network", 3.6]])
    b = result(["category", "avg_resolution_time"], [["software", 12.7], ["access", 8.2], ["network", 6.1]])
    assert compare_results(a, b).verdict == "different"


# ================================================================== join keys

def test_join_on_wrong_foreign_key_is_caught(schema):
    # incidents.group_id -> assignment_groups; joining assignment_groups to the wrong column:
    sch = schema.model_copy(deep=True)
    sch.tables["incidents"].foreign_keys.append(ForeignKey(column="assigned_to_id", ref_table="users", ref_column="id"))
    bad = extract("SELECT g.name, count(*) FROM incidents i JOIN assignment_groups g ON g.id = i.assigned_to_id GROUP BY 1", sch)
    s = check_grounding("How many incidents does each team have?", bad, sch)
    assert codes(s) == ["wrong_join_key"] and "references users" in s.findings[0].message
    good = extract("SELECT g.name, count(*) FROM incidents i JOIN assignment_groups g ON g.id = i.group_id GROUP BY 1", sch)
    assert check_grounding("How many incidents does each team have?", good, sch).findings == []


def test_undeclared_join_is_only_minor(schema):
    f = extract("SELECT count(*) FROM incidents i JOIN incident_slas s ON s.id = i.priority", schema)
    s = check_grounding("How many incidents are there?", f, schema)
    assert codes(s) == ["undeclared_join"] and s.findings[0].severity == "minor"


def test_agree_midnight_timestamp_equals_date():
    # Found in the planted run: date_trunc() returns timestamps, '::date' returns dates.
    a = result(["month", "n"], [[dt.date(2026, 1, 1), 10], [dt.date(2026, 2, 1), 12]])
    b = result(["month", "n"], [[dt.datetime(2026, 1, 1, tzinfo=dt.timezone.utc), 10], [dt.datetime(2026, 2, 1), 12]])
    assert compare_results(a, b).verdict == "identical"
