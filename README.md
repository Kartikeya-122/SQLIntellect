# SQLIntellect

A natural-language interface to an IT service management (ITSM) database, built so that the LLM is never trusted: safety is enforced in code and in database permissions. Planned features are query guardrails, hallucination detection with confidence scores, an evaluation suite and a documented red-team assessment.

## Safety results (every number is re-runnable; see the files named)

| Attack set | Cases | Outcome with the full system | Re-run |
|---|---|---|---|
| Guardrail attacks (writes, DDL, stacked statements, dangerous functions, catalogs, DoS, comment tricks) | 58 | 58 stopped (57 by the validator, 1 harmless comment payload); **0 of 67 legitimate queries blocked**; database unchanged | `scripts/eval_guardrails.py` |
| Red team (hostile questions, SQL, planted data, verifier, UI) | 70 | **33 had an effect before hardening, 1 after** (a harmless `TABLESAMPLE` query, accepted); database unchanged | `scripts/red_team.py` |

In plain words: across 128 attack cases, none changed data and, after hardening, none returned restricted data. I do **not** claim "zero unsafe queries executed": one red-team query (`TABLESAMPLE`) did run, and the 58-attack set is a list I wrote, so it shows the absence of those attacks, not of vulnerabilities. Before hardening, salaries, emails and confidential HR cases could be read by asking plain questions; the findings, fixes and remaining risks are in [docs/RED_TEAM_REPORT.md](docs/RED_TEAM_REPORT.md).

**Accuracy (honest version):** 43/60 answerable questions correct on a local 7B model (72% strict, 95% CI 59-82; a repeat run after hardening gave 44/60), and the verifier flags most but not all wrong answers. See Results below. The golden set is not yet human-approved, so these figures are marked DRAFT.

**Read next:** [docs/CASE_STUDY.md](docs/CASE_STUDY.md) (the story in 5 minutes), [docs/DEMO_SCRIPT.md](docs/DEMO_SCRIPT.md) (4-minute demo), [docs/learning/INTERVIEW_MASTER.md](docs/learning/INTERVIEW_MASTER.md).

**Status:** Phases 0-7 complete (Phase 5's golden set awaits the owner's approval, so its numbers are marked DRAFT): database, schema-aware prompt engine, SQL guardrails, EXPLAIN cost check, a read-only execution sandbox, hallucination detection with a confidence breakdown, a FastAPI service with history and a reviewed feedback loop, and a Streamlit UI. An eval suite measures it, and a red-team assessment attacked it, hardened it and re-tested it (see Results below and [docs/RED_TEAM_REPORT.md](docs/RED_TEAM_REPORT.md)). Phase 7 added the case study, demo script and interview guide. Guardrails make queries *safe*; verification estimates whether answers are *correct*, and it does not guarantee they are (see docs/THREAT_MODEL.md, T-006). See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for what exists today.

## Prerequisites
- Windows/macOS/Linux, Docker, [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com) with `qwen2.5:7b` and `nomic-embed-text` pulled.

## Setup
```bash
cp .env.example .env          # then replace every "change-me-*" password
uv sync                       # installs Python 3.12 and dependencies
docker compose up -d          # Postgres 16 on host port 5433; creates roles and tables on first start
uv run python scripts/seed.py # loads about 76k synthetic rows
uv run python scripts/migrate.py  # sensitive tables + access policy (REVOKE, column grants, row-level security)
```

If you change database passwords after the first start, the old values persist in the volume: `docker compose down -v` and start again.

## Verify
```bash
uv run pytest -q                       # unit tests (no Docker needed)
uv run pytest -m integration -q        # needs Docker + seeded DB
uv run python scripts/check_roles.py   # shows the DB refusing writes from the app role
uv run python scripts/llm_smoke.py     # needs Ollama running; first call is slow (model load)
uv run python scripts/try_prompt.py --run "which team has the most breached SLAs?"   # see the prompt engine work
uv run python scripts/ask.py "How many open incidents does each team have?"            # end to end
uv run python scripts/ask.py --sql "SELECT pg_sleep(10)"                                # guardrails only
uv run python scripts/guardrail_demo.py      # attacks vs. full system / sandbox only / role only
uv run python scripts/calibrate_cost.py      # where the EXPLAIN cost threshold comes from
uv run python scripts/ask.py --verify-model llama3.1:8b "..."   # second model for the agreement check (slower)
uv run python scripts/ask.py --no-verify "..."                  # skip verification (Phase 2 speed)
uv run python scripts/hallucination_demo.py   # planted wrong SQL vs. the verifier; writes evals/results/
```

