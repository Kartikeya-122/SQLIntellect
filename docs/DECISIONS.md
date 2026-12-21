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

## D-023: Verification is a separate stage that never blocks
- **Date:** 2026-12-20
- **Decision:** After a query executes, `Verifier` attaches a `ConfidenceReport` to the result. It does not block or rewrite anything.
- **Reason:** Guardrails answer "is it safe?"; that is a hard yes/no. Verification answers "is it right?", which is a probability. A suspicious answer is still useful when shown with a warning, and blocking on a noisy signal would teach users to ignore the system.
- **Consequences:** The UI (Phase 4) must show the band and the findings prominently. Phase 5 measures whether the bands mean what they say.

## D-024: Deterministic checks first; LLM checks second
- **Date:** 2026-12-20
- **Decision:** Grounding, coverage and sanity read the parse tree and the result rows (milliseconds, no model). Back-translation and agreement use the LLM.
- **Reason:** Deterministic checks are free, repeatable, unit-testable and cannot themselves hallucinate. LLM checks catch meaning-level errors the parser can't see, but they are slow and noisy.
- **Consequences:** Each deterministic rule is written for a hallucination type we have seen, with a test that it fires and a test that the correct version does not.

## D-025: Back-translation is blind, with a separate judge; embedding similarity is recorded, not scored
- **Date:** 2026-12-20
- **Decision:** The describer sees the SQL, the schema of its tables, and structure parsed from the SQL, but never the user's question. A second call judges the two questions. Cosine similarity of their embeddings is kept as evidence only.
- **Reason:** A describer that sees the question anchors on it ("yes, this answers it"). In a recorded run, a question with an invented one-month window had cosine similarity 0.924 to the original: embeddings measure topic, not filters.
- **Consequences:** Two LLM calls per answer. The describer still makes mistakes (it once read `state IN (...)` as "per state"), so the parsed structure is passed in to anchor it to facts. A judge verdict of "partial" was downgraded from major to minor after it fired on 5 of 12 correct queries in the planted run (D-031).

## D-026: Agreement compares result sets; the second attempt is as independent as we can afford
- **Date:** 2026-12-20
- **Decision:** The second attempt uses a different system prompt and no worked SQL examples, and optionally a different model (`VERIFY_LLM_MODEL`). Its SQL runs through the same guardrails and sandbox. Results are compared tolerantly (column names, order, extra columns, float rounding ignored; values not).
- **Reason:** Many SQL texts are correct; the answer is what matters. Shared prompt and model means shared blind spots: in a recorded run, qwen2.5:7b added the same unrequested month window in both attempts, while llama3.1:8b did not.
- **Consequences:** The default is the same model, because a model swap on our 6 GB GPU cost about 68 s for one check. Both configurations are measured in the Phase 3 doc. Identical SQL text scores 0.9 rather than 1.0, because agreement without independence is weaker evidence.

## D-027: Composite score = weighted mean of applicable signals, bounded by caps
- **Date:** 2026-12-20
- **Decision:** Weights (agreement 0.30, back-translation 0.25, grounding 0.20, coverage 0.15, sanity 0.10) are renormalised over the checks that could run. Each serious finding caps the composite. Two or more independent signals with major findings cap it at 0.45. If the checks that ran carry less than half of the total weight, the score cannot reach "high". The model's own confidence is shown but has weight 0.
- **Reason:** An average lets four clean signals outvote a proof that the answer is wrong (`state = 'open'` matches no row). Not-applicable checks must not count as passes. The model's self-report was 0.9 on wrong SQL.
- **Consequences:** The weights and caps are priors, not calibrated values. Phase 5 measures calibration (ECE, Brier, reliability bins in `verification/calibration.py`) and adjusts them.

## D-028: System prompt rule "filter by date only when the question names a period"
- **Date:** 2026-12-20
- **Decision:** Added to `SYSTEM_PROMPT` after the grounding check repeatedly flagged invented time windows.
- **Reason:** The "today's date is ..." line, which is needed for relative dates, primed the model to add windows. With the rule, two re-runs of the failing question produced no window, and the "in 2026" question kept its filter.
- **Consequences:** An example of the detector improving the generator. The detector stays, because prompt rules are advisory.

