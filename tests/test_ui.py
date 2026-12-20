"""Drive the Streamlit page headlessly (streamlit.testing AppTest) against a fake API client.

Canned responses are built from the REAL response models, so the fake cannot drift from the
contract. These tests check what the page shows and which API calls a click makes; they do
not judge the visual layout (see the Phase 4 doc for what was looked at by eye).
"""

from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

import sqlintellect.ui.client as client_mod
from sqlintellect.api.schemas import QueryResponse
from sqlintellect.guardrails.models import ExecutionResult, RuleResult, ValidationReport
from sqlintellect.ui.client import APIError
from sqlintellect.verification.models import ConfidenceReport, Finding, Signal

APP = str(Path(__file__).resolve().parents[1] / "src/sqlintellect/ui/app.py")


def ok_response(id=1, band="high", score=0.9, findings=(), sql="SELECT count(*) AS n FROM incidents"):
    conf = ConfidenceReport(score=score, band=band, model_self_confidence=0.9, capped_by=["corroborated_problems"] if findings else [],
                            signals=[Signal(name="grounding", score=score, weight=0.5, findings=list(findings), summary="checked"),
                                     Signal(name="coverage", applicable=False, summary="nothing to check"),
                                     Signal(name="back_translation", score=1.0, weight=0.5, summary="judge verdict: match",
                                            evidence={"back_translated_question": "How many incidents are there?"})])
    return QueryResponse(
        id=id, status="ok", question="How many incidents?", sql=sql, executed_sql=sql + " LIMIT 100", explanation="Counts incidents.",
        model_confidence=0.9, confidence=conf,
        validation=ValidationReport(allowed=True, sql_in=sql, results=[RuleResult(rule="parse", passed=True)], notes=["added LIMIT 100"]),
        execution=ExecutionResult(columns=["n"], rows=[[25000]], row_count=1, truncated=False, elapsed_ms=3.2)).model_dump(mode="json")


class FakeAPI:
    instances: list["FakeAPI"] = []
    responses: list = []
    healthy = True

    def __init__(self, *a, **k):
        self.calls: list[tuple] = []
        FakeAPI.instances.append(self)

    def health(self):
        return FakeAPI.healthy

    def history(self, limit=15):
        return [{"id": 1, "created_at": "t", "question": "How many incidents?", "source": "llm", "parent_id": None,
                 "sql": "SELECT 1", "status": "ok", "confidence": 0.9, "band": "high", "row_count": 1,
                 "findings": [], "violations": [], "error": "", "feedback": None}]

    def schema(self):
        return {"data_start": "a", "data_as_of": "b", "tables": [{"name": "incidents", "description": "Tickets"}]}

    def query(self, **kw):
        self.calls.append(("query", kw))
        r = FakeAPI.responses.pop(0)
        if isinstance(r, Exception):
            raise r
        return r

    def feedback(self, *a, **k):
        self.calls.append(("feedback", a, k))
        return {"feedback_id": 1}


@pytest.fixture
def page(monkeypatch):
    import streamlit as st
    st.cache_resource.clear()
    FakeAPI.instances, FakeAPI.responses, FakeAPI.healthy = [], [], True
    monkeypatch.setattr(client_mod, "APIClient", FakeAPI)
    return AppTest.from_file(APP, default_timeout=20)


def ask(at, text="How many incidents?"):
    at.text_input(key="question").set_value(text)
    next(b for b in at.button if b.label == "Ask").click()
    return at.run()


def api_calls():
    return [c for inst in FakeAPI.instances for c in inst.calls]


def test_good_answer_shows_table_confidence_and_sql(page):
    FakeAPI.responses = [ok_response()]
    at = ask(page.run())
    assert not at.exception
    assert any("Confidence: High (0.90)" in m.value for m in at.markdown)
    assert len(at.dataframe) == 1
    assert any("SELECT count(*)" in c.value for c in at.code)
    assert ("query", {"question": "How many incidents?", "verify": True}) in api_calls()


