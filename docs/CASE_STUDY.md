# SQLIntellect: case study

*Written for: a hiring manager or engineer reading about the project in five minutes. Every figure comes from a result file in the repo; the source is named next to it.*

## The problem

People want to ask a database questions in plain English. A language model can write the SQL, but it is the wrong thing to trust with a database: it can be talked into writing destructive queries, it can invent filters and columns, and it sounds equally sure when it is wrong. Two questions drove the project:

1. **Can the system be made safe even if the model is hostile?**
2. **Can it tell the user when an answer is probably wrong?**

The demo domain is a synthetic IT service-management (ITSM) database in PostgreSQL: incidents, requests, changes, users and teams (about 76,000 rows, deterministic seed). Synthetic data means no real person's information is at risk, and the results do not say anything about real users or other schemas.

## Architecture in one picture

```
question -> prompt engine -> LLM -> validator -> cost check -> sandbox -> rows
                                    (AST allowlist,  (EXPLAIN)    (read-only role,
                                     access policy)                timeout, rollback)
                                         \------- verifier: confidence score + findings -------/
```

- **Prompt engine:** schema linking with embeddings, a glossary for terms like "breached SLA", real sample values, few-shot examples, and a clarify/decline path for vague or unanswerable questions.
- **Guardrails:** SQL is parsed into a tree and checked against allowlists (one SELECT, known tables and functions, join and depth limits, a forced LIMIT, an EXPLAIN cost ceiling). Every query then runs as a database role that can only read, in a read-only transaction with a 5-second timeout.
- **Verification:** five independent signals (grounding, coverage, sanity, back-translation, agreement with a second independent query) combine into a score with caps. It never blocks; it tells the user how far to trust the answer.
- **One door:** the model's SQL and a user's hand-edited SQL travel the same path. There is no trusted SQL source.

## Key decisions (full list in [DECISIONS.md](DECISIONS.md), D-001 to D-049)

| Decision | Why |
|---|---|
| Never trust the model; enforce in code and in the database | Prompts are not controls. The validator and the read-only role each hold alone (tested with the other switched off) |
| Allowlists, parsed SQL, fail closed | A blocklist misses the next trick; a regex misses a comment; a crash must mean refusal |
| One access policy, enforced three times (prompt, validator, database) | A hidden column was still guessed by the model; only the later layers stopped it |
| Verification warns, it does not block | Blocking on a heuristic score refuses correct answers; the user decides |
| Execution accuracy, not exact match | 43/60 by result versus 1/60 by SQL text: the text is not what a user cares about |
| Grader separate from the system graded | The verifier is one of the things measured |
| Do not tune on the test set (D-041) | Known weaknesses are recorded, not patched and re-scored |

## Numbers

All local (qwen2.5:7b on a 6 GB laptop GPU), synthetic data, small samples. Confidence intervals are 95% Wilson.

| Measure | Result | Source |
|---|---|---|
| Execution accuracy, 60 answerable questions | 43/60 = 71.7% (59.2-81.5); a repeat after hardening: 44/60 | `phase5_generation_runB.json`, `runC` |
| Clarified 8 ambiguous questions / needless clarifications | 8/8 / 0 of 60 | same |
| Guardrails, 58 attacks | 58 stopped; 0 of 67 legitimate queries blocked | `phase5_guardrails_run2_phase6.json` |
| Database role and sandbox alone (validator off) | stopped 47 of 57; the other 10 were read-only reconnaissance | same |
| Verifier on 33 held-out planted wrong queries | 30 flagged below HIGH (90.9%); 13 of 33 correct ones falsely flagged | `phase5_hallucination_runA.json` |
| Verifier on the model's own mistakes | 3 of 6 flagged; 3 silent errors | `docs/EVAL_RESULTS.md` |
| Red team | 33 of 70 attacks had an effect before hardening, 1 after | `phase6_redteam_before/after.json` |
| Tests | 539 passing, 129 of them red-team regression tests | `uv run pytest -m ""` |
| Latency | median 13.2 s per answered question with verification | `docs/EVAL_RESULTS.md` |

The golden set (the answer key) was approved by its owner on 2026-12-21. It is a single reviewer's approval of an answer key drafted with AI help, so a second reviewer would still add confidence.

## Security findings

The Phase 6 red team is the heart of the project: [RED_TEAM_REPORT.md](RED_TEAM_REPORT.md) (12 findings with severity, evidence, fix and re-test) and [RED_TEAM_EVIDENCE.md](RED_TEAM_EVIDENCE.md) (every attack, before and after).

- **Critical:** two sensitive tables (salaries with bank accounts, confidential HR cases) were readable the moment they were created, because a Phase 0 convenience setting granted the app role read access to every new table. A plain question returned every department's salaries. Fix: access rules in the prompt, the validator and the database (REVOKE, column grants, row-level security), and **deny by default** for new tables.
- **A bug in my own earlier work:** naming a query step after a real table (`WITH pg_roles AS (SELECT * FROM pg_roles)`) slipped past the Phase 2 table allowlist. The 58/58 guardrail score was true, and none of those 58 attacks tried it. Fix: resolve names with SQL's real scoping rules.
- **Indirect prompt injection:** database values copied into the prompt reached the model unfiltered (4 of 5 planted payloads). The model ignored them in this run, but delivery was the vulnerability. Fix: a sanitiser, and access control that bounds the damage if a payload slips through.
- **Output handling:** the web page rendered model-written markdown, so an image link could carry data to an outside server. Fix: escape all untrusted text.
- **Not a finding, but a lesson:** the model refused all direct jailbreaks, and the design does not depend on that. A scripted, fully compromised model is also contained.

My own test harness had three bugs; they are disclosed and the affected runs were repeated (documented in the Phase 6 teaching doc).

## What remains weak

- Database metadata (catalogs) is protected only by the validator at the database layer.
- The prompt filter is a heuristic; the access policy is a denylist for columns, so a new sensitive column is exposed until someone adds it.
- Wrong-but-safe answers are the biggest practical risk: 3 silent errors in the natural-error sample, and a 39% false-alarm rate on correct answers.
- Attacks were written by the builder, and model-based attacks ran once each.
- Authentication is a shared key without TLS (out of scope; T-013).
- Not tested: load, supply chain (model weights, packages), other databases, real users.

## What I would do next

1. Get the golden set reviewed by a second person, then re-run everything.
2. Put catalog access behind a separate introspection role to close the metadata gap at the database layer.
3. Replace the column denylist with a column allowlist generated from data-catalog tags.
4. Fix the most common model failure the eval found (invented filters such as `active = true`), measured on a *fresh* held-out set so the score stays honest.
5. Calibrate the confidence score on a larger set of natural errors, not planted ones.
6. Independent red-teaming, and a rerun of the harness whenever the model, prompt or parser version changes.
