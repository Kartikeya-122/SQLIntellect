# Decision log

One entry per decision. Newest last.

## D-001: Local models (Ollama) as the default LLM provider
- **Date:** 2026-12-20
- **Decision:** Default provider is Ollama with `qwen2.5:7b`; `llama3.1:8b` is the planned second model for independent-query agreement (Phase 3). `nomic-embed-text` for embeddings.
- **Alternatives:** Hosted APIs (no keys available); `sentence-transformers` for embeddings.
- **Reason:** Only local models are available, and they cost nothing during development. Ollama's structured output (JSON-schema-constrained decoding) fits our needs.
- **Consequences:** Slower (the first call took 82 s cold) and weaker SQL than frontier models, so eval numbers will be for local models and labelled as such. Hosted adapters exist but are mock-tested only.

## D-002: Python 3.12 pinned, managed with `uv`
- **Date:** 2026-12-20
- **Decision:** `requires-python = ">=3.12,<3.13"`, `uv.lock` committed.
- **Alternatives:** The system Python 3.14; Poetry; pip.
- **Reason:** The user asked for 3.12; ML-adjacent libraries lag behind the newest Python.
- **Consequences:** Contributors need `uv`. Docker images later should use `python:3.12`.

## D-003: Own thin LLM interface over `httpx`, no vendor SDKs
- **Date:** 2026-12-20
- **Decision:** `LLMClient` ABC with `generate_structured` and `embed`; four adapters over raw HTTP.
- **Alternatives:** LangChain, LiteLLM, vendor SDKs.
- **Reason:** Fewer dependencies, visible mechanics for learning, trivial to mock.
- **Consequences:** We maintain four small adapters; three are untested against real services.

## D-004: Two database roles; the app only ever uses the SELECT-only role
- **Date:** 2026-12-20
- **Decision:** `sqlintellect_admin` (owner, setup only) and `sqlintellect_ro` (`SELECT` only, read-only default, 5 s timeout).
- **Alternatives:** One role for everything; a role with read-only transaction default but broader grants.
- **Reason:** Least privilege and defence in depth. The LLM is never trusted.
- **Consequences:** Tested that privileges alone block writes even with the read-only flag switched off. **Found:** the role can override its own `statement_timeout` with `SET`, so Phase 2 must enforce timeouts in code and reject `SET` (see THREAT_MODEL.md).

## D-005: Postgres on host port 5433, Postgres 16
- **Date:** 2026-12-20
- **Decision:** Map container 5432 to host 5433.
- **Alternatives:** 5432.
- **Reason:** Avoid a clash with any Postgres already on the machine.
- **Consequences:** `POSTGRES_PORT` in `.env` must match.

## D-006: Ollama runs on the host, not in Docker
- **Date:** 2026-12-20
- **Decision:** Containers reach it via `host.docker.internal:11434` (from Phase 4).
- **Reason:** Direct GPU access on Windows.
- **Consequences:** `docker compose up` alone is not enough; Ollama must be running.

## D-007: Synthetic data contains deliberate mess
- **Date:** 2026-12-20
- **Decision:** About 55% of incidents have no CI; 2% of departments are uppercase; some NULL locations, managers and groups.
- **Reason:** Creates realistic traps (silent row loss on INNER JOIN, case-sensitive filters) for hallucination detection and evals.
- **Consequences:** Expected answers to eval questions must account for it.

## D-008: Repo-local git identity, single author, no co-author trailers
- **Date:** 2026-12-20
- **Decision:** `user.name=Kartikeya-122` and the user's email set in the repo's local config. No `Co-Authored-By` lines.
- **Reason:** The user asked for the GitHub username as the only author.
- **Consequences:** The user's email appears in public commit metadata once pushed; they were told how to use a GitHub no-reply address instead.
