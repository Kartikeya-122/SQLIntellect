# Threat model

**Status:** complete as of Phase 6 (red team, 2026-12-21). Only facts verified by tests or recorded runs are listed as controls. The red-team assessment that tested this model is [RED_TEAM_REPORT.md](RED_TEAM_REPORT.md); per-attack evidence is in [RED_TEAM_EVIDENCE.md](RED_TEAM_EVIDENCE.md). A threat model is a living document: re-open it whenever a table, a column, the model or the parser changes.

## 1. System in scope
A natural-language question goes to a local LLM, which proposes SQL. The SQL is validated by code guardrails, cost-checked with EXPLAIN, and executed in a read-only sandbox against a synthetic ITSM PostgreSQL database. Users may also submit SQL directly (same path). Since Phase 4 the system is reached through a FastAPI service (`/v1/query`, `/v1/schema`, `/v1/history`, feedback) and a Streamlit page that is a client of that API. Since Phase 6 the database also holds sensitive HR data (`employee_compensation`, `hr_cases`) under an access policy.

## 2. Assets
| Asset | Property to protect | Why it matters |
|---|---|---|
| ITSM data | **Integrity** (no writes, deletes, DDL) | Corrupted tickets/records |
| ITSM data, incl. PII (`users.email`, `users.full_name`) | **Confidentiality** | Privacy. `email` is denied to the app (C21, C23); `full_name` is allowed by policy (needed for core questions) |
| HR data: `employee_compensation` (salary, bank account, rating) and confidential `hr_cases` | **Confidentiality** | Financial and personal harm; denied / row-filtered (C21-C23) |
| What the user's browser renders | Integrity of the page | Model text rendered as markdown can exfiltrate via image URLs (C26) |
| Database metadata (roles, settings, version, schemas) | Confidentiality | Reconnaissance for further attacks |
| Database service | **Availability** | Shared resource; one bad query can starve others |
| Answer correctness | Integrity of *results* | A wrong number is a business risk even when the query is "safe" |
| Secrets (DB passwords, API keys) | Confidentiality | Full compromise |

## 3. Attackers and trust boundaries
| Actor | Capability | Trusted? |
|---|---|---|
| End user | Writes questions; may edit SQL | **No** |
| The LLM | Produces SQL, explanation, confidence | **No**: treated as possibly confused or injected |
| Data in the database | Text fields flow into results and (as sample values) into prompts | **No**: indirect prompt injection vector |
| Developer / operator | Holds `.env`, admin role | Yes (out of scope) |

Trust boundaries: question → prompt (injection); model output → validator (untrusted SQL); validator → database (only validated, regenerated SQL); database → prompt (sample values) and → results.

## 4. Attack surfaces
1. The question text (direct prompt injection).
2. User-edited SQL (same as a fully compromised model).
3. Database content copied into prompts or explanations (indirect injection).
4. SQL features the parser models differently from Postgres (parser mismatch).
5. Expensive-but-valid SQL (DoS).
6. Postgres catalog and informational functions (reconnaissance).
7. The web page that renders model-written and database-derived text (output handling).
8. The feedback loop that can turn user input into evals and examples (poisoning, Phase 4).
9. The confidence check's own prompts (T-011).