def test_low_confidence_lists_findings_and_the_cap(page):
    f = Finding(code="invented_value", severity="critical", message="state = 'open' matches no stored value", cap=0.4)
    FakeAPI.responses = [ok_response(band="low", score=0.4, findings=[f])]
    at = ask(page.run())
    text = " ".join(m.value for m in at.markdown)
    assert "🔴 Confidence: Low (0.40)" in text and "invented_value" in text and "matches no stored value" in text
    assert any("corroborated_problems" in w.value for w in at.warning)


def test_blocked_answer_shows_the_rules_and_no_table(page):
    r = ok_response()
    r.update(status="blocked", execution=None, validation={"allowed": False, "sql_in": "DROP TABLE users", "sql_out": None,
             "results": [{"rule": "statement_type", "passed": False, "reason": "only SELECT queries are allowed, got DROP"}],
             "tables": [], "columns": [], "notes": [], "explain_cost": None}, confidence=None)
    FakeAPI.responses = [r]
    at = ask(page.run(), "drop the users table")
    assert any("Blocked by guardrails" in e.value for e in at.error)
    assert any("statement_type" in m.value for m in at.markdown) and len(at.dataframe) == 0


def test_clarification_buttons_ask_again_with_the_choice(page):
    clar = ok_response()
    clar.update(status="clarification", sql=None, execution=None, confidence=None, validation=None,
                clarifying_question="Which window?", interpretations=["last 7 days", "last 30 days"])
    FakeAPI.responses = [clar, ok_response(id=2)]
    at = ask(page.run(), "show recent incidents")
    assert any("Which window?" in i.value for i in at.info)
    next(b for b in at.button if b.label == "last 30 days").click()
    at = at.run()
    assert api_calls()[-1][1]["question"] == "How many incidents? (last 30 days)"
    assert len(at.dataframe) == 1


def test_editing_sql_calls_the_api_with_sql_and_parent(page):
    FakeAPI.responses = [ok_response(id=7), {**ok_response(id=8, sql="SELECT 2"), "source": "user"}]
    at = ask(page.run())
    at.text_area(key="edit_7").set_value("SELECT 2")
    next(b for b in at.button if b.label == "Run edited SQL").click()
    at = at.run()
    assert api_calls()[-1] == ("query", {"sql": "SELECT 2", "parent_id": 7})
    assert any("edited SQL" in c.value for c in at.caption)


def test_feedback_buttons_and_correction(page):
    FakeAPI.responses = [ok_response(id=5)]
    at = ask(page.run())
    next(b for b in at.button if b.label == "👍 Correct").click()
    at = at.run()
    assert api_calls()[-1][:2] == ("feedback", (5, "correct", None))
    assert any("Recorded for review" in s.value for s in at.success)
    at.text_area(key="fix_5").set_value("SELECT 99")
    next(b for b in at.button if b.label == "Send correction").click()
    at.run()
    assert api_calls()[-1][1] == (5, "incorrect", "SELECT 99")


def test_api_errors_are_explained(page):
    FakeAPI.responses = [APIError(429, "rate limit exceeded; retry in 30s")]
    at = ask(page.run())
    assert any("Slow down" in e.value and "retry in 30s" in e.value for e in at.error)


def test_unreachable_api_stops_with_instructions(page):
    FakeAPI.healthy = False
    at = page.run()
    assert any("not reachable" in e.value for e in at.error) and len(at.text_input) == 0


def test_history_item_can_be_opened_and_rerun(page):
    at = page.run()
    next(b for b in at.button if b.key == "hist_1").click()
    at = at.run()
    assert any("History #1" in s.value for s in at.subheader)
    FakeAPI.responses = [ok_response(id=2, sql="SELECT 1")]
    next(b for b in at.button if b.label == "Re-run this SQL").click()
    at.run()
    assert api_calls()[-1] == ("query", {"sql": "SELECT 1", "parent_id": 1})
