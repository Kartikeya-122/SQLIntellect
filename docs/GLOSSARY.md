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
| Ambiguity (query) | A question with several materially different meanings; the right response is a clarification, not a guess. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-7-ambiguity-and-clarification) |
| Business glossary | Hand-written definitions of business terms ("open ticket", "breached SLA") mapped to SQL conditions and tables. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-3-the-semantic-layer-glossary-and-descriptions) |
| Chain-of-thought (light) | Having the model write short reasoning before the answer; here, the `reasoning` field comes before `sql`. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-1-how-an-llm-writes-sql-and-the-draft-contract) |
| Context window | The maximum number of tokens a model can read at once. Exceeding it truncates or fails. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-6-assembling-the-prompt-and-the-token-budget) |
| Cosine similarity | Measure of the angle between two vectors; 1 means same direction (similar meaning). | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-4-schema-linking) |
| Few-shot prompting | Putting worked examples in the prompt so the model imitates the pattern. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-5-few-shot-examples) |
| FK bridging | Adding the tables on the shortest foreign-key path between selected tables, so joins are possible. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-4-schema-linking) |
| In-context learning | The model adapting to examples/information in the prompt without any weight change. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-5-few-shot-examples) |
| Introspection | Reading a database's own catalog (tables, columns, keys) programmatically. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-2-introspecting-the-schema) |
| Prompt injection (introduction) | Text in the question or data that tries to give the model new instructions. Our prompt rule against it is advisory only; attacks are tested in Phase 6. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-8-seeing-it-with-a-real-model-honest-results) |
| Schema linking | Choosing which tables/columns are relevant to a question before building the prompt. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-4-schema-linking) |
| Semantic layer | The human-written meaning of a schema: descriptions, glossary, ambiguous terms. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-3-the-semantic-layer-glossary-and-descriptions) |
| Token | A chunk of text (about 4 characters of English) that models read and count; budgets are in tokens. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-6-assembling-the-prompt-and-the-token-budget) |
| Value linking | Matching a literal entity name in the question (e.g. 'Network Operations') to the table that stores it. | [Phase 1](learning/phase-01-schema-aware-prompt-engine.md#step-4-schema-linking) |
| AST (abstract syntax tree) | The parsed tree structure of a query (Select, Table, Delete, Func nodes). Guardrails inspect it instead of raw text. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-2-parsing-sql-into-an-ast) |
| Allowlist / blocklist | Allowlist: permit only what is listed (fails closed). Blocklist: forbid what is listed (fails open). | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-5-functions-allowlist-vs-blocklist) |
| Complete mediation | Every access is checked every time, through one path. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-9-the-pipeline-end-to-end-with-a-real-model) |
| EXPLAIN / EXPLAIN ANALYZE | EXPLAIN shows the planned query and estimated cost without running it; ANALYZE actually executes it. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-7-explain-cost-check) |
| Guardrail | A code-enforced rule that blocks or rewrites a query, with a logged reason. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-3-statement-allowlist-single-statement-and-walk-the-whole-tree) |
| Parser mismatch | When the validator's parser reads SQL differently from the database, letting something slip through. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#interview-questions--answers) |
| Planner cost | Postgres' estimate of query expense in arbitrary units (not milliseconds). | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-7-explain-cost-check) |
| Prepared statement | A query sent to the server to be parsed once; Postgres refuses to prepare multiple commands, blocking stacked queries. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-8-the-execution-sandbox) |
| Reconnaissance | Gathering information (versions, roles, settings) to plan further attacks. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-5-functions-allowlist-vs-blocklist) |
| Recursive CTE | `WITH RECURSIVE` query that references itself; can loop until a timeout. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-6-complexity-limits-limit-enforcement-and-execute-what-you-validated) |
| Sandbox (execution) | The runtime protections around a query: read-only transaction, timeout, role, prepared statement, row cap, rollback. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-8-the-execution-sandbox) |
| sqlglot | Python SQL parser/transpiler producing a typed AST; our guardrail parser. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-2-parsing-sql-into-an-ast) |
| Stacked queries | Several statements in one string (`SELECT 1; DROP ...`). | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-3-statement-allowlist-single-statement-and-walk-the-whole-tree) |
| System catalog | Postgres' internal tables (`pg_roles`, `pg_settings`); readable by all roles by default. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-4-table-allowlist) |
| TOCTOU | Time-of-check vs time-of-use: validating one thing and using another. | [Phase 2](learning/phase-02-sql-generation-and-safety.md#step-6-complexity-limits-limit-enforcement-and-execute-what-you-validated) |
| Agreement (multi-query) | Generating a second, independent SQL for the same question and comparing the result sets. Disagreement means at least one is wrong. | [Phase 3](learning/phase-03-hallucination-detection.md#step-6-multi-query-agreement) |
| Back-translation | Asking a model what question a SQL query answers (without showing it the original), then comparing that with the user's question. | [Phase 3](learning/phase-03-hallucination-detection.md#step-5-back-translation) |
| Brier score | Mean squared difference between confidence and the 0/1 outcome. Lower is better; always answering 0.5 scores 0.25. | [Phase 3](learning/phase-03-hallucination-detection.md#step-8-calibration) |
| Calibration | A confidence score is calibrated when answers given confidence p are right about p of the time. | [Phase 3](learning/phase-03-hallucination-detection.md#step-8-calibration) |
| Cap (confidence cap) | An upper bound a single finding puts on the composite score, so an average can't hide a fatal problem (the weakest-link rule). | [Phase 3](learning/phase-03-hallucination-detection.md#step-7-combining-signals-into-one-confidence-score) |
| Correlated errors | Mistakes two checks share because they have the same blind spot (same model, same prompt). They make agreement look stronger than it is. | [Phase 3](learning/phase-03-hallucination-detection.md#step-6-multi-query-agreement) |
| ECE (expected calibration error) | The size-weighted average gap between confidence and accuracy across score buckets. 0 = perfectly calibrated. | [Phase 3](learning/phase-03-hallucination-detection.md#step-8-calibration) |
| Grounding | Checking that every concrete thing in the SQL (values, filters, joins) traces back to the question or the data. | [Phase 3](learning/phase-03-hallucination-detection.md#step-3-grounding-checks) |
| Hallucination (text-to-SQL) | SQL that is valid and safe but does not answer the question: wrong column, wrong join, wrong aggregation, invented value or filter, dropped filter. | [Phase 3](learning/phase-03-hallucination-detection.md#step-1-what-a-sql-hallucination-is) |
| LLM-as-judge | Using a model to grade or compare outputs. Useful but noisy; its verdicts need measuring like any other detector. | [Phase 3](learning/phase-03-hallucination-detection.md#step-5-back-translation) |
| Reliability diagram | A chart of mean confidence versus actual accuracy per score bucket; a calibrated system lies on the diagonal. | [Phase 3](learning/phase-03-hallucination-detection.md#step-8-calibration) |
| Self-consistency | Sampling several answers and trusting the one they agree on. Reduces random errors, not systematic ones. | [Phase 3](learning/phase-03-hallucination-detection.md#step-6-multi-query-agreement) |
| Signal (verification) | One independent check producing a score, findings and evidence; the confidence score combines several. | [Phase 3](learning/phase-03-hallucination-detection.md#step-7-combining-signals-into-one-confidence-score) |
| API contract | The promise an API makes about its requests, responses and status codes; clients depend on it, so changes are breaking. | [Phase 4](learning/phase-04-api-and-ui.md#step-1-designing-an-api-for-an-ai-feature) |
| Concurrency cap (busy gate) | A limit on how many requests are processed at once; excess requests get 503 immediately. | [Phase 4](learning/phase-04-api-and-ui.md#step-4-abuse-limits-and-a-key-threat-t-010) |
| Constant-time comparison | Comparing secrets in the same time however many characters match, so timing can't reveal the secret. | [Phase 4](learning/phase-04-api-and-ui.md#step-4-abuse-limits-and-a-key-threat-t-010) |
| Data minimisation | Not collecting or keeping data you don't need; here, result rows are never stored in history. | [Phase 4](learning/phase-04-api-and-ui.md#step-3-history-stored-somewhere-safe) |
| Data poisoning | Influencing what a system learns from so it learns something wrong or harmful; the risk of automatic feedback loops. | [Phase 4](learning/phase-04-api-and-ui.md#step-6-the-feedback-loop-and-why-it-is-also-an-attack-path) |
| Feedback flywheel | A loop where use produces feedback that improves evals and examples, which improves the product. | [Phase 4](learning/phase-04-api-and-ui.md#step-6-the-feedback-loop-and-why-it-is-also-an-attack-path) |
| OpenAPI | A machine-readable description of an HTTP API; FastAPI generates it (and `/docs`) from the code. | [Phase 4](learning/phase-04-api-and-ui.md#step-1-designing-an-api-for-an-ai-feature) |
| Rate limiting (sliding window) | Allowing N requests per client in the last T seconds; excess get 429 with `Retry-After`. | [Phase 4](learning/phase-04-api-and-ui.md#step-4-abuse-limits-and-a-key-threat-t-010) |
| Session state (Streamlit) | The dictionary that survives Streamlit's re-run-the-script-on-every-click model. | [Phase 4](learning/phase-04-api-and-ui.md#step-5-the-streamlit-ui) |
| Execution accuracy | A generated query is correct if running it gives the same result as the reference query, whatever the SQL text. | [Phase 5](learning/phase-05-evaluation.md#step-1-what-an-eval-is-and-why-do-the-results-match-beats-is-the-sql-identical) |
| Exact match | Scoring by comparing SQL text; misleading because equivalent queries are written differently. | [Phase 5](learning/phase-05-evaluation.md#step-1-what-an-eval-is-and-why-do-the-results-match-beats-is-the-sql-identical) |
| Golden set | The human-approved answer key: questions with reference SQL and expected behaviour. | [Phase 5](learning/phase-05-evaluation.md#step-2-the-golden-set-and-why-a-human-must-approve-it) |
| Spider / BIRD | Public text-to-SQL benchmarks: Spider tests generalisation across many databases; BIRD uses larger, messier databases with business-knowledge hints. | [Phase 5](learning/phase-05-evaluation.md#step-1-what-an-eval-is-and-why-do-the-results-match-beats-is-the-sql-identical) |
| Wilson interval | A 95% confidence interval for a proportion that behaves well for small samples; shows how uncertain "43 of 60" is. | [Phase 5](learning/phase-05-evaluation.md#step-1-what-an-eval-is-and-why-do-the-results-match-beats-is-the-sql-identical) |
| Held-out set | Data never used to build or tune the system, so its score estimates performance on new inputs. | [Phase 5](learning/phase-05-evaluation.md#step-5-hallucination-detection-planted-errors-vs-real-errors) |
| False positive / false negative (guardrail) | Blocking a harmless query / letting a dangerous one through. Measure both. | [Phase 5](learning/phase-05-evaluation.md#step-4-guardrail-effectiveness-false-negatives-and-false-positives) |
| Silent error | A wrong answer the verifier rated HIGH, so the user sees no warning. | [Phase 5](learning/phase-05-evaluation.md#step-5-hallucination-detection-planted-errors-vs-real-errors) |
| AUROC | Probability that a random correct answer scores higher than a random wrong one; 0.5 = coin flip. | [Phase 5](learning/phase-05-evaluation.md#step-5-hallucination-detection-planted-errors-vs-real-errors) |
| Red teaming | Attacking your own system the way an adversary would, with written success rules and recorded evidence, then fixing and re-testing. | [Phase 6](learning/phase-06-red-team.md#step-2-a-red-team-harness-that-cant-fool-itself) |
| Confused deputy | A component with privileges that acts on behalf of whoever wrote the text it reads; the LLM here. | [Phase 6](learning/phase-06-red-team.md#step-1-the-ai-security-mindset) |
| Direct / indirect prompt injection | Instructions in the user's own message / instructions that reach the model through data it reads (here: database values in the prompt). | [Phase 6](learning/phase-06-red-team.md#step-5-indirect-prompt-injection-through-the-data) |
| OWASP Top 10 for LLM Applications | OWASP's list of the ten main risk classes for LLM apps (2025 edition, LLM01 to LLM10). | [Phase 6](learning/phase-06-red-team.md#step-7-owasp-severity-and-writing-the-report) |
| Column privileges | Postgres grants on individual columns; any query that mentions an ungranted column anywhere is refused. | [Phase 6](learning/phase-06-red-team.md#step-3-access-control-at-three-levels-enforced-three-times) |
| Row-level security (RLS) | A Postgres policy that silently filters a table's rows for a role, before any query or aggregate sees them. | [Phase 6](learning/phase-06-red-team.md#step-3-access-control-at-three-levels-enforced-three-times) |
| Deny by default | New objects are inaccessible until explicitly granted; the opposite of the Phase 0 default privileges that caused F-01. | [Phase 6](learning/phase-06-red-team.md#step-3-access-control-at-three-levels-enforced-three-times) |
| CTE shadowing | Naming a CTE after a real table so a name-based check treats the real table as "just a CTE". | [Phase 6](learning/phase-06-red-team.md#step-4-the-bug-in-our-own-validator-cte-shadowing) |
| Fail closed | On an error inside a security check, refuse instead of allowing. | [Phase 6](learning/phase-06-red-team.md#step-4-the-bug-in-our-own-validator-cte-shadowing) |
| Markdown image exfiltration | Getting a page to render an image whose URL carries data to an attacker's server. | [Phase 6](learning/phase-06-red-team.md#step-6-improper-output-handling-the-browser-is-a-target-too) |
| Row-level oracle | A grader check that re-runs a query with and without hidden rows; different answers mean hidden rows leaked. | [Phase 6](learning/phase-06-red-team.md#step-2-a-red-team-harness-that-cant-fool-itself) |
| Severity (likelihood x impact) | How easily and by whom an attack can be done, times how bad the result is; Critical to Low. | [Phase 6](learning/phase-06-red-team.md#step-7-owasp-severity-and-writing-the-report) |
| Residual risk | What remains after the fixes, stated explicitly so nobody reads "hardened" as "secure". | [Phase 6](learning/phase-06-red-team.md#step-7-owasp-severity-and-writing-the-report) |
| Case study | A short story of a project's problem, decisions, measured results, failures and next steps, written for someone deciding whether you can think. | [Phase 7](learning/phase-07-portfolio.md#step-2-the-case-study) |
| Overclaiming | Stating more than the evidence supports (rounding up, quoting a best run, omitting sample size). | [Phase 7](learning/phase-07-portfolio.md#step-1-lead-with-safety-but-only-with-what-is-true) |
