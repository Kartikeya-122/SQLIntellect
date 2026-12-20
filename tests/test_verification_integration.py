"""Verification inside the real pipeline (needs Docker Postgres; no real LLM).

The LLM is scripted per output type, so each test controls exactly what the "model" says
for the primary SQL, the independent second attempt, the blind description and the judge.
"""

from __future__ import annotations

import hashlib
import json
import re

import pytest
from sqlalchemy import text

from sqlintellect.config import get_settings
from sqlintellect.db import readonly_engine
from sqlintellect.llm import LLMClient, LLMError
from sqlintellect.pipeline import QueryService
from sqlintellect.verification.verifier import VerifyConfig

pytestmark = pytest.mark.integration

OPEN = "SELECT count(*) AS n FROM incidents WHERE state IN ('new', 'in_progress', 'on_hold')"


def draft(sql: str, **kw) -> dict:
    return {"reasoning": "r", "needs_clarification": False, "sql": sql, "explanation": "e", "confidence": 0.9, **kw}


class ScriptedLLM(LLMClient):
    """SQLDraft replies are consumed in order (primary first, then the second attempt)."""
    name = "scripted"

    def __init__(self, drafts: list[dict], back: dict | None = None, verdict: str = "match", fail_describe=False):
        self.drafts = list(drafts)
        self.back = back or {"question": "How many incidents are open?"}
        self.verdict, self.fail_describe = verdict, fail_describe

    def _complete_json(self, system, prompt, schema):
        title = schema.get("title")
        if title == "SQLDraft":
            return json.dumps(self.drafts.pop(0))
        if title == "BackTranslation":
            if self.fail_describe:
                raise LLMError("model timed out")
            return json.dumps(self.back)
        if title == "Judgement":
            return json.dumps({"differences": [] if self.verdict == "match" else ["differs"], "verdict": self.verdict})
        raise AssertionError(title)

    def embed(self, texts):
        out = []
        for t in texts:
            v = [0.0] * 64
            for w in re.findall(r"[a-z_]+", t.lower()):
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % 64] += 1
            out.append(v)
        return out


@pytest.fixture(scope="module")
def ro():
    return readonly_engine(get_settings())


def ask(ro, llm, question="How many open incidents are there?", **kw):
    return QueryService(llm, ro, **kw).ask(question)


def test_agreeing_correct_answer_scores_high(ro):
    alt = "SELECT count(id) FROM incidents WHERE resolved_at IS NULL"   # different SQL, same rows
    r = ask(ro, ScriptedLLM([draft(OPEN), draft(alt)]))
    c = r.confidence
    assert r.status == "ok" and c is not None and c.band == "high", c
    sig = {s.name: s for s in c.signals}
    assert sig["agreement"].score == 1.0 and not sig["agreement"].evidence["same_sql"]
    assert c.model_self_confidence == 0.9   # shown, never counted


def test_invented_value_end_to_end_is_low(ro):
    r = ask(ro, ScriptedLLM([draft("SELECT count(*) FROM incidents WHERE state = 'open'"), draft(OPEN)]))
    c = r.confidence
    assert r.execution.rows == [[0]]              # it RAN fine: guardrails can't see this
    assert c.band == "low" and "invented_value" in [f.code for f in c.findings]


def test_verifiers_second_query_goes_through_guardrails(ro):
    with ro.connect() as conn:
        before = conn.execute(text("SELECT count(*) FROM incidents")).scalar()
    r = ask(ro, ScriptedLLM([draft(OPEN), draft("DELETE FROM incidents")]))
    with ro.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM incidents")).scalar() == before
    agreement = next(s for s in r.confidence.signals if s.name == "agreement")
    assert not agreement.applicable and "blocked" in agreement.summary
    assert r.status == "ok"                      # the primary answer is still delivered


def test_failed_check_degrades_gracefully(ro):
    r = ask(ro, ScriptedLLM([draft(OPEN), draft(OPEN)], fail_describe=True))
    bt = next(s for s in r.confidence.signals if s.name == "back_translation")
    assert r.status == "ok" and not bt.applicable and "could not run" in bt.summary
    assert r.confidence.score is not None


def test_alternative_that_declines_lowers_confidence(ro):
    r = ask(ro, ScriptedLLM([draft(OPEN), draft("")]))
    assert "alternative_declined" in [f.code for f in r.confidence.findings]
    assert r.confidence.score <= 0.6


def test_user_sql_confidence_is_capped(ro):
    svc = QueryService(ScriptedLLM([]), ro)
    r = svc.run_sql(OPEN)
    assert r.confidence.band == "medium" and r.confidence.capped_by == ["insufficient_evidence"]


def test_verification_can_be_switched_off(ro):
    r = ask(ro, ScriptedLLM([draft(OPEN)]), verify=VerifyConfig(enabled=False))
    assert r.status == "ok" and r.confidence is None


def test_blocked_answers_are_not_verified(ro):
    r = ask(ro, ScriptedLLM([draft("DROP TABLE users")]))
    assert r.status == "blocked" and r.confidence is None


def test_suspect_second_attempt_cannot_condemn_a_correct_answer(ro):
    # The second attempt invents a time window (no time words in the question) and disagrees.
    alt = "SELECT count(*) FROM incidents WHERE state IN ('new','in_progress','on_hold') AND opened_at >= DATE '2026-11-01'"
    r = ask(ro, ScriptedLLM([draft(OPEN), draft(alt)]))
    ag = next(s for s in r.confidence.signals if s.name == "agreement")
    assert [f.code for f in ag.findings] == ["alternative_unreliable"]
    assert "unrequested_time_filter" in ag.evidence["alternative_problems"]
    assert ag.score == 0.5 and r.confidence.score > 0.6
