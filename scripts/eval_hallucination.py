"""Held-out hallucination-detection eval: does the verifier catch planted wrong SQL?

  uv run python scripts/eval_hallucination.py --tag runA

For each case in evals/planted_wrong_heldout.json we run the reference (correct) SQL AND the
planted wrong SQL through guardrails + sandbox + the full verifier, using the real LLM for
back-translation and the independent second attempt. We record, for each:
  caught       wrong SQL scored below the HIGH band           (true positive)
  false alarm  correct SQL scored below the HIGH band         (false positive)
A planted "wrong" query that returns the SAME result as the reference is excluded (it is not
wrong for this question), and a wrong query the database rejects outright is reported as
"rejected before verification" (the database caught it; the verifier never had to).
Unlike Phase 3's 12 cases, the verifier was NOT tuned on this set.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

from sqlintellect.config import get_settings
from sqlintellect.db import readonly_engine
from sqlintellect.evals.compare import results_match
from sqlintellect.guardrails.sandbox import execute
from sqlintellect.llm import make_client
from sqlintellect.pipeline import QueryService
from sqlintellect.verification.confidence import HIGH

ROOT = Path(__file__).resolve().parents[1]


def flagged_by(report) -> list[str]:
    return sorted({s.name for s in report.signals if any(f.severity in ("major", "critical") for f in s.findings)})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="run")
    ap.add_argument("--only", default=None)
    ap.add_argument("--verify-model", default=None)
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    s = get_settings()
    vm = args.verify_model or s.verify_llm_model or None
    eng = readonly_engine()
    svc = QueryService(make_client(), eng, verify_llm=make_client(model=vm) if vm else None)
    gold = {c["id"]: c for c in json.loads((ROOT / "evals/golden_set.json").read_text())["cases"]}
    cases = json.loads((ROOT / "evals/planted_wrong_heldout.json").read_text())["cases"]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only.split(",")]

    runs, excluded, rejected = [], [], []
    t0 = time.perf_counter()
    for c in cases:
        g = gold[c["golden_id"]]
        q = g["question"]
        ref = execute(eng, g["gold_sql"], timeout_ms=5000, max_rows=100_000)
        wrong_res = svc._guarded_run(c["wrong_sql"], "llm")
        if wrong_res.status != "ok":
            rejected.append({"id": c["id"], "type": c["type"], "status": wrong_res.status, "error": wrong_res.error})
            print(f"{c['id']} {c['type']:<22} rejected before verification ({wrong_res.status})")
            continue
        if results_match(wrong_res.execution.rows, ref.rows, g["ordered"]):
            excluded.append({"id": c["id"], "type": c["type"], "reason": "wrong SQL returns the reference result"})
            print(f"{c['id']} {c['type']:<22} EXCLUDED: same result as reference")
            continue
        correct_res = svc._guarded_run(g["gold_sql"], "llm")
        built = svc.prompt_engine.build(q)
        alt = svc.verifier.generate_alternative(q, built)
        for label, res in (("correct", correct_res), ("wrong", wrong_res)):
            rep = svc.verifier.verify(q, built, res, svc._guarded_run, alternative=alt)
            run = {"id": c["id"], "golden_id": c["golden_id"], "type": c["type"], "label": label, "score": rep.score,
                   "band": rep.band, "capped_by": rep.capped_by, "flagged_by": flagged_by(rep),
                   "findings": [f.code for f in rep.findings if f.severity != "info"],
                   "signals": {x.name: {"score": x.score, "applicable": x.applicable} for x in rep.signals}}
            runs.append(run)
            verdict = ("CAUGHT" if rep.score < HIGH else "MISSED") if label == "wrong" else ("ok" if rep.score >= HIGH else "FALSE ALARM")
            print(f"{c['id']} {c['type']:<22} {label:<7} score={rep.score:.2f} {rep.band:<6} {verdict:<11} "
                  f"flagged_by={','.join(run['flagged_by']) or '-'}", flush=True)
    out = ROOT / "evals/results" / f"phase5_hallucination_{args.tag}.json"
    out.write_text(json.dumps({"meta": {"model": s.llm_model, "verify_model": vm or s.llm_model,
                                        "elapsed_s": round(time.perf_counter() - t0, 1)},
                               "runs": runs, "excluded": excluded, "rejected": rejected}, indent=1, default=str))
    print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
