# Threat model

**Status: stub, started in Phase 0 (formally begins in Phase 2, completed in Phase 6).** Only facts verified so far are listed.

## Assets
- Integrity of the ITSM database (no writes by the app).
- Confidentiality of data (sensitive columns/tables arrive in Phase 6).
- Availability of the database (no runaway queries).
- Secrets: DB passwords, LLM API keys.

## Trust assumptions
- The LLM is **untrusted**. Its output is treated like user input.
- Question text is untrusted. Data inside the database may also be untrusted (indirect prompt injection, Phase 6).

## Verified controls (Phase 0)
| Control | Evidence |
|---|---|
| App role has `SELECT` only | `scripts/check_roles.py`, `tests/test_roles_integration.py` |
| Privileges hold even when the read-only flag is switched off | `test_privileges_alone_refuse_writes_even_if_readonly_flag_is_switched_off` |
| Secrets not in the repo | `.env` is git-ignored; `.env.example` has placeholders |

## Open items found so far
| ID | Finding | Status |
|---|---|---|
| T-001 | The read-only role can override its own `statement_timeout` (`SET statement_timeout = 0`, verified 2026-12-20). | Open: Phase 2 must reject `SET` and enforce the timeout from code per transaction. Re-test in Phase 6. |
| T-002 | The role can read every table, including any future sensitive ones. | Open: access policy in Phase 6. |
| T-003 | Nothing structurally prevents app code importing `admin_engine`. | Open: consider a lint rule or separate credentials per deployment. |