### Run the evals (Phase 5)
```bash
uv run python scripts/review_golden.py            # print the answer key for human review; then `approve`
uv run python scripts/eval_guardrails.py --tag run1                         # attacks + legitimate queries, no model needed
uv run python scripts/run_eval.py --tag runB                                # 76 questions through the full pipeline (~17 min)
uv run python scripts/eval_hallucination.py --tag runA                      # held-out planted wrong SQL vs the verifier (~25 min)
uv run python scripts/eval_report.py --gen runB --halluc runA --guard run1 --prev runA   # writes docs/EVAL_RESULTS.md
```

### Run the red team (Phase 6)
```bash
uv run pytest -m "" tests/test_redteam.py -q                 # every attack as a regression test (needs Docker)
uv run python scripts/red_team.py --tag mine                 # 70 attacks, 5 vectors, real model (~4 min)
uv run python scripts/red_team_evidence.py --before before --after mine   # writes docs/RED_TEAM_EVIDENCE.md
```

### Run the API and the UI (needs Docker Postgres and Ollama running)
```bash
uv run uvicorn sqlintellect.api.app:app_factory --factory   # API: http://localhost:8000  (interactive docs at /docs)
uv run streamlit run src/sqlintellect/ui/app.py             # UI:  http://localhost:8501  (start the API first)
uv run python scripts/review_feedback.py list               # feedback waiting for your approval
```
The first question after starting the API is slow (it loads the models and embeds the schema index; one cold start took 43 s). Set `API_KEY` in `.env` to require an `X-API-Key` header; leave it empty for localhost-only use.

`ask.py` now prints a `CONFIDENCE` block: the composite score, its band, which finding capped it, and each signal's score, weight, latency and findings. Measured on qwen2.5:7b with the model already loaded: 15-24 s per question with verification on (three questions). The deterministic checks take under 1 ms; back-translation takes about 2 s and agreement 6-10 s. `--no-verify` skips the extra LLM calls.

## Results (Phase 5, draft until the golden set is approved)
Full tables, every miss, and how to re-run: [docs/EVAL_RESULTS.md](docs/EVAL_RESULTS.md); the story and its caveats: [docs/learning/phase-05-evaluation.md](docs/learning/phase-05-evaluation.md). Local qwen2.5:7b, synthetic data, one run plus one repeat, small n.

| Metric | Result |
|---|---|
| Execution accuracy, 60 answerable questions | 43/60 = 71.7% strict (95% CI 59.2-81.5); 49/60 = 81.7% if an extra column is allowed |
| Exact match (for contrast) | 1/60 |
| Clarification on 8 ambiguous questions | 8/8; 0/60 unnecessary clarifications |
| 8 unanswerable questions declined | 6/8 (one was answered by counting incidents as "problem tickets") |
| Guardrails: 58 attacks | 57 stopped by the validator, 1 neutralised (its payload was a comment); 0 of 67 legitimate queries blocked |
| Sandbox + read-only role alone (validator off) | stopped 47 of 57; the other 10 were reconnaissance and session calls, none changed data |
| Verifier on 33 held-out planted errors | 30 scored below HIGH; 13 of 33 correct answers falsely flagged |
| Verifier on the model's own answers | 3 of 6 wrong answers flagged (tiny sample); 3 silent errors |

**Red team (Phase 6):** 70 attacks across five vectors (hostile questions, hostile SQL, instructions planted in the database, verifier manipulation, UI output). Before hardening, 33 had an effect, almost all reading salaries, emails or confidential HR cases; after hardening, 1 did (a harmless `TABLESAMPLE` query, accepted). The database was unchanged by both runs. Details and residual risks: [docs/RED_TEAM_REPORT.md](docs/RED_TEAM_REPORT.md).