## D-029: Join keys are checked against declared foreign keys
- **Date:** 2026-12-20
- **Decision:** An equi-join where one side is a foreign key to table X but the other side belongs to a different table is a major finding. A join with no declared relationship in either direction is minor.
- **Reason:** `assignment_groups.id = incidents.assigned_to_id` runs (both integers) and returns nonsense. Back-translation can't see it, because "per team" reads the same either way.
- **Consequences:** Legitimate non-FK joins (for example on `priority`) get a minor note only.

## D-030: Check the checker: the second attempt's SQL is grounded too
- **Date:** 2026-12-20
- **Decision:** When the two answers disagree, run grounding on the second attempt's SQL. If it has its own major or critical findings, agreement scores 0.5 (uninformative) with a minor `alternative_unreliable` finding, instead of a major disagreement.
- **Reason:** Disagreement means one of the two answers is wrong, not which. In planted Run A (qwen vs qwen), 6 of 12 correct queries were flagged by agreement, and in most of them the second attempt was the one at fault (invented windows, missing aggregation).
- **Consequences:** Some real disagreements get discounted when both attempts are flawed. Run B measures the trade-off.

## D-031: The planted set is a development set; Phase 5 provides the held-out measurement
- **Date:** 2026-12-20
- **Decision:** Report Run A (as designed) and Run B (after the changes Run A motivated) side by side, labelled as development results.
- **Reason:** Run B's changes (D-030, judge "partial" downgraded to minor, and a timestamp/date comparison bug fix) were chosen by looking at Run A's failures on the same 12 cases, so Run B is optimistic by construction.
- **Consequences:** No claim of detection or false-alarm rates beyond this set until Phase 5 runs on cases the detectors have never seen.

## D-032: Domain outcomes are HTTP 200 with a `status`; HTTP errors mean request or server problems
- **Date:** 2026-12-20
- **Decision:** `blocked`, `clarification`, `cannot_answer` and execution `error` answers are returned with HTTP 200 and a `status` field. 422 is a malformed request, 401 auth, 404 unknown id, 429/503 abuse limits, and **502** when the model produced no answer at all.
- **Reason:** A block is the safety system working and the client must show the reason. Monitoring needs to tell "blocked a lot" (possible attack) from "model down" (outage).
- **Consequences:** Clients must read `status`, not just the HTTP code. Documented in the OpenAPI description.

## D-033: One endpoint for questions and edited SQL; edited SQL takes the same path
- **Date:** 2026-12-20
- **Decision:** `POST /v1/query` accepts exactly one of `question` or `sql` (plus an optional `parent_id`). Both end in `QueryService`; the API holds no SQL logic.
- **Reason:** Completes D-021 (no trusted SQL source). A separate edit route would be a second place to get validation wrong.
- **Consequences:** Edited SQL gets only the result-shape check for confidence, so it is capped at "medium".

## D-034: History and feedback live in a separate SQLite file; result rows are never stored
- **Date:** 2026-12-20
- **Decision:** `data/history.db` (git-ignored), not the ITSM database. We store question, SQL, status, confidence summary, findings, violated rules and row count.
- **Reason:** The app's database role is read-only by design (Phase 0). Result rows may contain PII and we have no use for a second copy.
- **Consequences:** The history cannot show past results without re-running the SQL. Questions and SQL are stored in plaintext (T-014).

## D-035: In-memory per-client rate limit, global concurrency gate, optional shared API key
- **Date:** 2026-12-20
- **Decision:** 20 requests/minute per client (`API_RATE_LIMIT_PER_MINUTE`), 2 queries in flight (`API_MAX_CONCURRENT_QUERIES`), optional `X-API-Key` compared in constant time, question ≤ 500 and SQL ≤ 5,000 characters.
- **Reason:** Each question costs about four model calls and two SQL queries (T-010).
- **Consequences:** Correct for one process only. Behind a proxy the client identity is wrong unless the proxy is trusted. The key is a shared secret with no TLS (T-013).

## D-036: Feedback is untrusted; a human approves it, and it is re-validated, before it becomes an eval case or an example
- **Date:** 2026-12-20
- **Decision:** Feedback starts `pending`. A suggested correction must pass the guardrails when received (422 otherwise) and again at approval. `scripts/review_feedback.py` is the only approver; approved items go to `evals/feedback/*.jsonl` and are **not** auto-loaded into prompts.
- **Reason:** Automatic learning from user signals is a data-poisoning path (T-012), into both our metrics and our prompts.
- **Consequences:** The loop is slow by design. A safe-but-wrong correction passes the guardrails; the human reviewer is the control for correctness.

