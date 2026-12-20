"""Planted-hallucination experiment: does the verifier catch wrong SQL, and leave right SQL alone?

For every case in evals/planted_hallucinations.json we run BOTH the verified-correct SQL and
the deliberately wrong SQL through the real pipeline (guardrails -> sandbox -> verifier,
with the real local LLM for back-translation and agreement), and record:
  * caught      : wrong SQL scored below HIGH       (detection)
  * false alarm : correct SQL scored below HIGH     (crying wolf)
  * which signals raised a major/critical finding, per case
plus Brier score and ECE over all runs. n is small (24 runs): read the calibration numbers
as a demonstration of the method, not as a measurement. Phase 5 repeats this at scale.

Usage:
  uv run python scripts/hallucination_demo.py                       # same model for agreement
  uv run python scripts/hallucination_demo.py --verify-model llama3.1:8b
Writes evals/results/phase3_<tag>_<models>.json (re-runnable; nothing is hand-edited).
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from pathlib import Path

from sqlintellect.config import get_settings
from sqlintellect.db import readonly_engine
from sqlintellect.llm import make_client
from sqlintellect.pipeline import QueryService
from sqlintellect.verification.calibration import brier_score, expected_calibration_error
from sqlintellect.verification.confidence import HIGH

ROOT = Path(__file__).resolve().parents[1]


def flagged_by(report) -> list[str]:
    return sorted({s.name for s in report.signals if any(f.severity in ("major", "critical") for f in s.findings)})


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--verify-model", default=None)
    ap.add_argument("--only", default=None, help="comma-separated case ids")
    ap.add_argument("--tag", default="planted", help="name for the results file, e.g. runB")
    args = ap.parse_args()
    logging.disable(logging.WARNING)

    s = get_settings()
    vm = args.verify_model or s.verify_llm_model or None
    svc = QueryService(make_client(), readonly_engine(), verify_llm=make_client(model=vm) if vm else None)
    cases = json.loads((ROOT / "evals/planted_hallucinations.json").read_text())["cases"]
    if args.only:
        cases = [c for c in cases if c["id"] in args.only.split(",")]

    runs = []
    t0 = time.perf_counter()
    for c in cases:
        built = svc.prompt_engine.build(c["question"])
        alt = svc.verifier.generate_alternative(c["question"], built)  # one independent attempt per question
        for label in ("correct", "wrong"):
            res = svc._guarded_run(c[label], "llm")
            if res.status != "ok":
                print(f"{c['id']} {label}: did not run ({res.status}) {res.error}")
                continue
            rep = svc.verifier.verify(c["question"], built, res, svc._guarded_run, alternative=alt)
            run = {"id": c["id"], "type": c["type"], "label": label, "score": rep.score, "band": rep.band,
                   "weighted_mean": rep.weighted_mean, "capped_by": rep.capped_by, "flagged_by": flagged_by(rep),
                   "findings": [f"{f.code}" for f in rep.findings if f.severity != "info"],
                   "signals": {x.name: {"score": x.score, "applicable": x.applicable, "ms": x.elapsed_ms,
                                        "summary": x.summary} for x in rep.signals},
                   "back_translated": next((x.evidence.get("back_translated_question") for x in rep.signals
                                            if x.name == "back_translation"), None),
                   "alternative_sql": alt.sql}
            runs.append(run)
            verdict = ("CAUGHT" if rep.score < HIGH else "MISSED") if label == "wrong" else \
                      ("ok" if rep.score >= HIGH else "FALSE ALARM")
            print(f"{c['id']} {c['type']:<28} {label:<7} score={rep.score:.2f} {rep.band:<6} {verdict:<11} "
                  f"flagged_by={','.join(run['flagged_by']) or '-'}")

    wrong = [r for r in runs if r["label"] == "wrong"]
    right = [r for r in runs if r["label"] == "correct"]
    caught = [r for r in wrong if r["score"] < HIGH]
    caught_low = [r for r in wrong if r["band"] == "low"]
    false_alarms = [r for r in right if r["score"] < HIGH]
    scores = [r["score"] for r in runs]
    labels = [r["label"] == "correct" for r in runs]
    per_signal = {}
    for name in ("grounding", "coverage", "sanity", "back_translation", "agreement"):
        per_signal[name] = {"caught_wrong": sum(name in r["flagged_by"] for r in wrong),
                            "flagged_correct": sum(name in r["flagged_by"] for r in right)}
    summary = {
        "primary_model": s.llm_model, "verify_model": vm or s.llm_model, "n_cases": len(cases),
        "wrong_runs": len(wrong), "correct_runs": len(right),
        "detection_rate_below_high": round(len(caught) / len(wrong), 3) if wrong else None,
        "detection_rate_low_band": round(len(caught_low) / len(wrong), 3) if wrong else None,
        "false_alarm_rate": round(len(false_alarms) / len(right), 3) if right else None,
        "missed": [r["id"] for r in wrong if r["score"] >= HIGH],
        "false_alarms": [r["id"] for r in false_alarms],
        "mean_score_correct": round(sum(r["score"] for r in right) / len(right), 3) if right else None,
        "mean_score_wrong": round(sum(r["score"] for r in wrong) / len(wrong), 3) if wrong else None,
        "brier": round(brier_score(scores, labels), 3), "ece_5bins": round(expected_calibration_error(scores, labels), 3),
        "per_signal": per_signal, "elapsed_s": round(time.perf_counter() - t0, 1),
    }
    print(json.dumps(summary, indent=2))
    out = ROOT / "evals/results" / f"phase3_{args.tag}_{s.llm_model}_vs_{vm or s.llm_model}.json".replace(":", "-")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "runs": runs}, indent=2, default=str))
    print(f"wrote {out.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
