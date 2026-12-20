"""Ask a question end to end: prompt -> LLM -> guardrails -> cost -> sandbox -> rows -> confidence.

Usage:
  uv run python scripts/ask.py "How many open incidents does each team have?"
  uv run python scripts/ask.py --sql "SELECT count(*) FROM incidents"     # skip the LLM, test guardrails
  uv run python scripts/ask.py --no-verify "..."                          # Phase 2 behaviour (fast)
  uv run python scripts/ask.py --verify-model llama3.1:8b "..."           # second model for agreement
"""

import argparse
import logging
import time

from sqlintellect.db import readonly_engine
from sqlintellect.llm import make_client
from sqlintellect.pipeline import QueryService
from sqlintellect.verification.models import ConfidenceReport
from sqlintellect.verification.verifier import VerifyConfig


def print_confidence(c: ConfidenceReport) -> None:
    score = "n/a" if c.score is None else f"{c.score:.2f}"
    print(f"CONFIDENCE   : {score}  [{c.band.upper()}]   (weighted mean {c.weighted_mean}, "
          f"model's self-report {c.model_self_confidence})")
    if c.capped_by:
        print(f"  capped by  : {', '.join(c.capped_by)}")
    for s in c.signals:
        val = "  n/a" if s.score is None else f"{s.score:5.2f}"
        print(f"  {s.name:<17}{val}  w={s.weight:<5} {s.elapsed_ms:>8.0f} ms  {s.summary}")
        for f in s.findings:
            print(f"      - [{f.severity}] {f.code}: {f.message}")
        if s.name == "back_translation" and s.evidence:
            print(f"      back-translated: {s.evidence.get('back_translated_question')!r} "
                  f"(embedding similarity {s.evidence.get('embedding_similarity')})")
        if s.name == "agreement" and s.evidence.get("alternative_sql"):
            print(f"      alternative SQL ({s.evidence.get('alternative_model')}): {s.evidence['alternative_sql']}")

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question", nargs="?")
    ap.add_argument("--sql")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--verify-model", default=None)
    args = ap.parse_args()
    logging.disable(logging.WARNING)

    from sqlintellect.config import get_settings
    vm = args.verify_model or get_settings().verify_llm_model or None
    svc = QueryService(make_client(), readonly_engine(), verify=VerifyConfig(enabled=not args.no_verify),
                       verify_llm=make_client(model=vm) if vm else None)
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
    if r.confidence:
        print_confidence(r.confidence)
    if r.error:
        print(f"error        : {r.error}")