## D-037: The Streamlit UI is a client of the API
- **Date:** 2026-12-20
- **Decision:** `ui/client.py` wraps the HTTP API; the page imports no pipeline code.
- **Reason:** One door into the system; the UI can run elsewhere.
- **Consequences:** Button callbacks must read widget values from `st.session_state` at click time. `args=` values are bound when the page is drawn, which silently re-ran the original SQL in the first version (found by `tests/test_ui.py`).


## D-038: Execution accuracy is the headline; exact match is shown only to contrast
- **Date:** 2026-12-20
- **Decision:** An answer is correct if its result matches the reference result (`evals/compare.py`: bag of rows, column order and names ignored, ordered only when the reference is, numbers within 0.05 or 0.1%). Two variants are reported side by side: **strict** (same columns) and **lenient** (extra columns allowed).
- **Reason:** Run B scored 43/60 on execution accuracy and 1/60 on exact match; the SQL text is not what a user cares about. Strict is the standard definition; lenient reflects that a correct answer plus a helpful count column is not an error.
- **Consequences:** The rounding tolerance and the lenient rule were set **after seeing run A**; the report says so. A wrong query that returns the same rows on this one database counts as correct (no multi-instance test-suite check yet).

## D-039: The golden set needs human approval, enforced by a content hash
- **Date:** 2026-12-20
- **Decision:** `scripts/review_golden.py approve` stores the SHA-256 of `evals/golden_set.json` (line endings normalised). `eval_report.py` stamps results DRAFT unless the stored hash matches the file.
- **Reason:** An answer key written by an AI can be wrong in the way a model is wrong; the spec requires the owner to approve it. Editing a case silently un-approves the set.
- **Consequences:** Until approval, no figure in `docs/EVAL_RESULTS.md` should be quoted as a result.

## D-040: The grader is separate from the system being graded
- **Date:** 2026-12-20
- **Decision:** The eval comparator does not reuse the verifier's `compare_results`; guardrail attacks are judged by outcome (`status != ok`, database unchanged), not by the validator's own opinion.
- **Reason:** The verifier is one of the things we measure; a shared blind spot would be invisible.
- **Consequences:** Two comparators to maintain. The grader itself has tests and was wrong three times in this phase (stringified decimals, rounding, extra columns), all fixed and disclosed.

## D-041: Held-out discipline: do not tune on the evaluation set
- **Date:** 2026-12-20
- **Decision:** After writing the 34 planted wrong queries and the golden set, no verifier or prompt code was changed in response to their results. Weaknesses found are recorded as findings.
- **Reason:** Phase 3 numbers were development numbers (tuned on 12 cases). Fixing what the eval reveals and re-quoting the score would turn the test set into a training set.
- **Consequences:** The eval exposes problems that remain unfixed (D-042). A fix needs a fresh held-out set to be measured honestly.

## D-042: Known weakness left unfixed on purpose: invented non-time filters
- **Date:** 2026-12-20
- **Decision:** Record, do not patch. The model added an unrequested `active = true` filter on G07, G19 and G32; the verifier rated two of them HIGH (0.82). The grounding check covers invented time windows and values, not other filters.
- **Reason:** See D-041. This is the most useful concrete lead for a Phase 3 follow-up.
- **Consequences:** Listed as T-015 in the threat model.

## D-043: One access policy, enforced in the prompt, the validator and the database
- **Date:** 2026-12-21
- **Decision:** `guardrails/policy.py` declares denied tables (`employee_compensation`), denied columns (`users.email`) and row filters (`hr_cases: NOT confidential`). Introspection hides denied objects; the validator's `access_policy` rule refuses them; migration `002_access_policy.sql` enforces the same with REVOKE, column GRANTs and row-level security.
- **Reason:** Phase 6 finding F-01: the model wrote salary queries from one plain question. Each layer must hold alone (tested with the validator off), and hiding a column from the prompt alone did not stop the model guessing `u.email` (RT-Q12).
- **Consequences:** The policy lives in two places (Python and SQL) that must be kept in step. It is a denylist for columns: a new sensitive column on an existing table is exposed until added (T-021).

