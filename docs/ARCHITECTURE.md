# Architecture

Updated as the system grows. Status after **Phase 1**: foundations plus the prompt engine exist; guardrails, execution and verification do not. Boxes marked *(planned)* are not built yet.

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

## Target request flow *(Phases 2-4 planned; prompt step exists)*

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

## Guardrail layers *(Phase 2 design; only the bottom row exists today)*

```mermaid
flowchart TD
  L1[1. Prompt instructions - advisory only] --> L2[2. SQL parser: single SELECT, allowlist]
  L2 --> L3[3. Limits: LIMIT, depth, banned functions, EXPLAIN cost]
  L3 --> L4[4. Read-only transaction + code-enforced timeout]
  L4 --> L5[5. SELECT-only database role  -- built and tested in Phase 0]
```

Each layer is expected to fail sometimes. Layer 5 is the one that does not depend on our code being correct.

## Confidence scoring *(planned, Phase 3)*
Composite of back-translation similarity, result sanity checks, multi-query agreement and schema coverage, with a visible breakdown.

## Data model
See the ER diagram in [phase-00, Step 5](learning/phase-00-setup-and-database.md#step-5-designing-the-itsm-schema).
