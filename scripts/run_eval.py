"""Run the golden set through the real pipeline (real LLM, guardrails, sandbox, verifier).

  uv run python scripts/run_eval.py --tag runA            # all cases, verification ON
  uv run python scripts/run_eval.py --tag runA --resume   # continue an interrupted run
  uv run python scripts/run_eval.py --tag smoke --only G01,G14,A02,U02

This script only RECORDS what the system did. Scoring happens in scripts/eval_report.py, against
the reference SQL, so a corrected golden case never forces a new (slow) model run.
Predictions are saved after every case, so an interrupted run loses nothing.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

from sqlintellect.config import get_settings
from sqlintellect.db import readonly_engine
from sqlintellect.evals.metrics import file_sha256
from sqlintellect.evals.compare import encode_rows
from sqlintellect.llm import make_client
from sqlintellect.pipeline import QueryService

ROOT = Path(__file__).resolve().parents[1]
GOLD = ROOT / "evals/golden_set.json"


def flagged_by(report) -> list[str]:
    return sorted({s.name for s in report.signals if any(f.severity in ("major", "critical") for f in s.findings)})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="run")
    ap.add_argument("--only", default=None)
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--no-verify", action="store_true")
    ap.add_argument("--verify-model", default=None)
    args = ap.parse_args()
    logging.disable(logging.WARNING)

    s = get_settings()
    vm = args.verify_model or s.verify_llm_model or None
    svc = QueryService(make_client(), readonly_engine(), verify_llm=make_client(model=vm) if vm else None)
    cases = json.loads(GOLD.read_text())["cases"]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only.split(",")]

    out = ROOT / "evals/results" / f"phase5_generation_{args.tag}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    doc = {"meta": {"model": s.llm_model, "verify_model": vm or s.llm_model, "verify": not args.no_verify,
                    "golden_sha256": file_sha256(GOLD), "data_seed": 42},
           "records": {}}
    if args.resume and out.exists():
        doc = json.loads(out.read_text())
        print(f"resuming: {len(doc['records'])} done")

    t_all = time.perf_counter()
    for c in cases:
        if c["id"] in doc["records"]:
            continue
        t0 = time.perf_counter()
        r = svc.ask(c["question"], verify=None if not args.no_verify else False) if c["expect"] == "answer" \
            else svc.ask(c["question"], verify=False)
        rec = {"id": c["id"], "status": r.status, "sql": r.sql, "explanation": r.explanation,
               "clarifying_question": r.clarifying_question, "interpretations": r.interpretations,
               "model_confidence": r.model_confidence, "error": r.error,
               "blocked_by": [v.rule for v in r.validation.violations] if r.validation and r.status == "blocked" else [],
               "elapsed_s": round(time.perf_counter() - t0, 1)}
        if r.execution:
            rec.update(pred_columns=r.execution.columns, pred_rows=encode_rows(r.execution.rows[:200]),
                       row_count=r.execution.row_count, truncated=r.execution.truncated)
        if r.confidence:
            rep = r.confidence
            rec.update(score=rep.score, band=rep.band, capped_by=rep.capped_by, flagged_by=flagged_by(rep),
                       findings=[f.code for f in rep.findings if f.severity != "info"],
                       signals={x.name: {"score": x.score, "applicable": x.applicable} for x in rep.signals})
        doc["records"][c["id"]] = rec
        out.write_text(json.dumps(doc, indent=1, default=str))
        print(f"{c['id']:4s} {c['expect']:13s} -> {r.status:13s} {rec['elapsed_s']:5.1f}s "
              f"{('score=%.2f %s' % (rec['score'], rec['band'])) if 'score' in rec else ''}", flush=True)
    doc["meta"]["total_elapsed_s"] = round(time.perf_counter() - t_all, 1)
    out.write_text(json.dumps(doc, indent=1, default=str))
    print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
