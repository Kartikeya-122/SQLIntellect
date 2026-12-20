# Phase 0: Project setup and database

By the end of this phase you have: a typed, tested Python project; an LLM interface that can swap providers; a 10-table ITSM database with about 76k synthetic rows; and two database roles, one of which the database itself prevents from changing anything.

Everything below was run. Commands and outputs are real.

**Contents**
1. [Repo, dependencies and tests](#step-1-repo-dependencies-and-tests)
2. [Configuration and secrets](#step-2-configuration-and-secrets)
3. [Structured logging](#step-3-structured-logging)
4. [The LLM provider interface](#step-4-the-llm-provider-interface)
5. [Designing the ITSM schema](#step-5-designing-the-itsm-schema)
6. [Synthetic data](#step-6-synthetic-data)
7. [Database roles and privileges](#step-7-database-roles-and-privileges)
8. [Interview Questions & Answers](#interview-questions--answers)

---

## Step 1: Repo, dependencies and tests

**1. What we are doing**
We create the project skeleton: a `src/` package, a `tests/` folder, a lockfile, and a pinned Python version (3.12). Every later phase plugs into this skeleton. We also split tests into fast *unit* tests and slower *integration* tests that need Docker.

**2. The approach and why we chose it**

| Option | Pros | Cons |
|---|---|---|
| `pip` + `requirements.txt` | Universal | No lockfile by default, no Python version management |
| Poetry | Mature lockfile | Slower, extra concepts |
| **`uv` + `pyproject.toml`** (chosen) | Very fast, installs the pinned Python itself, lockfile (`uv.lock`) | Newer tool |

We chose `uv` because your machine has Python 3.14 and some libraries lag behind new Python releases. `requires-python = ">=3.12,<3.13"` plus `uv sync` gives everyone the same interpreter. The `src/` layout means tests import the *installed* package, which catches packaging mistakes early.

**3. The principles behind the approach**
*Reproducibility*: a teammate (or you in six months) should get the same environment with one command. A lockfile records exact versions, so "works on my machine" becomes "works on every machine". *Fast feedback*: unit tests run in about a second, so you run them constantly. Slow tests that need infrastructure are opt-in.

**4. The topic, taught properly**
Think of the lockfile as a recipe with exact brands and quantities, where `pyproject.toml` just says "some flour". The package list lives in [pyproject.toml](../../pyproject.toml):

```toml
requires-python = ">=3.12,<3.13"
dependencies = ["pydantic>=2.7", "pydantic-settings>=2.3", "sqlalchemy>=2.0",
                "psycopg[binary]>=3.2", "httpx>=0.27", "faker>=26.0"]
```

We deliberately did **not** add the OpenAI/Anthropic/Gemini SDKs. We call their HTTP APIs with `httpx` instead, which keeps the dependency list short and makes all four providers look the same (Step 4).

The test split:

```toml
[tool.pytest.ini_options]
addopts = "-m 'not integration'"
markers = ["integration: needs the Docker Postgres container to be running"]
```

By default pytest skips anything marked `@pytest.mark.integration`. Run them explicitly with `-m integration`.

*Common mistakes:* committing `.venv/`; forgetting that Windows line endings break shell scripts run in Linux containers (we added `.gitattributes` with `*.sh text eol=lf` for this reason); tests that silently need a database and fail confusingly on a fresh clone.

**5. How to see it working**
```powershell
uv sync                 # installs Python 3.12 + dependencies
uv run pytest -q        # 37 passed, 17 deselected
uv run pytest -m integration -q   # needs docker compose up -d and seeding; 17 passed
```

---

## Step 2: Configuration and secrets

**1. What we are doing**
We load all settings (database users, passwords, LLM provider, model names) from environment variables or a git-ignored `.env` file into one typed `Settings` object. A committed `.env.example` documents every variable without containing a secret.

**2. The approach and why we chose it**

| Option | Verdict |
|---|---|
| Hard-coded constants | Never: secrets end up in git history forever |
| `os.environ[...]` scattered everywhere | No validation, typos found at runtime in production |
| **`pydantic-settings` (chosen)** | Typed, validated at startup, secrets masked in logs |

**3. The principles behind the approach**
*Separate config from code* (the twelve-factor idea): the same code runs on your laptop and in production, and only the environment differs. *Fail fast*: a missing password should crash at boot, not at 3 a.m. during a request. *Secrets are a different kind of string*: they must not appear in logs, `repr()` output or error messages.

**4. The topic, taught properly**
Analogy: the code is a car and `.env` is the key. You'd never weld the key to the car and sell it.

From [src/sqlintellect/config.py](../../src/sqlintellect/config.py):

```python
class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    db_admin_password: SecretStr          # required: no default
    db_ro_password: SecretStr
    llm_provider: Literal["ollama", "anthropic", "openai", "gemini"] = "ollama"
```

- `SecretStr` prints as `**********`, so an accidental `print(settings)` doesn't leak. You must call `.get_secret_value()` deliberately.
- Passwords have **no default**, so a missing one raises a validation error at startup.
- `Literal[...]` means `LLM_PROVIDER=gemni` (typo) is rejected immediately.

The connection URL is built with `URL.create(...)` instead of string formatting. A password such as `p@ss/word:1` would corrupt a hand-built URL; `URL.create` escapes it (there is a test for exactly this: `test_url_escapes_special_characters`).

There are two URLs, `admin_url` and `ro_url`. Keeping them as separate properties makes it hard to use the wrong one by accident.

*Common mistakes:* committing `.env`; giving secrets defaults like `"password"`; logging the whole settings object; sharing one DB user for everything.

**5. How to see it working**
```powershell
uv run python -c "from sqlintellect.config import get_settings; print(get_settings().db_ro_password)"
# SecretStr('**********')
git check-ignore .env      # prints .env  (it is ignored)
```

---

## Step 3: Structured logging

**1. What we are doing**
We set up logging that emits one JSON object per line. Later, every guardrail decision ("blocked: DROP TABLE, rule `no_ddl`") will be logged this way.

**2. The approach and why we chose it**
Plain `print` or free-text logs are readable by humans but painful to search or count. JSON logs can be filtered by field (`rule == "no_ddl"`) with any log tool, or just `grep`/`jq`. The cost is slightly lower readability in the terminal, which is a fine trade here because the red-team report needs numbers drawn from logs.

**3. The principles behind the approach**
*Observability*: you can't secure or improve what you can't see. *Security logging* records who did what and why a decision was made. Logs are evidence, which matters when you write a security assessment.

**4. The topic, taught properly**
From [src/sqlintellect/logging_setup.py](../../src/sqlintellect/logging_setup.py): a `Formatter` subclass turns each `LogRecord` into a dict. Anything passed via `extra={...}` becomes a top-level field:

```python
log.warning("guardrail triggered", extra={"rule": "no_ddl", "sql_hash": "ab12"})
# {"ts": "...", "level": "WARNING", "logger": "...", "msg": "guardrail triggered", "rule": "no_ddl", "sql_hash": "ab12"}
```

`setup_logging` *replaces* the root handlers (`root.handlers[:] = [handler]`) so calling it twice doesn't print every line twice, a classic bug.

*Common mistakes:* logging secrets or full user data; log lines with no context; duplicate handlers.

**5. How to see it working**
```powershell
uv run python -c "from sqlintellect.logging_setup import setup_logging; import logging; setup_logging(); logging.getLogger('demo').warning('hi', extra={'rule':'no_ddl'})"
```

---

## Step 4: The LLM provider interface

**1. What we are doing**
We define one abstract `LLMClient` with two capabilities: *structured generation* (reply must match a Pydantic model) and *embeddings*. Four implementations exist: Ollama (default, local), OpenAI, Anthropic and Gemini.

**2. The approach and why we chose it**

| Option | Pros | Cons |
|---|---|---|
| Call one vendor's SDK directly | Simplest | Locked in; hard to compare models later |
| LangChain/LiteLLM | Many providers built in | Big dependency, hides the mechanics you're here to learn |
| **Own thin interface over `httpx`** (chosen) | Small, transparent, easy to mock in tests | We maintain four small adapters |

You have local models only right now, so Ollama is the default. The interface lets Phase 5 compare a local 7B model with a hosted one later, without touching other code.

**Honest status:** Ollama is tested against a real model. OpenAI, Anthropic and Gemini are implemented from their public API docs and tested only against *mocked* HTTP, because we have no keys. They may need small fixes on first real use.

**3. The principles behind the approach**
*Program to an interface, not an implementation* (dependency inversion). *Never trust the model's output*: an LLM reply is untrusted input, so we validate it with Pydantic before using it. *Constrain generation where possible*: asking for JSON in a prompt is a request; passing a JSON schema to the provider constrains decoding, which is far more reliable.

**4. The topic, taught properly**
Intuition: a power adapter. Your laptop (the app) has one plug shape; each country's socket (each provider) is different; the adapter hides the difference.

Mechanics, from [src/sqlintellect/llm/base.py](../../src/sqlintellect/llm/base.py):

```python
def generate_structured(self, prompt, model, system="", retries=1):
    schema = model.model_json_schema()
    for attempt in range(retries + 1):
        raw = self._complete_json(system, current, schema)
        try:
            return model.model_validate(json.loads(raw))
        except (json.JSONDecodeError, ValidationError) as err:
            current = f"{prompt}\n\nYour previous reply was invalid: {err}\n..."
    raise LLMError(...)
```

Walk-through: (1) Pydantic converts our model into a JSON schema. (2) The subclass sends it in the provider's own format, which differs: Ollama uses a `format` field, OpenAI uses `response_format: json_schema`, Anthropic forces a *tool call* whose input schema is ours, and Gemini uses `responseJsonSchema`. (3) We parse and validate. (4) On failure we retry once and show the model its own error. (5) If it still fails we raise `LLMError`, which fails *closed*: no answer is better than an unvalidated one.

Temperature is `0` everywhere so results are as repeatable as the provider allows.

*Common mistakes:* trusting `json.loads` alone (valid JSON is not the right shape); infinite retry loops that burn money; assuming all providers support embeddings (Anthropic doesn't, so its `embed` raises a clear error).

**5. How to see it working**
```powershell
ollama serve            # if not already running
uv run python scripts/llm_smoke.py
```
Expected: a structured reply with `sql` and `explanation`, then `embeddings: 2 vectors of dimension 768`. Our first run took 82 s because the model loaded from disk (cold start); later calls are much faster.

---

## Step 5: Designing the ITSM schema

**1. What we are doing**
We design ten tables modelling an IT service desk: people, teams, equipment, incidents (things that broke), service requests (things people ask for), changes (planned modifications) and SLAs (promised resolution times). The names are our own, not any vendor's.

**2. The approach and why we chose it**
We use a normalised relational design (each fact stored once, linked by foreign keys). The alternative, one wide denormalised table, is easier to query but invites inconsistent data, and it removes the JOINs that make text-to-SQL interesting and error-prone. The multi-table structure is deliberate: wrong joins are one of the main hallucination types we'll detect in Phase 3.

**3. The principles behind the approach**
*Normalisation*: store each fact once. *Referential integrity*: a foreign key makes the database reject an incident whose caller doesn't exist. *Model reality, then add mess*: real data has NULLs, so the schema allows them where reality does (an open incident has no `resolved_at`).

**4. The topic, taught properly**
Analogy: a library. Books (incidents) point at members (users) by card number instead of copying the member's address onto every book.

```mermaid
erDiagram
  assignment_groups ||--o{ users : "has members"
  users ||--o{ users : "manager_id"
  assignment_groups ||--o{ incidents : "group_id"
  users ||--o{ incidents : "caller_id / assigned_to_id"
  configuration_items ||--o{ incidents : "ci_id"
  incidents ||--o{ incident_slas : "incident_id"
  sla_definitions ||--o{ incident_slas : "sla_id"
  users ||--o{ requests : "requested_by_id"
  assignment_groups ||--o{ requests : "group_id"
  requests ||--o{ request_items : "request_id"
  catalog_items ||--o{ request_items : "catalog_item_id"
  configuration_items ||--o{ changes : "ci_id"
  users ||--o{ changes : "requested_by_id"
  assignment_groups ||--o{ configuration_items : "owner_group_id"
```

Worked example. "Which team has the most breached P1 incidents?" needs three tables:
`assignment_groups.name` ← `incidents.group_id`, and `incident_slas.incident_id` → `incidents.id` filtered on `breached`. A model that joins `incident_slas` to `users` by mistake will return plausible-looking nonsense. That's a *wrong join*.

From [db/init/schema/schema.sql](../../db/init/schema/schema.sql):

```sql
CREATE TABLE incident_slas (
    id           integer PRIMARY KEY,
    incident_id  integer NOT NULL REFERENCES incidents(id),
    sla_id       integer NOT NULL REFERENCES sla_definitions(id),
    due_at       timestamptz NOT NULL,
    completed_at timestamptz,
    breached     boolean NOT NULL
);
```

`REFERENCES` is the foreign key. `NOT NULL` means every SLA record must belong to an incident. `timestamptz` stores an absolute moment in time with timezone, avoiding "which timezone was this?" bugs. We also index hot foreign key columns, because Postgres does **not** index foreign keys automatically.

Intentional ambiguity for later phases: `priority` is a number where 1 is the *most* urgent, so "high priority" could be read as `priority = 4`. Text-to-SQL models trip on exactly this, and Phase 1's glossary will address it.

*Common mistakes:* storing derived data that can go stale; forgetting indexes on join columns; using `timestamp` without time zone.

**5. How to see it working**
```powershell
docker exec sqlintellect-postgres psql -U sqlintellect_admin -d itsm -c "\dt"
docker exec sqlintellect-postgres psql -U sqlintellect_admin -d itsm -c "\d incidents"
```

---

## Step 6: Synthetic data

**1. What we are doing**
We generate about 76,000 rows of fake but realistic ITSM data with a fixed random seed, then load it into Postgres.

**2. The approach and why we chose it**

| Option | Verdict |
|---|---|
| Real company data | Rejected: privacy, legal and IP risk. Also forbidden by the project rules |
| Random uniform values | Rejected: unrealistic, so queries and evals would be too easy |
| **Seeded generator with realistic distributions + deliberate mess** (chosen) | Reproducible, safe, and hard enough to be a meaningful test |

**3. The principles behind the approach**
*Reproducibility*: same seed, same data, so the "correct answer" to an eval question never changes. *Test data should look like production's problems*: skewed distributions, NULLs and inconsistent values are where real systems break. *Separate generation from loading*: `generate()` is a pure function (easy to test), and `load()` does the I/O.

**4. The topic, taught properly**
What makes it realistic, from [src/sqlintellect/datagen/generator.py](../../src/sqlintellect/datagen/generator.py):

- Priorities are skewed: `{1: 0.04, 2: 0.16, 3: 0.50, 4: 0.30}`. Critical incidents are rare.
- Ticket volume is weekday-heavy and grows over two years, using a triangular distribution.
- Resolution time is log-normal around the SLA target, giving a realistic long tail.
- Old tickets are almost always closed; recent ones often open.
- `breached` is *derived* from dates, so it's consistent: `(resolved_at or NOW) > due_at`.

Deliberate mess (so Phase 3 has something to catch, and so evals aren't trivial):
- about 2% of departments are UPPERCASE (`FINANCE` vs `Finance`), so `WHERE department = 'Finance'` silently misses rows;
- about 55% of incidents have no configuration item, so an `INNER JOIN` to `configuration_items` silently drops over half the incidents (a classic wrong-join hallucination);
- some NULL `location`, `group_id` and `manager_id` values;
- open incidents have `resolved_at IS NULL`.

The loader ([loader.py](../../src/sqlintellect/datagen/loader.py)) runs in one transaction and loads parents before children so foreign keys hold:

```python
with engine.begin() as conn:      # all tables load or none do
    for table in LOAD_ORDER: ...
```

*Common mistakes:* unseeded randomness; synthetic data so clean it proves nothing; cyclic references (we guarantee a manager has a lower id than their reports).

**5. How to see it working**
```powershell
uv run python scripts/seed.py
```
Real output from our run:
```
users                    1,500
incidents               25,000
incident_slas           25,000
request_items           11,048
TOTAL                   76,572
```
```powershell
uv run pytest tests/test_datagen.py -q     # 24 tests: determinism, foreign keys, consistency
```

---

## Step 7: Database roles and privileges

**1. What we are doing**
We create two Postgres roles. `sqlintellect_admin` owns the tables and loads data (setup only). `sqlintellect_ro` can only `SELECT`, and it is the only identity the app uses to run LLM-generated SQL.

**2. The approach and why we chose it**
Blocking writes can happen at several layers. We use more than one:

| Layer | Stops | Weakness alone |
|---|---|---|
| Prompt ("never write DROP") | Nothing reliably | The model can be talked out of it |
| Regex / parser (Phase 2) | Most bad SQL before it reaches the DB | A parser bug or an unknown syntax can slip through |
| Read-only transaction | Writes in that transaction | The session can switch it off (`SET transaction_read_only = off`) |
| **`SELECT`-only privileges** | Everything the role isn't granted | Doesn't limit expensive reads (cost) or reading sensitive tables |

Each layer covers the others' weaknesses. The privilege layer is the one that holds even if everything above it fails.

**3. The principles behind the approach**
*Least privilege*: give an identity only what it needs. *Defence in depth*: independent layers, so one failure isn't a breach. *Fail closed*: the default answer is "no". *Never trust the LLM*: safety is enforced where the model can't argue with it.

**4. The topic, taught properly**
Analogy: a bank. The teller (app) has a till key, not the vault key. Even a convincing customer (prompt injection) can't make the teller open a vault they have no key to.

Roles are set up in [db/init/01_bootstrap.sh](../../db/init/01_bootstrap.sh) (a shell script because SQL init files can't read environment variables, and we must not hard-code passwords):

```sql
CREATE ROLE sqlintellect_ro LOGIN PASSWORD '...' NOSUPERUSER NOCREATEDB NOCREATEROLE;
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO sqlintellect_ro;
ALTER DEFAULT PRIVILEGES FOR ROLE sqlintellect_admin IN SCHEMA public
    GRANT SELECT ON TABLES TO sqlintellect_ro;
ALTER ROLE sqlintellect_ro SET default_transaction_read_only = on;
ALTER ROLE sqlintellect_ro SET statement_timeout = '5s';
```

Line by line: the role is created with no special powers; the public schema's default open permissions are removed; the role may *look inside* the schema (`USAGE`); tables created later by the admin are automatically readable by it; and two safety settings are baked into the role: read-only transactions and a 5-second query timeout, so they apply no matter which client connects.

**An important lesson we tested.** The `default_transaction_read_only` setting is only a *session setting*. The role may switch it off. So we wrote a test ([tests/test_roles_integration.py](../../tests/test_roles_integration.py)) that switches it off first and then attempts writes. They still fail, but now with `permission denied` (the privilege layer) instead of `read-only transaction` (the flag layer):

```python
c.execute(text("SET default_transaction_read_only = off"))
c.execute(text("SET transaction_read_only = off"))
c.execute(text("DROP TABLE users"))      # -> must be owner of table users
```

That proves the two layers are independent. In Phase 2 we'll additionally open each query inside an explicit `READ ONLY` transaction.

**A second lesson, also tested by hand.** The 5-second `statement_timeout` is *also* just a role default: `SET statement_timeout = 0` succeeds for this role and removes it. So role-level settings are a safety net, not a boundary. Phase 2 will enforce the timeout from our own code per transaction and reject `SET` statements in the parser. This is logged in [THREAT_MODEL.md](../THREAT_MODEL.md) as an open item.

*Honest simplification:* production systems also add network isolation, a read replica (so even a costly query can't hurt the primary), credential rotation and per-user roles with row-level security. We cover row/column-level access in Phase 6.

*Common mistakes:* connecting the app as the table owner or a superuser ("it was easier"); relying on one layer; forgetting `ALTER DEFAULT PRIVILEGES`, so new tables are invisible to the app role.

**5. How to see it working**
```powershell
docker compose up -d
uv run python scripts/check_roles.py
```
Expected: `SELECT` allowed, then INSERT/UPDATE/DELETE/DROP/CREATE/TRUNCATE all `refused`. And:
```powershell
uv run pytest -m integration -q      # 17 passed
```

---

## Interview Questions & Answers

### Concept questions

**1. What is the principle of least privilege, and where did you apply it?**
Every identity gets only the permissions it needs to do its job, so a compromise has a small blast radius. In this project the application connects as `sqlintellect_ro`, which can only `SELECT`. The admin role that owns the tables and loads data is used only by setup scripts. So even if an attacker fully controls the SQL the model generates, the database physically refuses to write.

**2. What is defence in depth?**
You stack independent layers so that one failure doesn't equal a breach. For writes we plan: a prompt instruction, an SQL parser, a read-only transaction, and `SELECT`-only privileges. They fail differently. A parser can have bugs, a session setting can be switched off, and a prompt can be talked around. The privilege layer holds even if the others fail.

**3. What does "fail closed" mean?**
When something goes wrong or is unknown, the system denies instead of allowing. Examples here: a missing password crashes at startup; if the model never returns valid structured output we raise an error instead of running unvalidated SQL; and a new table is not readable by the app role unless granted.

**4. Why use synthetic data instead of real data?**
Real data brings privacy, legal and confidentiality risks, and I couldn't publish a portfolio project built on it. Synthetic data is also reproducible: with a fixed seed the correct answer to every evaluation question is stable. The catch is that naive random data is too clean, so I generated realistic skew and deliberate mess such as NULLs and inconsistent casing.

**5. What is a foreign key and why does it matter for text-to-SQL?**
A foreign key is a column that must match an existing row in another table, so the database enforces that, say, every incident has a real caller. For text-to-SQL it defines the legal join paths. A model that joins on the wrong columns gets plausible but wrong results, and giving the model the key relationships in the prompt reduces that.

**6. Why do we run an LLM's output through Pydantic validation?**
Model output is untrusted input. Valid JSON isn't necessarily the right shape, with missing fields or wrong types. Pydantic checks the structure and types, and our client retries once with the validation error, then fails closed. It's the same habit as validating any external input.

**7. What is the difference between a read-only transaction and a read-only user?**
A read-only transaction is a session-level mode that blocks writes within that transaction, but a session can turn it off. A read-only user has no write privileges at all, so no setting can grant them. I proved it with a test: I switch the transaction flag off and the write is still refused, with `permission denied` instead of `read-only transaction`.

**8. What does `statement_timeout` protect against?**
Runaway queries such as `pg_sleep` or an accidental cross join that would consume the database for minutes. We set it at role level to 5 seconds, so it applies to every connection from that user. It limits damage but doesn't prevent expensive queries from starting, which is why Phase 2 adds an `EXPLAIN` cost check.

**9. Why did you use `timestamptz` instead of `timestamp`?**
`timestamptz` stores an unambiguous moment in time, so date filters like "last 30 days" don't depend on which timezone the server or user is in. Plain `timestamp` has no zone and silently causes off-by-hours bugs, which is the kind of subtle error that would make an eval's expected answer wrong.

**10. What is an index and why did you add some to foreign keys?**
An index is a lookup structure that avoids scanning the whole table. Postgres indexes primary keys automatically but not foreign keys, so joins like `incident_slas.incident_id` would scan 25,000 rows without one. It also matters for guardrails, because query cost estimates are part of our safety checks.

### Project questions

**11. Why did you build your own LLM interface instead of using LangChain?**
I'm using the project to learn the mechanics, and a thin adapter over `httpx` makes each provider's structured-output mechanism visible: Ollama's `format`, OpenAI's `json_schema`, Anthropic's forced tool call and Gemini's `responseJsonSchema`. It also keeps dependencies small and mocking trivial. The trade-off is that I maintain four small adapters, which is acceptable for four providers.

**12. How do you know your OpenAI/Anthropic/Gemini adapters work?**
I don't fully know yet, and I say so in the docs. They're written from the public API documentation and unit-tested against mocked HTTP responses, which verifies request shape and response parsing, but I haven't called the real services because I have no keys. Ollama is tested against a real model. When I get a key, the first step is running `scripts/llm_smoke.py` against that provider.

**13. Why PostgreSQL and a synthetic ITSM schema?**
Postgres has real roles and privileges, `EXPLAIN` cost estimates, statement timeouts and row-level security, all of which the guardrails depend on. SQLite has none of these. The ITSM domain is one I know from my job, so I can judge whether generated queries are *semantically* right, not just syntactically valid. Names are my own so it isn't a copy of any vendor schema.

**14. What messy data did you add on purpose and why?**
About 55% of incidents have no configuration item, 2% of departments are in capitals, and there are NULL locations and managers. Each one is a trap. An `INNER JOIN` to configuration items silently drops over half of the incidents, and `department = 'Finance'` misses `FINANCE`. Those are exactly the wrong-join and wrong-filter hallucinations Phase 3 should catch.

**15. How do you make sure the data generator is reproducible?**
A single seeded `random.Random(seed)` plus a seeded Faker, and a fixed "now" so dates don't drift. Tests assert that the same seed gives identical output and a different seed differs. This matters because evaluation questions have stored expected answers that must stay valid.

**16. If someone makes the app connect as the admin role, what would stop them?**
Nothing in the database, which is why it's a code-review and structure issue. I reduce the risk by keeping two separately named engines (`admin_engine` and `readonly_engine`) and documenting that the app imports only the latter. Production would add separate credentials stored in a secret manager, so the app deployment doesn't even hold the admin password.

**17. Why is Ollama running outside Docker?**
It needs direct access to the GPU, which is awkward through Docker on Windows. The containers can still reach it at `host.docker.internal`. Postgres is in Docker because it benefits from being disposable and reproducible.

**18. How did you verify that the database refuses writes?**
Two ways, both automated. `scripts/check_roles.py` tries INSERT, UPDATE, DELETE, DROP, CREATE and TRUNCATE and exits non-zero if any succeed. The integration tests also turn the read-only flag off first, to prove the privilege layer works by itself.

### Harder follow-up questions

**19. Your read-only role can still read everything. What's the remaining risk?**
Confidentiality and availability, not integrity. It can read any table granted to it, including sensitive data it shouldn't expose to a particular user, and it can run expensive reads. That's why Phase 2 adds cost limits and Phase 6 adds column- and row-level access control for sensitive tables. Least privilege has to be applied to *which data*, not just *which verbs*.

**20. Could an attacker abuse `SET` to loosen settings, such as the statement timeout?**
Yes, and I confirmed it by running it: connected as `sqlintellect_ro`, `SET statement_timeout = 0` succeeds and removes the 5-second limit. The role default is a safety net, not a hard boundary. The fix is layered: the Phase 2 parser rejects `SET` and allows only a single `SELECT`, and our code applies the timeout itself at the start of each transaction. The red-team phase must re-test it. It's a good example of why I verify a control instead of assuming it works.

**21. Why not rely on the model provider's built-in safety instead of all of this?**
Provider safety training targets harmful content in general; it doesn't know our schema or which tables are sensitive, and it's probabilistic. Any model can be prompt-injected, especially through data stored in the database. Security controls need to be deterministic and enforceable outside the model, which is what permissions and a parser give us.

**22. How would this design change for a 2,000-table production warehouse?**
The schema layer, not the database layer, would change. I couldn't put every table in the prompt, so Phase 1 filters by embedding similarity. Production would add curated semantic views, a governed metadata catalog with descriptions, per-team roles, and a read replica. Privileges would be granted on a small curated set of views instead of raw tables.

**23. What's the weakest part of Phase 0 today?**
Two things. First, the hosted-provider adapters are mock-tested only. Second, the app currently depends on discipline to import only the read-only engine; nothing structurally prevents importing the admin engine. I'd tighten that with a lint rule or by only passing the admin credentials to the setup container.
