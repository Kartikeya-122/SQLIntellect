# Glossary

Terms are added as they are introduced. Links point to the phase doc where each is taught.

| Term | Definition | Taught in |
|---|---|---|
| Assignment group | A team that owns tickets (e.g. Network Operations). | [Phase 0, Step 5](learning/phase-00-setup-and-database.md#step-5-designing-the-itsm-schema) |
| Change | A planned modification to infrastructure, tracked for risk and approval. | Phase 0, Step 5 |
| Configuration item (CI) | A tracked asset: server, laptop, application, network device or database. | Phase 0, Step 5 |
| Defence in depth | Stacking independent safety layers so one failure is not a breach. | [Phase 0, Step 7](learning/phase-00-setup-and-database.md#step-7-database-roles-and-privileges) |
| Embedding | A vector of numbers representing the meaning of text; similar texts have nearby vectors. Used from Phase 1. | Phase 0, Step 4 (interface only) |
| Fail closed | When unsure or broken, deny instead of allow. | Phase 0, Step 7 |
| Foreign key | A column whose value must match a row in another table; enforces integrity and defines join paths. | Phase 0, Step 5 |
| Incident | A ticket for something broken or degraded. | Phase 0, Step 5 |
| Index | A lookup structure that avoids scanning a whole table. | Phase 0, Step 5 |
| Least privilege | Grant an identity only the permissions it needs. | Phase 0, Step 7 |
| Normalisation | Storing each fact once and linking by keys. | Phase 0, Step 5 |
| Ollama | A local server that runs open-weight LLMs. Our default provider. | [Phase 0, Step 4](learning/phase-00-setup-and-database.md#step-4-the-llm-provider-interface) |
| Pydantic | Python library that validates data against typed models. | Phase 0, Steps 2 and 4 |
| Read-only transaction | A transaction mode that rejects writes; a session can switch it off, so it is not a security boundary alone. | Phase 0, Step 7 |
| Request / request item | A service request (e.g. new laptop) and the catalog items it contains. | Phase 0, Step 5 |
| Role (Postgres) | A database identity with its own privileges. | Phase 0, Step 7 |
| Seed (random) | A starting value that makes pseudo-random output reproducible. | [Phase 0, Step 6](learning/phase-00-setup-and-database.md#step-6-synthetic-data) |
| SecretStr | Pydantic type that masks a value in `repr()` and logs. | Phase 0, Step 2 |
| SLA | Service-level agreement: promised resolution time per priority. A breach means it was resolved late or is still open past due. | Phase 0, Step 5 |
| Statement timeout | Postgres setting that cancels queries running too long. A role may override its own default. | Phase 0, Step 7 |
| Structured output | Constraining an LLM reply to a JSON schema and validating it. | Phase 0, Step 4 |
| Synthetic data | Fake data generated to look realistic. | Phase 0, Step 6 |
| `timestamptz` | Postgres timestamp type storing an absolute moment with timezone handling. | Phase 0, Step 5 |
