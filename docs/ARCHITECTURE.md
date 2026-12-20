# Architecture

Updated as the system grows. Status after **Phase 0**: only the foundations below exist. Boxes marked *(planned)* are not built yet.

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

## Target request flow *(planned, Phases 1-4)*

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