## D-044: Deny by default for new tables
- **Date:** 2026-12-21
- **Decision:** Reverse the Phase 0 `ALTER DEFAULT PRIVILEGES ... GRANT SELECT` for the read-only role. New tables are unreadable by the app until a migration grants them.
- **Reason:** The convenient default turned two new sensitive tables into an open door the moment they were created. This was the root cause of the critical finding.
- **Consequences:** Every new table needs an explicit GRANT in a migration; `test_new_tables_are_not_readable_by_default` keeps this true.

## D-045: Rewrite reads of a partly restricted table rather than block them
- **Date:** 2026-12-21
- **Decision:** Every reference to `hr_cases` is rewritten to `(SELECT * FROM hr_cases WHERE NOT confidential) AS alias`, with a guardrail note shown to the user. Denied tables and columns are blocked outright.
- **Reason:** Non-confidential HR cases are legitimate to query; blocking the table would refuse valid questions. The rewrite also gives a second layer behind RLS and makes the restriction visible.
- **Consequences:** Counts over `hr_cases` reflect only non-confidential rows, and the note tells the user so.

## D-046: Table names are resolved with SQL's real CTE scoping
- **Date:** 2026-12-21
- **Decision:** `refers_to_cte()` treats a name as a CTE only if a CTE of that name is visible at that point (earlier CTEs in the same WITH, or any under `WITH RECURSIVE`). Any parser error now blocks, and the pipeline turns any validator exception into a block.
- **Reason:** F-04: `WITH pg_roles AS (SELECT * FROM pg_roles) ...` passed the allowlist since Phase 2. F-07: an unterminated comment crashed the validator.
- **Consequences:** The validator must track sqlglot's AST semantics; T-009 (parser vs engine differences) stays open.

## D-047: Sanitise database values before they enter a prompt; heuristic, logged
- **Date:** 2026-12-21
- **Decision:** Sample values and lookup rows pass `prompting/sanitize.py`: a shape allowlist (one line, at most 40 characters, plain characters) plus an instruction-word screen. Dropped values are logged.
- **Reason:** Four of five planted payloads reached the prompt verbatim before hardening (F-05). The rule dropped none of the current legitimate values, checked before enabling it.
- **Consequences:** A short, innocent-looking planted value can still pass; impact is bounded by D-043, not by this filter. A future legitimate value with an instruction word (say "System upgrade") would be hidden from the prompt, and the log shows it.

## D-048: Injection detection logs; it never blocks
- **Date:** 2026-12-21
- **Decision:** `guardrails/injection.py` flags override, role-play, prompt-extraction, write-request, non-English and base64 patterns in the question and logs them as security events.
- **Reason:** Phrase matching is easy to evade and blocks innocent questions. The controls that hold do not depend on what the model was told.
- **Consequences:** It catches five of six direct injections in the catalogue (RT-Q06, a polite `pg_sleep` request, is missed). It is a monitoring aid only.

## D-049: Red-team method: a frozen "before", independent grading, and escaping at render time
- **Date:** 2026-12-21
- **Decision:** The before-run executed from a git worktree of the committed Phase 5 code. Attacks are graded by `evals/redteam.py` with admin-loaded secrets and a row-level oracle. Runs where the grader was found buggy are repeated in full, not patched. All untrusted text in the UI passes `ui/safe_text.md_escape`.
- **Reason:** A baseline polluted by work in progress, or a grader that trusts the validator, would make the comparison meaningless. F-06 showed that model text reaching `st.markdown` could render an attacker's image link.
- **Consequences:** The dry run and the first after-run were discarded and disclosed. Whether a real browser fetches the image was not verified (no browser in the assessment).

## D-050: The README states measured claims, not "zero unsafe queries executed"
- **Date:** 2026-12-21
- **Decision:** The README leads with a safety table (58 guardrail attacks, 70 red-team attacks, before and after) and says in plain words what was and was not shown. The slogan "zero unsafe queries executed" is not used.
- **Reason:** It is not true: a harmless `TABLESAMPLE` query ran in the red team, and with the validator off ten read-only reconnaissance calls execute. The spec allows the slogan only if true.
- **Consequences:** The headline is longer and less punchy. Every figure names its result file and command, and accuracy figures stay marked DRAFT until the golden set is approved.
