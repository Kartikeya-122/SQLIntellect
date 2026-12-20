"""API building blocks that need neither a database nor a model."""

import pytest
from pydantic import ValidationError

from sqlintellect.api.history import HistoryStore
from sqlintellect.api.limits import BusyGate, RateLimiter
from sqlintellect.api.schemas import FeedbackRequest, QueryRequest
from sqlintellect.guardrails.models import ExecutionResult, QueryResult, RuleResult, ValidationReport
from sqlintellect.verification.models import ConfidenceReport, Finding, Signal


# ------------------------------------------------------------------ rate limiter

class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_rate_limiter_blocks_after_limit_and_reports_retry_time():
    clock = Clock()
    rl = RateLimiter(2, window_s=60, clock=clock)
    assert rl.check("a") is None and rl.check("a") is None
    clock.t += 10
    wait = rl.check("a")
    assert wait is not None and 49 <= wait <= 51        # first hit was 10 s ago, window is 60 s


def test_rate_limiter_window_expires_and_clients_are_independent():
    clock = Clock()
    rl = RateLimiter(1, window_s=60, clock=clock)
    assert rl.check("a") is None and rl.check("a") is not None
    assert rl.check("b") is None                        # another client is unaffected
    clock.t += 61
    assert rl.check("a") is None                        # the window slid past the first hit


def test_rate_limiter_zero_disables():
    rl = RateLimiter(0)
    assert all(rl.check("a") is None for _ in range(100))


def test_busy_gate():
    g = BusyGate(1)
    assert g.try_enter() and not g.try_enter()
    g.leave()
    assert g.try_enter()


# ------------------------------------------------------------------ request validation

@pytest.mark.parametrize("kw", [
    {},                                                  # neither
    {"question": "how many incidents?", "sql": "SELECT 1"},   # both
    {"question": "how many incidents?", "parent_id": 1},      # parent_id without sql
    {"question": "x" * 501},                             # too long
    {"question": "hi"},                                  # too short
    {"sql": "S" * 5001},
])
def test_query_request_rejects_bad_shapes(kw):
    with pytest.raises(ValidationError):
        QueryRequest(**kw)


def test_query_request_accepts_valid_shapes():
    assert QueryRequest(question="how many incidents?").verify is True
    assert QueryRequest(sql="SELECT 1", parent_id=3).parent_id == 3


def test_feedback_corrected_sql_only_with_incorrect():
    FeedbackRequest(verdict="incorrect", corrected_sql="SELECT 1")
    with pytest.raises(ValidationError):
        FeedbackRequest(verdict="correct", corrected_sql="SELECT 1")
    with pytest.raises(ValidationError):
        FeedbackRequest(verdict="maybe")


# ------------------------------------------------------------------ history store

def result(question="how many?", sql="SELECT 1", status="ok", rows=None, conf=None, violations=()):
    r = QueryResult(status=status, question=question, sql=sql)
    if rows is not None:
        r = r.model_copy(update={"execution": ExecutionResult(columns=["n"], rows=rows, row_count=len(rows),
                                                              truncated=False, elapsed_ms=1.0)})
    if violations:
        r = r.model_copy(update={"validation": ValidationReport(
            allowed=False, sql_in=sql, results=[RuleResult(rule=v, passed=False, reason="x") for v in violations])})
    if conf:
        r = r.model_copy(update={"confidence": conf})
    return r


def test_history_roundtrip_newest_first():
    s = HistoryStore(":memory:")
    a, b = s.record(result("first")), s.record(result("second"))
    assert [i.question for i in s.list()] == ["second", "first"] and s.get(a).question == "first"
    assert s.get(999) is None and b == a + 1


def test_history_never_stores_result_rows():
    s = HistoryStore(":memory:")
    qid = s.record(result(rows=[["alice@example.com"], ["bob@example.com"]]))
    assert s.get(qid).row_count == 2
    with s._conn() as c:
        dump = " ".join(str(tuple(r)) for r in c.execute("SELECT * FROM queries"))
    assert "alice" not in dump                            # privacy: rows are not persisted


def test_history_keeps_findings_violations_and_confidence():
    s = HistoryStore(":memory:")
    conf = ConfidenceReport(score=0.4, band="low", signals=[Signal(name="grounding", score=0.3, findings=[
        Finding(code="invented_value", severity="critical", message="no such state"),
        Finding(code="truncated", severity="info", message="skip me")])])
    qid = s.record(result(status="blocked", violations=["single_statement"], conf=conf))
    item = s.get(qid)
    assert item.band == "low" and item.confidence == 0.4 and item.violations == ["single_statement"]
    assert [f["code"] for f in item.findings] == ["invented_value"]   # info findings are omitted


def test_feedback_starts_pending_and_latest_verdict_is_shown():
    s = HistoryStore(":memory:")
    qid = s.record(result())
    f1 = s.add_feedback(qid, "incorrect", "SELECT 2", "wrong column")
    s.add_feedback(qid, "correct")
    assert s.get(qid).feedback == "correct"
    pending = s.list_feedback("pending")
    assert [p.review_status for p in pending] == ["pending", "pending"] and pending[0].question == "how many?"
    assert s.set_review(f1, "approved") and not s.set_review(999, "approved")
    assert [p.id for p in s.list_feedback("approved")] == [f1]


def test_history_survives_a_restart(tmp_path):
    path = tmp_path / "sub" / "h.db"
    qid = HistoryStore(path).record(result("persisted"))
    assert HistoryStore(path).get(qid).question == "persisted"
