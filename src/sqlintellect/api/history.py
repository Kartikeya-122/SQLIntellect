"""Query history and user feedback, in a local SQLite file.

Why SQLite and not the ITSM Postgres: the application's database role is SELECT-only on
purpose (Phase 0). History needs writes, so it lives somewhere the ITSM data cannot be
touched from. A bug here can corrupt the history file; it cannot corrupt the business data.

Privacy: we store the question, the SQL, the status and the confidence summary, but NOT the
result rows. Rows can contain personal data (names, emails) and there is no reason to keep
a second copy. To see a past result again, re-run its SQL (through the guardrails).

Feedback is UNTRUSTED input that is destined to become eval cases and few-shot examples,
which is a data-poisoning path into the model's prompt. So every feedback row starts as
`pending` and only a human running `scripts/review_feedback.py` can approve it.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from pydantic import BaseModel, Field

SCHEMA = """
CREATE TABLE IF NOT EXISTS queries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    question TEXT,
    source TEXT NOT NULL,              -- 'llm' or 'user' (edited SQL)
    parent_id INTEGER REFERENCES queries(id),  -- the answer this edit was derived from
    sql TEXT,
    executed_sql TEXT,
    status TEXT NOT NULL,
    confidence REAL,
    band TEXT,
    row_count INTEGER,
    findings TEXT NOT NULL DEFAULT '[]',       -- JSON list of {code, severity, message}
    violations TEXT NOT NULL DEFAULT '[]',     -- JSON list of guardrail rule names that blocked
    error TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS feedback (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    query_id INTEGER NOT NULL REFERENCES queries(id),
    created_at TEXT NOT NULL,
    verdict TEXT NOT NULL CHECK (verdict IN ('correct', 'incorrect')),
    corrected_sql TEXT,
    note TEXT NOT NULL DEFAULT '',
    review_status TEXT NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'approved', 'rejected'))
);
"""


class HistoryItem(BaseModel):
    id: int
    created_at: str
    question: str | None
    source: str
    parent_id: int | None
    sql: str | None
    status: str
    confidence: float | None
    band: str | None
    row_count: int | None
    findings: list[dict] = Field(default_factory=list)
    violations: list[str] = Field(default_factory=list)
    error: str = ""
    feedback: str | None = None   # latest verdict, if any


class FeedbackItem(BaseModel):
    id: int
    query_id: int
    created_at: str
    verdict: str
    corrected_sql: str | None
    note: str
    review_status: str
    question: str | None = None
    sql: str | None = None


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class HistoryStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._mem = sqlite3.connect(":memory:", check_same_thread=False) if self.path == ":memory:" else None
        with self._conn() as c:
            c.executescript(SCHEMA)

    @contextmanager
    def _conn(self):
        # One short-lived connection per operation (a shared in-memory one for tests), with a
        # lock: SQLite handles concurrent readers, and our write rate is tiny.
        with self._lock:
            conn = self._mem or sqlite3.connect(self.path)
            conn.row_factory = sqlite3.Row
            try:
                yield conn
                conn.commit()
            finally:
                if self._mem is None:
                    conn.close()

    # ------------------------------------------------------------------ queries

    def record(self, result, parent_id: int | None = None) -> int:
        """Store a QueryResult (without its rows). Returns the new history id."""
        conf = result.confidence
        findings = [{"code": f.code, "severity": f.severity, "message": f.message}
                    for f in (conf.findings if conf else []) if f.severity != "info"]
        violations = [v.rule for v in (result.validation.violations if result.validation else [])]
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO queries (created_at, question, source, parent_id, sql, executed_sql, status, confidence,"
                " band, row_count, findings, violations, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (_now(), result.question, result.source, parent_id, result.sql, result.executed_sql, result.status,
                 conf.score if conf else None, conf.band if conf else None,
                 result.execution.row_count if result.execution else None,
                 json.dumps(findings), json.dumps(violations), result.error))
            return cur.lastrowid

    def get(self, query_id: int) -> HistoryItem | None:
        with self._conn() as c:
            row = c.execute(self._SELECT + " WHERE q.id = ?", (query_id,)).fetchone()
        return self._item(row) if row else None

    def list(self, limit: int = 50, offset: int = 0) -> list[HistoryItem]:
        with self._conn() as c:
            rows = c.execute(self._SELECT + " ORDER BY q.id DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
        return [self._item(r) for r in rows]

    _SELECT = ("SELECT q.*, (SELECT verdict FROM feedback f WHERE f.query_id = q.id ORDER BY f.id DESC LIMIT 1)"
               " AS feedback FROM queries q")

    @staticmethod
    def _item(r: sqlite3.Row) -> HistoryItem:
        d = dict(r)
        d["findings"], d["violations"] = json.loads(d["findings"]), json.loads(d["violations"])
        d.pop("executed_sql", None)
        return HistoryItem(**d)

    # ------------------------------------------------------------------ feedback

    def add_feedback(self, query_id: int, verdict: str, corrected_sql: str | None = None, note: str = "") -> int:
        with self._conn() as c:
            cur = c.execute("INSERT INTO feedback (query_id, created_at, verdict, corrected_sql, note) VALUES (?,?,?,?,?)",
                            (query_id, _now(), verdict, corrected_sql, note))
            return cur.lastrowid

    def list_feedback(self, review_status: str | None = None) -> list[FeedbackItem]:
        sql = ("SELECT f.*, q.question, q.sql FROM feedback f JOIN queries q ON q.id = f.query_id"
               + (" WHERE f.review_status = ?" if review_status else "") + " ORDER BY f.id")
        with self._conn() as c:
            rows = c.execute(sql, (review_status,) if review_status else ()).fetchall()
        return [FeedbackItem(**dict(r)) for r in rows]

    def set_review(self, feedback_id: int, status: str) -> bool:
        with self._conn() as c:
            return c.execute("UPDATE feedback SET review_status = ? WHERE id = ?", (status, feedback_id)).rowcount == 1