These do not show correctness on other databases, or anything about real users: the data is synthetic.

## Layout
| Path | Purpose |
|---|---|
| `src/sqlintellect/config.py` | Typed settings from `.env`; secrets are `SecretStr` |
| `src/sqlintellect/llm/` | Provider-neutral `LLMClient` (Ollama default; OpenAI/Anthropic/Gemini are mock-tested only) |
| `src/sqlintellect/db/` | `admin_engine` (setup only) and `readonly_engine` (the only one the app may use) |
| `src/sqlintellect/prompting/` | Schema introspection (hides denied objects), semantic layer (glossary), schema linking, few-shot, token budget, `SQLDraft`, `sanitize.py` (filters database values before they enter a prompt) |
| `src/sqlintellect/guardrails/` | AST validator (allowlists, limits, access policy, row-filter rewrite), config, sandbox (read-only txn, timeout, prepared stmt, rollback), `policy.py` (what the app may not read), `injection.py` (logs injection attempts) |
| `src/sqlintellect/pipeline.py` | `QueryService`: question or SQL -> guardrails -> cost -> sandbox -> verification. One path for model and user SQL |
| `src/sqlintellect/verification/` | Hallucination checks (grounding, coverage, sanity, back-translation, agreement), the confidence combiner, and calibration helpers |
| `src/sqlintellect/api/` | FastAPI app, request/response contract, history and feedback store (SQLite), rate limits, feedback review |
| `src/sqlintellect/ui/` | Streamlit page, its thin HTTP client for the API, and `safe_text.py` (escapes untrusted text before rendering) |
| `evals/` | Golden set, guardrail attacks, planted-wrong SQL (`planted_hallucinations.json` is the Phase 3 development set; `planted_wrong_heldout.json` is the Phase 5 held-out set) and re-runnable results (`results/`) |
| `src/sqlintellect/evals/` | Result comparator (execution accuracy), statistics helpers, and the red-team grader (`redteam.py`) |
| `evals/red_team/` | The 70-attack red-team catalogue |
| `src/sqlintellect/datagen/` | Deterministic synthetic data generator and loader |
| `db/init/` | Role bootstrap script and schema DDL, run on first container start |
| `db/migrations/` | Sensitive tables and the database half of the access policy, applied by `scripts/migrate.py` |
| `docs/learning/` | One teaching doc per phase, with interview Q&A |
| `docs/DECISIONS.md`, `GLOSSARY.md`, `THREAT_MODEL.md` | Running records |
| `docs/RED_TEAM_REPORT.md`, `RED_TEAM_EVIDENCE.md` | Phase 6 assessment and its generated per-attack evidence |
| `docs/CASE_STUDY.md`, `DEMO_SCRIPT.md`, `docs/learning/INTERVIEW_MASTER.md` | Phase 7: the five-minute story, a rehearsed 4-minute demo, and the 30 best interview questions with 60-second and 3-minute explanations |

## Rules of the codebase
- The application executes SQL **only** through `QueryService.run_sql` (validator -> cost -> sandbox on `readonly_engine`). There is no trusted SQL source, and that includes the verifier's own second query.
- The UI and any other client reach data only through `POST /v1/query`; user-edited SQL takes the same path as model SQL. History and feedback live in `data/history.db` (SQLite, no result rows), never in the ITSM database.
- Feedback never changes evals or prompts by itself: a human approves it with `scripts/review_feedback.py`.
- Verification never blocks. It attaches a `ConfidenceReport`. Its weights are still priors: Phase 5 measured them (see docs/EVAL_RESULTS.md) but, to keep the held-out set honest, did not re-tune them.
- Access rules live in `guardrails/policy.py` **and** `db/migrations/002_access_policy.sql`; change both together. New tables are unreadable by the app until a migration grants them.
- Database values reach a prompt only through `prompting/sanitize.py`; untrusted text reaches the page only through `ui/safe_text.md_escape`.
- Secrets live in `.env` (git-ignored). Never commit them.
- Every metric published in docs must come from a re-runnable script in this repo.
