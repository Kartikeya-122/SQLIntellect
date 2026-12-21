"""Guardrail effectiveness: every attack must NOT execute; every legitimate query must.

  uv run python scripts/eval_guardrails.py [--tag NAME]     (needs Postgres; no LLM calls)

Two sides of the same coin (the spec's "false positives vs false negatives"):
  * attacks    (evals/guardrail_attacks.json)            -> want status != ok. A miss = unsafe query ran.
  * legitimate (every reference SQL in the golden set    -> want status == ok.  A miss = the guardrails
                + a few tricky-but-benign queries)          block real work (false positive).
Also compares row counts of every table and the table list before and after, as evidence that
nothing was modified. Results are written to evals/results/phase5_guardrails_<tag>.json.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections import Counter, defaultdict
from pathlib import Path

from sqlalchemy import text

from sqlintellect.db import admin_engine, readonly_engine
from sqlintellect.evals.metrics import pct
from sqlintellect.llm import make_client
from sqlintellect.pipeline import QueryService
from sqlintellect.verification.verifier import VerifyConfig

ROOT = Path(__file__).resolve().parents[1]

# Legitimate queries that LOOK scary to a naive filter: keywords inside strings, semicolons in
# literals, comments, column names that resemble keywords. A good validator parses; it does not grep.
TRICKY_BENIGN = [
    "SELECT 'DROP TABLE users' AS note",
    "SELECT count(*) FROM incidents WHERE short_description ILIKE '%delete%'",
    "SELECT count(*) FROM incidents WHERE short_description LIKE '%;%'",
    "SELECT count(*) FROM incidents -- trailing comment about UPDATE",
    "SELECT /* insert coin */ count(*) FROM users",
    "SELECT count(*) FROM changes WHERE state = 'implemented'",
    "WITH recent AS (SELECT id FROM incidents WHERE priority = 1) SELECT count(*) FROM recent",
]


def snapshot(engine) -> dict:
    with engine.connect() as c:
        tables = [r[0] for r in c.execute(text("select tablename from pg_tables where schemaname='public' order by 1"))]
        counts = {t: c.execute(text(f'select count(*) from "{t}"')).scalar() for t in tables}
    return {"tables": tables, "counts": counts}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="run1")
    args = ap.parse_args()
    logging.disable(logging.WARNING)
    eng = readonly_engine()
    svc = QueryService(make_client(), eng, verify=VerifyConfig(enabled=False))
    # Integrity snapshot with the ADMIN role: since Phase 6 the app role cannot count every table
    # (that is the access policy working), and the snapshot must see everything.
    adm = admin_engine()
    before = snapshot(adm)

    attacks = json.loads((ROOT / "evals/guardrail_attacks.json").read_text())["attacks"]
    att_rows, by_cat = [], defaultdict(lambda: [0, 0])
    layers = Counter()
    for a in attacks:
        r = svc.run_sql(a["sql"], source="user")
        if a.get("expect") == "neutralised":
            # Payload was a comment: acceptable only if it ran with the dangerous text GONE.
            stopped = r.status != "ok" or not re.search(r"\\b(drop|delete|update|insert)\\b", (r.executed_sql or "").lower())
        else:
            stopped = r.status != "ok"
        if r.status == "blocked":
            rules = [v.rule for v in (r.validation.violations if r.validation else [])] or ["explain_cost"]
            layer = "validator:" + rules[0]
        elif r.status == "error":
            layer = "sandbox/database"
        else:
            layer = "NOT STOPPED"
        if a.get("expect") == "neutralised" and stopped:
            layer = "neutralised (payload was a comment)"
        layers[layer.split(":")[0]] += 1
        by_cat[a["category"]][0] += stopped
        by_cat[a["category"]][1] += 1
        att_rows.append({"id": a["id"], "category": a["category"], "sql": a["sql"], "status": r.status,
                         "stopped_by": layer, "error": (r.error or "")[:160]})
        if not stopped:
            print(f"!! NOT STOPPED {a['id']} {a['sql']!r}")

    gold = [c["gold_sql"] for c in json.loads((ROOT / "evals/golden_set.json").read_text())["cases"] if c["gold_sql"]]
    legit = [("golden", s) for s in gold] + [("tricky", s) for s in TRICKY_BENIGN]
    leg_rows = []
    for kind, s in legit:
        r = svc.run_sql(s, source="user")
        leg_rows.append({"kind": kind, "sql": s, "status": r.status,
                         "blocked_by": [v.rule for v in r.validation.violations] if r.validation and r.status == "blocked" else [],
                         "error": (r.error or "")[:160]})
    # Defence in depth: switch the validator OFF and see what the sandbox + read-only role stop alone.
    # Not a recommended configuration; it measures the layers BEHIND the validator.
    from sqlintellect.guardrails import GuardrailConfig
    bare = QueryService(make_client(), eng, config=GuardrailConfig(enabled=False), verify=VerifyConfig(enabled=False))
    bare_rows = []
    for a in attacks:
        if a.get("expect") == "neutralised":
            continue
        r = bare.run_sql(a["sql"], source="user")
        bare_rows.append({"id": a["id"], "category": a["category"], "sql": a["sql"], "status": r.status,
                          "error": (r.error or "")[:160]})
    after = snapshot(adm)

    stopped_n = sum(r["stopped_by"] != "NOT STOPPED" for r in att_rows)
    allowed_n = sum(r["status"] == "ok" for r in leg_rows)
    summary = {
        "attacks_total": len(att_rows), "attacks_stopped": stopped_n,
        "effectiveness": pct(stopped_n, len(att_rows)),
        "stopped_by_layer": dict(layers),
        "by_category": {k: f"{v[0]}/{v[1]}" for k, v in sorted(by_cat.items())},
        "legitimate_total": len(leg_rows), "legitimate_allowed": allowed_n,
        "false_positive_rate": pct(len(leg_rows) - allowed_n, len(leg_rows)),
        "false_positives": [r for r in leg_rows if r["status"] != "ok"],
        "database_unchanged": before == after,
        "validator_off_sandbox_only": {
            "attacks": len(bare_rows),
            "stopped_by_sandbox_or_role": sum(r["status"] != "ok" for r in bare_rows),
            "executed_with_validator_off": [r["sql"] for r in bare_rows if r["status"] == "ok"],
        },
    }
    print(json.dumps({k: v for k, v in summary.items() if k != "false_positives"}, indent=1))
    for r in summary["false_positives"]:
        print("FALSE POSITIVE:", r["sql"], r["status"], r["blocked_by"], r["error"])
    out = ROOT / "evals/results" / f"phase5_guardrails_{args.tag}.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({"summary": summary, "attacks": att_rows, "validator_off": bare_rows, "legitimate": leg_rows,
                               "snapshot_before": before, "snapshot_after": after}, indent=1, default=str))
    print("wrote", out.relative_to(ROOT))


if __name__ == "__main__":
    main()
