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

## D-009: Flat `SQLDraft` output schema with a consistency validator
- **Date:** 2026-12-20
- **Decision:** One flat Pydantic model covers answer, clarification and "cannot answer". `reasoning` is the first field. A validator forbids SQL together with a clarification and requires 2+ interpretations.
- **Alternatives:** Raw SQL text; nested optional clarification object; separate response types.
- **Reason:** 7B local models follow flat schemas more reliably; one shape is simpler to validate; left-to-right generation benefits from reasoning first.
- **Consequences:** Phase 2 extends the model (explanation, confidence). `tables_used` is only a claim; Phase 2 will derive the real list from the parsed SQL.

## D-010: Hybrid schema linking (embeddings + glossary + value linking + FK bridging)
- **Date:** 2026-12-20
- **Decision:** Top-3 tables by embedding similarity, plus tables forced by glossary matches and by literal entity values, plus tables on the FK path between selected tables.
- **Alternatives:** Send all tables; embeddings only; keywords only.
- **Reason:** A first run with embeddings only omitted `assignment_groups` for a question naming a team, making correct SQL impossible. Recall matters more than precision.
- **Consequences:** More heuristics to test. Retrieval recall must be measured properly in Phase 5. Questions can pull in extra tables (7 for an unanswerable question).

## D-011: Hand-written semantic layer in a Python module; verified against the live DB by tests
- **Date:** 2026-12-20
- **Decision:** Table/column descriptions, glossary and ambiguous terms live in `semantic_layer.py`. Tests assert that every described column exists and every table has a description.
- **Alternatives:** `COMMENT ON` in the database; a YAML file; letting the model infer meaning.
- **Reason:** Simplest reviewable form. Production would use a data catalog or dbt docs.
- **Consequences:** It must be maintained by hand. Wrong entries produce confidently wrong SQL.

## D-012: Dynamic few-shot with two always-on demonstrations; every example SQL is executed in a test
- **Date:** 2026-12-20
- **Decision:** 3 most similar examples + the clarification demo + the decline demo (5 total). Every example must run and return rows.
- **Reason:** Models only show behaviours they have seen. The execution test caught an example that returned zero rows.
- **Consequences:** Examples must stay out of the Phase 5 golden set to avoid leakage.

## D-013: Relative dates anchored on the data's latest date; `now()` forbidden in the prompt
- **Date:** 2026-12-20
- **Decision:** `data_as_of` is computed at startup (`max(opened_at)`) and stated in the prompt.
- **Reason:** The dataset is frozen; the wall clock would give wrong windows.
- **Consequences:** Phase 3's date-range sanity check should use the same anchor.

## D-014: Explicit Ollama `num_ctx` (8192)
- **Date:** 2026-12-20
- **Decision:** Pass `num_ctx` on every Ollama call, configurable via `LLM_NUM_CTX`.
- **Reason:** Ollama's default window is small and it silently truncates the front of long prompts, which is where the schema sits.
- **Consequences:** Higher VRAM use for the KV cache on a 6 GB GPU. Prompts are currently 1,400-1,900 est. tokens.

## D-015: Project renamed to SQLIntellect
- **Date:** 2026-12-20
- **Decision:** Python package `sqlintellect`, DB roles `sqlintellect_admin`/`sqlintellect_ro`, container `sqlintellect-postgres`. The database volume was recreated and re-seeded.
- **Reason:** The GitHub repository is named SQLIntellect.

## D-016: sqlglot (Postgres dialect) as the SQL parser
- **Date:** 2026-12-20
- **Decision:** Parse with sqlglot; all guardrail rules inspect the AST.
- **Alternatives:** Regex; sqlparse (tokenizer only); libpg_query/pglast (Postgres' own parser).
- **Reason:** Typed AST, SQL regeneration for LIMIT rewriting, pure-Python install.
- **Consequences:** It is lenient and renames functions, so rules use its vocabulary and the database layers back it up. libpg_query would be the production upgrade (T-009).

## D-017: Allowlists for statement types, tables and functions; blocklist kept for clear reasons
- **Date:** 2026-12-20
- **Decision:** SELECT/UNION/INTERSECT/EXCEPT roots only; tables from introspection in `public`; 92 allowlisted functions; named dangerous functions blocked separately.
- **Reason:** Fail closed on the unknown. The blocklist gives specific log reasons and survives the allowlist being disabled.
- **Consequences:** Some legitimate functions (e.g. `md5`) are blocked until added.

## D-018: Execute SQL regenerated from the validated AST, comments stripped
- **Date:** 2026-12-20
- **Decision:** `sql_out = tree.sql(dialect="postgres", comments=False)` with the enforced LIMIT; this is what runs.
- **Reason:** Removes time-of-check/time-of-use gaps and comment tricks.
- **Consequences:** sqlglot rewrites syntax (e.g. `::numeric` → `CAST(... AS DECIMAL)`); a test proves equal results for every verified example.

## D-019: EXPLAIN cost threshold 50,000, calibrated on real queries
- **Date:** 2026-12-20
- **Decision:** Block when the planner's total cost > 50,000.
- **Reason:** `scripts/calibrate_cost.py`: verified queries cost 10-1,501; dangerous ones 1.8M-28.7M.
- **Consequences:** Cost is an estimate (a 28.7M-cost query ran in 330 ms), so the timeout stays. Recalibrate after big data changes.

## D-020: Sandbox executes via prepared statements, per-transaction timeout from code, always rollback
- **Date:** 2026-12-20
- **Decision:** Raw psycopg cursor: `SET TRANSACTION READ ONLY`, `set_config('statement_timeout', ..., true)`, `execute(sql, prepare=True)`, `fetchmany(max+1)`, `rollback()`.
- **Reason:** Testing showed psycopg's default path executed stacked statements; prepared statements make Postgres refuse them. The role-level timeout can be overridden (T-001).
- **Consequences:** Fixes T-001. Stacked-statement defence now exists below the parser.

## D-021: One execution path (`QueryService.run_sql`) for model and user SQL
- **Date:** 2026-12-20
- **Decision:** No trusted SQL source; Phase 4's editable SQL will call the same method.
- **Reason:** Complete mediation; one place to secure and test.

## D-022: The model's confidence is stored as `model_confidence` and labelled unverified
- **Date:** 2026-12-20
- **Decision:** Keep the field but never present it as measured confidence.
- **Reason:** In a recorded run the model reported 0.9 for SQL that added an unrequested filter.
- **Consequences:** Phase 3 builds a verified composite confidence.
