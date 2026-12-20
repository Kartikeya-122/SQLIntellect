# Architecture

Updated as the system grows. Status after **Phase 2**: prompt engine, guardrails, cost check, sandboxed execution and the query pipeline exist. Hallucination detection, API/UI and evals do not. Boxes marked *(planned)* are not built yet.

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

## Request flow *(built through Phase 2; hallucination checks and API are planned)*

```mermaid
flowchart TD
  Q[User question] --> P[Prompt builder<br/>schema filter, glossary, few-shot]
  P --> A{Ambiguous?}
  A -- yes --> C[Clarification request]
  A -- no --> G[LLM generates SQL]
  G --> V[Guardrails<br/>parse, allowlist, limits, EXPLAIN cost]
  V -- blocked --> X[Refusal + logged reason]
  V -- allowed --> S[Sandbox<br/>READ ONLY txn + SELECT-only role + timeout]
  S --> H[Hallucination checks<br/>back-translation, sanity, agreement]
  H --> R[Result + confidence + explanation]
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

## Confidence scoring *(planned, Phase 3)*
Composite of back-translation similarity, result sanity checks, multi-query agreement and schema coverage, with a visible breakdown.

## Data model
See the ER diagram in [phase-00, Step 5](learning/phase-00-setup-and-database.md#step-5-designing-the-itsm-schema).
