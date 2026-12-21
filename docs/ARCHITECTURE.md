# Architecture

Updated as the system grows. Status after **Phase 6**: prompt engine, guardrails, cost check, sandboxed execution, the query pipeline, hallucination detection with composite confidence, an HTTP API with history and feedback, a Streamlit UI, the evaluation suite, and the red-team hardening (an access policy enforced in the prompt, the validator and the database; a sanitiser for database values in prompts; escaping of untrusted text in the UI) exist.

## Components today

```mermaid
flowchart LR
  subgraph Host
    OL[Ollama<br/>qwen2.5:7b, nomic-embed-text]
    PY[Python package sqlintellect<br/>config, logging, llm, db, datagen]
  end
  subgraph Docker
    PG[(PostgreSQL 16<br/>db: itsm)]
  end
  PY -- "HTTP /api/chat, /api/embed" --> OL
  PY -- "sqlintellect_admin: seed only" --> PG
  PY -- "sqlintellect_ro: SELECT only" --> PG
```

## Prompt engine (built in Phase 1)

```mermaid
flowchart TD
  Q[Question] --> E[Embed question]
  E --> T[Top-3 tables by cosine similarity]
  Q --> G[Glossary + entity-value matching]
  G --> F[Forced tables]
  T --> U[Union]
  F --> U
  U --> B[FK bridging: add tables on join paths]
  B --> BUD[Token budget: drop extra examples, then low-rank tables]
  Q --> EX[Pick 3 similar examples + clarify demo + decline demo]
  EX --> BUD
  BUD --> P[Prompt: rules, date, schema, joins, definitions, examples, question]
  P --> LLM[LLM -> SQLDraft]
  LLM --> D[SQL draft / clarification / decline - UNTRUSTED]
```

## Request flow *(built through Phase 3; Phase 4 wraps it, see below)*

```mermaid
flowchart TD
  Q[User question] --> P[Prompt builder<br/>schema filter, glossary, few-shot]
  P --> A{Ambiguous?}
  A -- yes --> C[Clarification request]
  A -- no --> G[LLM generates SQL]
  G --> V[Guardrails<br/>parse, allowlist, limits, EXPLAIN cost]
  V -- blocked --> X[Refusal + logged reason]
  V -- allowed --> S[Sandbox<br/>READ ONLY txn + SELECT-only role + timeout]
  S --> H[Verification<br/>grounding, coverage, sanity,<br/>back-translation, agreement]
  H --> R[Result + confidence breakdown + explanation]
  H -. second attempt's SQL .-> V
```

## Guardrail and sandbox layers (built in Phase 2)

```mermaid
flowchart TD
  IN[SQL from LLM or user: UNTRUSTED] --> P1[Parse with sqlglot; unparseable = block]
  P1 --> R1[single statement / SELECT-root allowlist / no forbidden node anywhere]
  R1 --> R2[table allowlist / function blocklist + allowlist]
  R2 --> R3[depth, joins, no recursive CTE, LIMIT add/clamp]
  R3 --> RG[Regenerate SQL from AST, comments stripped]
  RG --> EX[EXPLAIN cost <= 50,000]
  EX --> SB
  subgraph SB[Sandbox - independent of the parser]
    S1[SELECT-only role] --- S2[READ ONLY transaction]
    S2 --- S3[timeout set by code per transaction]
    S3 --- S4[prepared statement: no stacked queries]
    S4 --- S5[row cap + always rollback]
  end
  SB --> OUT[rows]
  R1 -. blocked .-> LOG[logged reason]
  R2 -. blocked .-> LOG
  R3 -. blocked .-> LOG
  EX -. blocked .-> LOG
```

Writes are stopped by every layer independently (`scripts/guardrail_demo.py`). Catalog reads and informational functions are stopped by the parser layer only (threat model T-007).

## Verification and confidence (built in Phase 3)

Guardrails decide whether SQL is **safe** to run. Verification runs after execution and estimates whether the answer is **correct**. It never blocks; it attaches a `ConfidenceReport` to the result.

```mermaid
flowchart TD
  R[Executed answer<br/>question + SQL + rows] --> F[Parse SQL into facts<br/>sqlfacts.py]
  F --> GR[grounding<br/>invented values, wrong join key,<br/>invented / dropped time window,<br/>missing aggregation, top-N]
  F --> CO[coverage<br/>glossary evidence columns,<br/>named-entity tables]
  R --> SA[sanity<br/>empty, NULL-heavy, ranges,<br/>dates outside data, duplicates]
  R --> BT[back-translation<br/>LLM describes SQL blind,<br/>LLM judge compares]
  R --> AG[agreement<br/>independent 2nd attempt<br/>-> SAME guardrails + sandbox<br/>-> compare result sets]
  GR & CO & SA & BT & AG --> CB[combine<br/>weighted mean of applicable signals<br/>min with every finding's cap<br/>corroboration + thin-evidence caps]
  CB --> OUT[score + band high/medium/low/unverified<br/>+ per-signal breakdown + model self-report for contrast]
```

