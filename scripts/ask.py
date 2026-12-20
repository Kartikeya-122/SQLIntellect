"""Ask a question end to end: prompt -> LLM -> guardrails -> cost -> sandbox -> rows.

Usage:
  uv run python scripts/ask.py "How many open incidents does each team have?"
  uv run python scripts/ask.py --sql "SELECT count(*) FROM incidents"     # skip the LLM, test guardrails
"""

import argparse
import logging
import time

from sqlintellect.db import readonly_engine
from sqlintellect.llm import make_client
from sqlintellect.pipeline import QueryService

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--sql")
    args = ap.parse_args()
    logging.disable(logging.WARNING)

    svc = QueryService(make_client(), readonly_engine())
    t = time.perf_counter()
    r = svc.run_sql(args.sql) if args.sql else svc.ask(args.question)
    print(f"status       : {r.status}   ({time.perf_counter() - t:.1f}s)")
    if r.clarifying_question:
        print(f"clarify      : {r.clarifying_question}\n  options    : {r.interpretations}")
    if r.sql:
        print(f"proposed SQL : {r.sql}")
    if r.explanation:
        print(f"explanation  : {r.explanation}   (model's self-reported confidence: {r.model_confidence})")
    if r.validation:
        for v in r.validation.results:
            print(f"  [{'ok ' if v.passed else 'BLOCK'}] {v.rule}{': ' + v.reason if v.reason else ''}")
        for n in r.validation.notes:
            print(f"  [note] {n}")
        if r.validation.explain_cost is not None:
            print(f"  explain cost: {r.validation.explain_cost:,.0f}")
    if r.executed_sql:
        print(f"executed SQL : {r.executed_sql}")
    if r.execution:
        print(f"columns      : {r.execution.columns}")
        for row in r.execution.rows[:10]:
            print(f"  {row}")
        print(f"rows         : {r.execution.row_count}{' (truncated)' if r.execution.truncated else ''}, {r.execution.elapsed_ms} ms")
    if r.error:
        print(f"error        : {r.error}")
