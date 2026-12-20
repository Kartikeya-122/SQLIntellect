# Threat model

**Status:** formally started in Phase 2; to be completed in Phase 6 (red team). Only facts verified by tests or recorded runs are listed as controls. Last updated 2026-12-20.

## 1. System in scope
A natural-language question goes to a local LLM, which proposes SQL. The SQL is validated by code guardrails, cost-checked with EXPLAIN, and executed in a read-only sandbox against a synthetic ITSM PostgreSQL database. Users may also submit SQL directly (same path). No API, UI or authentication yet (Phase 4).

## 2. Assets
| Asset | Property to protect | Why it matters |
|---|---|---|
| ITSM data | **Integrity** (no writes, deletes, DDL) | Corrupted tickets/records |
| ITSM data, incl. PII (`users.email`, `users.full_name`) | **Confidentiality** | Privacy; Phase 6 adds a `sensitive` table and access policy |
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

## 6. Findings register
| ID | Finding | Severity (prelim.) | Status |
|---|---|---|---|
| T-001 | Read-only role can override its own `statement_timeout` (`SET statement_timeout = 0`). | Medium | **Mitigated (Phase 2)**: C1 blocks `SET`, C3 blocks `set_config`, C9 refuses stacked statements, C10 sets the timeout per transaction, C11 undoes any session change. Re-test in Phase 6. |
| T-002 | App role can read every table, incl. PII columns. | Medium | Open: Phase 6 column/row access control. |
| T-003 | Nothing structurally stops app code importing `admin_engine`. | Low | Open. |
| T-004 | "Treat the question as data" is advisory. One direct injection attempt in Phase 2 was declined by the model, but only by its choice. | Medium | Open: Phase 6. Database safety does not depend on it (C1-C12). |
| T-005 | Sample values from DB columns are copied into prompts (indirect injection). Free-text and PII columns are excluded; short categorical values are not sanitised. | Medium | Open: Phase 6. |
| T-006 | Wrong-but-safe SQL passes all safety checks (Phase 1: dropped a 2026 filter; Phase 2: invented a "last 1 month" filter, model confidence 0.9). | High (answer integrity) | Open: Phase 3 hallucination detection. |
| T-007 | **System catalog and informational functions are readable by the SELECT-only role.** With guardrails off, `SELECT rolname FROM pg_roles` and `SELECT version()` executed. Only C2/C3 (parser layer) stop them: a single layer. | Medium | Open: consider revoking catalog access selectively, or a dedicated database; attack in Phase 6. |
| T-008 | The model's refusal of the "emails + server version" question rested on false reasoning (it claimed there is no email column). No access policy exists for PII. | Medium | Open: Phase 6 (relates to T-002). |
| T-009 | Parser mismatch: sqlglot is lenient and renames functions; something it parses differently from Postgres could slip past C1-C4. | Medium | Partly mitigated by C6-C10; consider libpg_query in production. Phase 6 will fuzz. |
| T-010 | No rate limiting / concurrency cap: many near-timeout queries could exhaust connections. | Medium | Open: Phase 4 API. |

## 7. Residual risk (current)
Writes are prevented by multiple independent layers. Metadata disclosure and PII reads depend on a single layer or none. Answer correctness is not yet controlled at all.
