"""Review user feedback. Nothing becomes an eval case or an example until you approve it here.

  uv run python scripts/review_feedback.py list                 # pending items
  uv run python scripts/review_feedback.py list --all
  uv run python scripts/review_feedback.py approve 3            # writes to evals/feedback/*.jsonl
  uv run python scripts/review_feedback.py reject 4
"""

import argparse
from pathlib import Path

from sqlintellect.api.history import HistoryStore
from sqlintellect.api.review import ReviewError, approve, describe, reject
from sqlintellect.config import get_settings
from sqlintellect.db import readonly_engine
from sqlintellect.guardrails import GuardrailConfig, Validator
from sqlintellect.prompting.introspect import introspect

OUT = Path(__file__).resolve().parents[1] / "evals" / "feedback"

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    ls = sub.add_parser("list")
    ls.add_argument("--all", action="store_true")
    for name in ("approve", "reject"):
        sub.add_parser(name).add_argument("id", type=int)
    args = ap.parse_args()

    settings = get_settings()
    store = HistoryStore(settings.history_db_path)
    try:
        if args.cmd == "list":
            items = store.list_feedback(None if args.all else "pending")
            print("\n\n".join(describe(i) for i in items) if items else "nothing to review")
        elif args.cmd == "approve":
            cfg = GuardrailConfig(allowed_tables=set(introspect(readonly_engine(settings)).tables))
            print(f"approved -> {approve(store, args.id, Validator(cfg), OUT)}")
        else:
            reject(store, args.id)
            print("rejected")
    except ReviewError as err:
        raise SystemExit(f"error: {err}")