| Signal | Cost | Catches | Blind to |
|---|---|---|---|
| grounding | ~1 ms, no LLM | invented values, wrong FK join, invented/dropped time windows, missing aggregation | wrong-but-valid values (priority 4 vs 1) |
| coverage | ~0 ms, no LLM | a glossary term or named entity the SQL ignores | questions with no glossary term (not applicable) |
| sanity | ~0 ms, no LLM | impossible results (negative durations, rates > 100, dates outside data, all-NULL columns) | plausible-looking wrong numbers |
| back-translation | 2 LLM calls | filters/values/aggregations that differ in meaning | SQL whose text "says" the right thing (`state = 'open'`) |
| agreement | 1 LLM call + 1 query | most wrong answers, if the second attempt is right | errors both attempts share (same model, same prompt) |

Latency and detection numbers are in [phase-03](learning/phase-03-hallucination-detection.md).

## API, UI and feedback (built in Phase 4)

```mermaid
flowchart LR
  U[Browser] --> ST[Streamlit UI<br/>ui/app.py]
  ST -- "HTTP via ui/client.py" --> API
  C[Any other client] --> API
  subgraph API[FastAPI - api/app.py]
    AU[API key] --> RL[rate limit] --> BG[busy gate] --> EP["POST /v1/query<br/>question OR sql"]
  end
  EP -- "ask(question) / run_sql(sql)" --> QS[QueryService<br/>guardrails, sandbox, verification]
  QS --> PG[(ITSM Postgres<br/>SELECT-only role)]
  EP --> HS[(history.db - SQLite<br/>no result rows)]
  API -- "POST /v1/history/id/feedback<br/>correction must pass guardrails" --> HS
  HS --> RV[scripts/review_feedback.py<br/>human approves, SQL re-validated]
  RV --> EV[evals/feedback/*.jsonl<br/>NOT auto-loaded into prompts]
```

The UI and any script reach the data only through `POST /v1/query`. History and feedback are stored apart from the business data, so the app's database role stays read-only.

| Endpoint | Purpose |
|---|---|
| `POST /v1/query` | Ask in English, or run edited SQL (`sql`, optional `parent_id`); returns status, SQL, guardrail results, rows, confidence |
| `GET /v1/schema` | Tables, columns, descriptions, foreign keys (no sample values) |
| `GET /v1/history`, `GET /v1/history/{id}` | Past answers, newest first (no rows) |
| `POST /v1/history/{id}/feedback` | Correct / incorrect, optional corrected SQL; starts `pending` |
| `GET /health` | Liveness (no auth) |

## Evaluation (built in Phase 5)

```mermaid
flowchart LR
    G[evals/golden_set.json<br/>76 cases] -->|human approves<br/>hash stored| A[golden_set.approval.json]
    G --> R[run_eval.py<br/>real pipeline + verifier]
    R --> P[(phase5_generation_*.json<br/>predictions only)]
    G --> S[eval_report.py]
    P --> S
    S -->|re-executes reference SQL<br/>compare.py| T[docs/EVAL_RESULTS.md]
    AT[guardrail_attacks.json<br/>58 attacks + 67 legit] --> EG[eval_guardrails.py] --> GR[(phase5_guardrails_*.json)] --> S
    PW[planted_wrong_heldout.json<br/>34 wrong queries] --> EH[eval_hallucination.py] --> HR[(phase5_hallucination_*.json)] --> S
    A -. status stamp .-> S
```

Runners only **record** what the system did; the scorer re-executes the reference SQL and compares, so a corrected case never forces a new model run. The grader is separate code from the verifier it grades.

## Access control and red-team hardening (built in Phase 6)

One policy (`guardrails/policy.py`) enforced three times, so that any one layer holds alone:

```mermaid
flowchart TD
    POL[guardrails/policy.py<br/>denied: employee_compensation, users.email<br/>row filter: hr_cases NOT confidential]
    POL --> L1[1. Prompt<br/>introspect.py leaves denied objects out<br/>sanitize.py drops odd-looking sample values]
    POL --> L2[2. Validator<br/>access_policy rule: tables, columns, *, t.*, whole-row<br/>hr_cases rewritten to non-confidential subquery<br/>CTE names resolved with SQL scoping]
    MIG[db/migrations/002_access_policy.sql] --> L3[3. Database<br/>REVOKE table, column GRANTs, RLS policy<br/>new tables unreadable by default]
    Q[question / model SQL] --> L1 --> L2 --> L3 --> R[rows]
    R --> UI[UI: md_escape on all untrusted text]
```

The red-team harness (`scripts/red_team.py`) sends 70 attacks through five vectors (question, SQL, planted data, verifier, UI) and grades them with `evals/redteam.py` using admin-loaded secrets and a row-level oracle the application never has. Injection detection (`guardrails/injection.py`) only logs. See [RED_TEAM_REPORT.md](RED_TEAM_REPORT.md).

## Data model
See the ER diagram in [phase-00, Step 5](learning/phase-00-setup-and-database.md#step-5-designing-the-itsm-schema).
