import json

import pytest

from sqlintellect.api.history import HistoryStore
from sqlintellect.api.review import ReviewError, approve, reject
from sqlintellect.guardrails import GuardrailConfig, Validator
from sqlintellect.guardrails.models import QueryResult


@pytest.fixture
def env(tmp_path):
    store = HistoryStore(":memory:")
    validator = Validator(GuardrailConfig(allowed_tables={"incidents", "users"}))
    qid = store.record(QueryResult(status="ok", question="How many incidents?", sql="SELECT count(*) FROM incidents"))
    return store, validator, tmp_path, qid


def lines(path):
    return [json.loads(x) for x in open(path, encoding="utf-8")]


def test_nothing_is_exported_until_approved(env):
    store, validator, out, qid = env
    store.add_feedback(qid, "correct")
    assert not (out / "candidate_examples.jsonl").exists()          # a click alone changes nothing
    assert store.list_feedback("pending")[0].review_status == "pending"


def test_approving_correct_feedback_makes_a_candidate_example(env):
    store, validator, out, qid = env
    fid = store.add_feedback(qid, "correct")
    path = approve(store, fid, validator, out)
    rec = lines(path)[0]
    assert rec["question"] == "How many incidents?" and rec["sql"] == "SELECT count(*) FROM incidents"
    assert store.list_feedback("approved")[0].id == fid


def test_approving_incorrect_feedback_makes_an_eval_case(env):
    store, validator, out, qid = env
    fid = store.add_feedback(qid, "incorrect", "SELECT count(*) FROM incidents WHERE state = 'new'", "only new")
    rec = lines(approve(store, fid, validator, out))[0]
    assert rec["wrong_sql"] and rec["expected_sql"].endswith("'new'") and rec["needs_expected_sql"] is False


def test_incorrect_without_correction_is_flagged_for_a_human(env):
    store, validator, out, qid = env
    rec = lines(approve(store, store.add_feedback(qid, "incorrect"), validator, out))[0]
    assert rec["needs_expected_sql"] is True and rec["expected_sql"] is None


def test_hostile_sql_in_the_feedback_file_is_rejected_at_approval(env):
    store, validator, out, qid = env
    # Simulates someone editing the SQLite file by hand: the API would have refused this correction.
    fid = store.add_feedback(qid, "incorrect", "DROP TABLE users")
    with pytest.raises(ReviewError, match="fails the guardrails"):
        approve(store, fid, validator, out)
    assert not (out / "eval_cases.jsonl").exists() and store.list_feedback("pending")[0].id == fid


def test_cannot_approve_twice_or_approve_the_unknown(env):
    store, validator, out, qid = env
    fid = store.add_feedback(qid, "correct")
    approve(store, fid, validator, out)
    with pytest.raises(ReviewError, match="already approved"):
        approve(store, fid, validator, out)
    with pytest.raises(ReviewError, match="not found"):
        approve(store, 999, validator, out)


def test_rejecting(env):
    store, validator, out, qid = env
    fid = store.add_feedback(qid, "correct")
    reject(store, fid)
    assert store.list_feedback("rejected")[0].id == fid
    with pytest.raises(ReviewError):
        reject(store, 999)


def test_edited_sql_without_a_question_cannot_be_promoted(env):
    store, validator, out, _ = env
    qid = store.record(QueryResult(status="ok", question=None, source="user", sql="SELECT 1"))
    with pytest.raises(ReviewError, match="no question"):
        approve(store, store.add_feedback(qid, "correct"), validator, out)