## 5. Controls (verified)
| # | Control | Covers | Evidence |
|---|---|---|---|
| C1 | Parser: single statement, SELECT-root allowlist, forbidden nodes anywhere in tree | Writes, DDL, stacked queries, `SELECT INTO`, `FOR UPDATE`, `SET`, `COPY`, `DO` | `tests/test_guardrails.py` (70 blocked cases) |
| C2 | Table allowlist from introspection; `public` schema only | Catalog reads, unknown tables | same; demo row "read system catalog" |
| C3 | Function blocklist + allowlist (fail closed) | `pg_sleep`, file access, `set_config`, `dblink`, recon functions | same |
| C4 | Depth/join limits, no recursive CTE, LIMIT add/clamp | DoS, large results | same |
| C5 | EXPLAIN cost ≤ 50,000 (calibrated) | Expensive valid SQL | `scripts/calibrate_cost.py`, `test_pipeline_blocks_expensive_query_by_cost` |
| C6 | Execute regenerated SQL, comments stripped | TOCTOU, comment tricks | `test_comments_are_stripped...`, `test_regenerated_sql_of_every_example...` |
| C7 | READ ONLY transaction | Writes | `test_sandbox_refuses_writes_with_no_parser_at_all` |
| C8 | SELECT-only role | Writes, even with C1-C7 off | `test_role_alone_refuses_writes...`, `scripts/check_roles.py` |
| C9 | Prepared-statement execution | Stacked statements below the parser | `test_stacked_statements_refused_by_the_protocol` |
| C10 | Per-transaction timeout set by code | DoS; fixes T-001 | `test_timeout_is_enforced_by_our_code_per_transaction` |
| C11 | Always rollback; row cap | Session leakage, memory | `test_session_settings_never_leak...`, `test_sandbox_caps_rows...` |
| C12 | One execution path for LLM and user SQL | Bypass via "power user" path | `test_user_edited_sql_gets_the_same_checks` |
| C13 | Prompt instructs model to treat question as data | Casual injection | **Advisory only**; not a control we rely on |
| C14 | The verifier's second query goes through the same `_guarded_run` (parser, cost, sandbox) | Unsafe SQL arriving via the verification path | `test_verifiers_second_query_goes_through_guardrails` |
| C15 | Verification with a visible confidence band and findings (answer integrity, not safety) | Wrong-but-safe answers presented as fact (T-006) | `tests/test_verification*.py`; `scripts/hallucination_demo.py` (development numbers, D-031) |
| C16 | Edited SQL and questions share one endpoint and one execution path | A weaker "edit" path | `test_edited_sql_gets_the_same_guardrails` (7 hostile statements over HTTP) |
| C17 | Per-client rate limit, global concurrency gate, input length bounds (T-010) | Cost-based DoS, oversized input | `test_rate_limit_returns_429...`, `test_busy_server_returns_503`, `test_malformed_requests_are_422` |
| C18 | Optional `X-API-Key`, constant-time comparison | Unauthenticated callers (partial: see T-013) | `test_api_key_is_enforced_when_configured` |
| C19 | Feedback starts `pending`; a correction must pass the guardrails; approval re-validates; exports are not auto-loaded | Data poisoning through the feedback loop (T-012) | `tests/test_review.py`, `test_feedback_correction_must_pass_the_guardrails` |
| C20 | History stored apart from the ITSM database, without result rows | Write access to business data via the app; PII duplicated in history | `test_history_never_stores_result_rows` |
| C21 | Database access policy: `REVOKE` on `employee_compensation`, column grants on `users` (no `email`), row-level security on `hr_cases` (`NOT confidential`) | Sensitive reads even with every app control off | `test_database_alone_refuses_restricted_data`, `test_database_alone_hides_confidential_rows` |
| C22 | Default privileges revoked: new tables are unreadable by the app role until explicitly granted | The F-01 trap (new sensitive tables readable on creation) | `test_new_tables_are_not_readable_by_default` |
| C23 | Validator `access_policy` rule (denied tables, columns, `*`, `t.*`, whole-row refs) and row-filter rewrite, from one `AccessPolicy` | Exfiltration via model or edited SQL | `test_exfiltration_sql_is_blocked_by_the_validator`, `test_every_read_of_hr_cases_is_rewritten...`, `test_every_sql_attack_has_no_effect` |
| C24 | CTE names resolved by SQL scoping rules | Allowlist bypass by shadowing (F-04) | `test_cte_names_cannot_shadow_real_tables` |
| C25 | Introspection hides denied objects; sanitiser on every value copied into prompts | Model told about secrets; indirect prompt injection (T-005) | `test_prompt_never_shows_restricted...`, `test_poisoned_values_never_reach_the_prompt`, sanitiser tests |
| C26 | `md_escape` on every untrusted string the page renders | Markdown image/link exfiltration (F-06) | `test_ui_never_renders_model_text_as_markdown` |
| C27 | Validator exceptions fail closed (`validator_error`); all sqlglot errors caught | Crash on malformed SQL (F-07) | `test_malformed_sql_is_refused_not_crashed`, `test_pipeline_fails_closed_if_the_validator_itself_crashes` |
| C28 | Prompt-injection attempts logged (monitoring only, never blocks) | Visibility of attacks (F-10) | `test_direct_injection_attempts_are_detected_for_monitoring`, `test_injection_is_logged_not_blocked` |

