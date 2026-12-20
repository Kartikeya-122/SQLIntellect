"""Human review of user feedback: the gate between "a user clicked" and "the system learns".

Feedback is untrusted input that would end up in two sensitive places:
  * the eval set (Phase 5) - a bad case would corrupt the metrics we report;
  * the few-shot examples shown to the model - a bad example would steer every future answer
    (data poisoning: "learn" a wrong or malicious pattern from a crafted thumbs-up).
So nothing flows automatically. A person approves each item, and even then the SQL is
re-validated by the guardrails (the SQLite file is a separate trust boundary: it could have
been edited by hand).

Approved items are appended to JSONL files under `evals/feedback/`. They are NOT loaded
into the prompt automatically; adopting an example is a deliberate code change that goes
through review like any other.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlintellect.api.history import FeedbackItem, HistoryStore
from sqlintellect.guardrails import Validator

EVAL_CASES = "eval_cases.jsonl"          # from approved 'incorrect' feedback
CANDIDATE_EXAMPLES = "candidate_examples.jsonl"   # from approved 'correct' feedback


class ReviewError(ValueError):
    pass


def _append(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _require_safe(validator: Validator, sql: str, what: str) -> None:
    report = validator.validate(sql)
    if not report.allowed:
        raise ReviewError(f"{what} fails the guardrails: " + "; ".join(v.reason for v in report.violations))


def approve(store: HistoryStore, feedback_id: int, validator: Validator, out_dir: Path) -> str:
    """Approve one pending feedback item. Returns the file it was written to."""
    item = next((f for f in store.list_feedback() if f.id == feedback_id), None)
    if item is None:
        raise ReviewError(f"feedback {feedback_id} not found")
    if item.review_status != "pending":
        raise ReviewError(f"feedback {feedback_id} is already {item.review_status}")
    if not item.question:
        raise ReviewError("the original query has no question; it cannot become a case or an example")

    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    if item.verdict == "correct":
        if not item.sql:
            raise ReviewError("nothing to promote: the answer has no SQL")
        _require_safe(validator, item.sql, "the answer's SQL")
        record = {"feedback_id": item.id, "question": item.question, "sql": item.sql, "approved_at": stamp}
        target = out_dir / CANDIDATE_EXAMPLES
    else:
        if item.corrected_sql:
            _require_safe(validator, item.corrected_sql, "the suggested correction")
        record = {"feedback_id": item.id, "question": item.question, "wrong_sql": item.sql,
                  "expected_sql": item.corrected_sql,
                  # No correction supplied: a human must write the expected SQL before this is a usable eval case.
                  "needs_expected_sql": not item.corrected_sql, "note": item.note, "approved_at": stamp}
        target = out_dir / EVAL_CASES
    _append(target, record)
    store.set_review(feedback_id, "approved")
    return str(target)


def reject(store: HistoryStore, feedback_id: int) -> None:
    if not store.set_review(feedback_id, "rejected"):
        raise ReviewError(f"feedback {feedback_id} not found")


def describe(item: FeedbackItem) -> str:
    lines = [f"#{item.id} [{item.review_status}] {item.verdict.upper()} on query {item.query_id}: {item.question or '(no question)'}",
             f"    answer SQL : {item.sql}"]
    if item.corrected_sql:
        lines.append(f"    suggested  : {item.corrected_sql}")
    if item.note:
        lines.append(f"    note       : {item.note}")
    return "\n".join(lines)
