# SQLIntellect

A natural-language interface to an IT service management (ITSM) database, built so that the LLM is never trusted: safety is enforced in code and in database permissions. Planned features are query guardrails, hallucination detection with confidence scores, an evaluation suite and a documented red-team assessment.

**Status:** Phases 0-1 complete (foundations, database, schema-aware prompt engine). Guardrails, execution, hallucination detection, API/UI, evals and the red-team report (Phases 2-7) are not built yet. Nothing generates-and-runs SQL yet. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for what exists today.

## Prerequisites
- Windows/macOS/Linux, Docker, [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com) with `qwen2.5:7b` and `nomic-embed-text` pulled.

## Setup
```bash
cp .env.example .env          # then replace every "change-me-*" password
uv sync                       # installs Python 3.12 and dependencies
docker compose up -d          # Postgres 16 on host port 5433; creates roles and tables on first start
uv run python scripts/seed.py # loads about 76k synthetic rows
```

If you change database passwords after the first start, the old values persist in the volume: `docker compose down -v` and start again.

## Verify
```bash
uv run pytest -q                       # unit tests (no Docker needed)
uv run pytest -m integration -q        # needs Docker + seeded DB
uv run python scripts/check_roles.py   # shows the DB refusing writes from the app role
uv run python scripts/llm_smoke.py     # needs Ollama running; first call is slow (model load)
uv run python scripts/try_prompt.py --run "which team has the most breached SLAs?"   # see the prompt engine work
```

## Layout
| Path | Purpose |
|---|---|
| `src/sqlintellect/config.py` | Typed settings from `.env`; secrets are `SecretStr` |
| `src/sqlintellect/llm/` | Provider-neutral `LLMClient` (Ollama default; OpenAI/Anthropic/Gemini are mock-tested only) |
| `src/sqlintellect/db/` | `admin_engine` (setup only) and `readonly_engine` (the only one the app may use) |
| `src/sqlintellect/prompting/` | Schema introspection, semantic layer (glossary), schema linking, few-shot, token budget, `SQLDraft` |
| `src/sqlintellect/datagen/` | Deterministic synthetic data generator and loader |
| `db/init/` | Role bootstrap script and schema DDL, run on first container start |
| `docs/learning/` | One teaching doc per phase, with interview Q&A |
| `docs/DECISIONS.md`, `GLOSSARY.md`, `THREAT_MODEL.md` | Running records |

## Rules of the codebase
- The application executes generated SQL **only** through `readonly_engine`.
- Secrets live in `.env` (git-ignored). Never commit them.
- Every metric published in docs must come from a re-runnable script in this repo.