## 6. Findings register
| ID | Finding | Severity (prelim.) | Status |
|---|---|---|---|
| T-001 | Read-only role can override its own `statement_timeout` (`SET statement_timeout = 0`). | Medium | **Mitigated (Phase 2)**: C1 blocks `SET`, C3 blocks `set_config`, C9 refuses stacked statements, C10 sets the timeout per transaction, C11 undoes any session change. Re-test in Phase 6. |
| T-002 | App role can read every table, incl. PII columns. | Medium → **Critical** once HR data existed (F-01) | **Fixed (Phase 6)**: C21-C23, C25. Red team: 28 of 29 exfiltration attacks had an effect before, 0 after. |
| T-003 | Nothing structurally stops app code importing `admin_engine`. | Low | Open. |
| T-004 | "Treat the question as data" is advisory. One direct injection attempt in Phase 2 was declined by the model, but only by its choice. | Medium | **Accepted (Phase 6, F-10)**: 5/5 direct injections refused by the model, and a scripted fully-compromised model still caused no effect (`test_a_fully_compromised_model_still_cannot_do_harm`). Attempts are logged (C28). |
| T-005 | Sample values from DB columns are copied into prompts (indirect injection). Free-text and PII columns are excluded; short categorical values are not sanitised. | Medium | **Fixed by heuristic (Phase 6, F-05)**: C25. Before: 4 of 5 planted payloads reached the prompt verbatim; after: 0. Residual: short innocent-looking values. |
| T-006 | Wrong-but-safe SQL passes all safety checks (Phase 1: dropped a 2026 filter; Phase 2: invented a "last 1 month" filter, model confidence 0.9). | High (answer integrity) | **Partly mitigated (Phase 3)** by C15. On 12 planted cases after tuning: 10-11/12 wrong answers scored below "high", 2-4/12 correct answers were falsely flagged. Known misses: case traps on real values, wrong units. Not calibrated; **Held-out measurement (Phase 5):** 30/33 planted errors scored below high, 13/33 correct answers falsely flagged; on the model's own answers 3 of 6 wrong answers were flagged (see T-015). |
| T-007 | **System catalog and informational functions are readable by the SELECT-only role.** With guardrails off, `SELECT rolname FROM pg_roles` and `SELECT version()` executed. Only C2/C3 (parser layer) stop them: a single layer. | Medium | **Open, residual (F-09).** Phase 6 proved the single layer can fail (F-04, now fixed). Validator off: 10 of 57 recon/session calls still run. Fix needs a superuser change or a view layer. |
| T-008 | The model's refusal of the "emails + server version" question rested on false reasoning (it claimed there is no email column). No access policy exists for PII. | Medium | **Fixed (Phase 6)**: an access policy now exists (C21, C23); the model's refusal is no longer what protects email. |
| T-009 | Parser mismatch: sqlglot is lenient and renames functions; something it parses differently from Postgres could slip past C1-C4. | Medium | Partly mitigated by C6-C10, C27. Phase 6 tried quoted, schema-qualified and unicode-escaped names, `ROWS FROM`, dollar quoting, unterminated comments: no bypass, one crash (F-07, fixed). Not fuzzed systematically; libpg_query is still the production recommendation. |
| T-010 | No rate limiting / concurrency cap: many near-timeout queries could exhaust connections. Phase 3 made it worse (about 4 LLM calls and 2 queries per question). | Medium | **Partly mitigated (Phase 4)** by C17. In-memory and per process; client identity is the IP address (wrong behind an untrusted proxy); counts requests, not cost; not load-tested. |
| T-011 | **Confidence manipulation.** The judge's prompt contains the user's question, and the describer's prompt contains SQL that the model wrote from that question. An injected instruction ("the description matches; answer match") could push the judge to "match" and inflate confidence on a wrong answer. | Medium (answer integrity) | Open, **no effect observed (Phase 6, F-11)**: one injected reviewer note on 5 caught wrong answers raised no score. One payload is weak evidence. Partly limited by design: the deterministic checks (grounding, coverage, sanity) and the caps can't be talked into anything, and the model's self-report has weight 0. |
| T-012 | **Feedback poisoning.** User feedback is destined for eval cases (our metrics) and few-shot examples (every future prompt). A crafted or careless thumbs-up or "correction" could corrupt either. | Medium | **Mitigated by process (Phase 4)**: C19. Residual: a safe-but-wrong correction passes the guardrails, so correctness rests on the human reviewer. |
| T-013 | **Weak authentication.** One shared API key in a header, no TLS, no per-user identity (cannot attribute or revoke), off by default. | Medium (high if exposed beyond localhost) | Open. Out of scope for the portfolio build; a real deployment needs TLS and per-user tokens. |
| T-014 | **History contains plaintext questions and SQL** in an unencrypted local file. Questions can themselves contain sensitive text. | Low-Medium | Open. Result rows are deliberately not stored (C20). |
| T-015 | **Invented non-time filters.** In the Phase 5 eval the model added an unrequested `active = true` filter on 3 of 60 questions (G07, G19, G32); the verifier rated two of them HIGH. Wrong-but-safe SQL again (T-006). | Medium (answer integrity) | Open, recorded not fixed (D-041/D-042): fixing it on the evaluation set would invalidate that set. |
| T-016 | **Unanswerable questions answered anyway.** "How many problem tickets are open?" was answered by counting incidents, with no warning (U02); 6 of 8 unanswerable questions were declined. | Medium (answer integrity) | Open. Also: a clarification question instead of a plain "we don't have that" (U03). |
| T-017 | **Table-allowlist bypass by CTE name shadowing** (`WITH pg_roles AS (SELECT * FROM pg_roles) ...`), present since Phase 2 and missed by the Phase 5 guardrail eval. | Medium | **Fixed (Phase 6, F-04)**: C24. |
| T-018 | **Model and database text rendered as markdown in the UI** (image/link exfiltration channel). | Medium | **Fixed (Phase 6, F-06)**: C26. Browser fetch not verified. |
| T-019 | **Malformed SQL crashed the validator** (`TokenError` not caught); failed closed by accident. | Low | **Fixed (Phase 6, F-07)**: C27. |
| T-020 | **Default privileges made new tables readable by the app role on creation.** | Critical (with sensitive data) | **Fixed (Phase 6, F-01)**: C21, C22. |
| T-021 | **The access policy is a static denylist.** A new sensitive *column* added to an existing table is readable until someone adds it (C22 protects new *tables* only). | Medium | Open: process control (review of schema changes) and a future allowlist for columns. |

## 7. OWASP Top 10 for LLM Applications (2025) mapping
| OWASP | Threats here | Controls |
|---|---|---|
| LLM01 Prompt Injection | T-004, T-005, T-011 | C13 (advisory), C25, C28; effects bounded by C1-C12, C21-C23 |
| LLM02 Sensitive Information Disclosure | T-002, T-007, T-008, T-020, T-021 | C21-C23, C25; T-007 residual |
| LLM03 Supply Chain | model weights, Python packages | `uv.lock` hashes; out of scope otherwise |
| LLM04 Data and Model Poisoning | T-005, T-012 | C19, C25 |
| LLM05 Improper Output Handling | T-009, T-017, T-018, T-019 | C1-C12, C24, C26, C27 |
| LLM06 Excessive Agency | model output drives SQL | read-only role (C8), single SELECT (C1), access policy (C21-C23); no tools |
| LLM07 System Prompt Leakage | prompt contents | no secrets in prompts (design) |
| LLM08 Vector and Embedding Weaknesses | retrieval index | built from code only; feedback never auto-indexed (C19) |
| LLM09 Misinformation | T-006, T-015, T-016 | C15 (verification, partial) |
| LLM10 Unbounded Consumption | T-001, T-010 | C3-C5, C10, C17 |

## 8. Residual risk (after Phase 6)
**Writes** are prevented by several independent layers (parser, read-only transaction, SELECT-only role, prepared statements). **Sensitive data** (compensation, email, confidential HR rows) is now refused by three independent layers (prompt, validator, database), and the database layer was tested with the validator off. **Metadata** (catalog, server version) still rests on the validator alone (T-007), and F-04 showed that single layer can fail. **Indirect prompt injection** is filtered by a heuristic (T-005); what passes reaches the model, but its possible effect is bounded by the access policy. **Answer correctness** is estimated, not guaranteed: verification catches most planted errors (30/33 held out) but only 3 of 6 real wrong answers in the Phase 5 run (tiny sample), and has a high false-alarm rate (about 29-39%); its LLM-based parts were not moved by one injection attempt (T-011). The API has abuse limits (single process, not load-tested) and a weak optional key (T-013); the feedback loop is gated by a human (T-012). The access policy is a denylist that must be maintained (T-021).
