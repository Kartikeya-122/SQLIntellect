# Phase 3: Hallucination detection and confidence

Phase 2 ended with an uncomfortable result. The model wrote SQL that passed every guardrail, ran in the sandbox, returned a tidy table, and was **wrong**: it added a "last 1 month" filter nobody asked for, and rated its own confidence 0.9. Guardrails answer "is this safe to run?". This phase answers a different question: **"is this answer likely to be right, and how sure are we?"**

We build five independent checks, combine them into one confidence score with a visible breakdown, and measure what they catch on deliberately planted wrong SQL.

**Code for this phase:** `src/sqlintellect/verification/` (all of it), `src/sqlintellect/pipeline.py` (wiring), `scripts/hallucination_demo.py`, `evals/planted_hallucinations.json`, `tests/test_verification.py`, `tests/test_verification_integration.py`.

**Run it yourself:**
```bash
uv run python scripts/ask.py "How many open incidents does each team have?"
uv run python scripts/hallucination_demo.py
uv run pytest tests/test_verification.py
```

---

## Step 1: What a SQL hallucination is

### 1. What we are doing
Naming the ways a text-to-SQL model can be wrong while still producing valid, safe SQL, so that each check we build targets a specific failure type.

### 2. The approach and why we chose it
We started from failures we actually observed (Phases 1 and 2) and the standard categories in the text-to-SQL literature, and wrote one planted example of each against our own database (`evals/planted_hallucinations.json`). The alternative, building a generic "is this good?" score first, gives you a number with nothing behind it. Starting from a list of failure types means every check has a job and a test.

### 3. The principles behind the approach
- **You can't detect what you haven't named.** A detection system is a list of failure modes plus a check for each.
- **Valid ≠ correct.** Postgres will happily run SQL that answers a different question. The database is not a correctness oracle.
- **Start from real failures.** Our model's actual mistakes are better guides than imagined ones.

### 4. The topic, taught properly

**Intuition.** Think of a new analyst who is fluent in SQL but new to the company. They don't write broken SQL. They write *plausible* SQL: they pick the column that sounds right, join on the key that looks right, and add a filter they assume you meant. That is exactly what an LLM does. It produces text that is *likely*, and likely is not the same as *correct*.

**The taxonomy, with our planted cases:**

| Type | What goes wrong | Our planted example | Correct → wrong result |
|---|---|---|---|
| Invented value | A literal that doesn't exist in the data | `state = 'open'` (states are new, in_progress, ...) | 853 → 0 |
| Wrong value semantics | A real value with the wrong meaning | "critical" as `priority = 4` (4 is *low*) | 670 → 4,793 |
| Invented filter | A condition nobody asked for | adds `opened_at >= '2026-11-30' - 1 month` | different averages |
| Dropped filter | A requested condition is missing | "in 2026" ignored | 1,963 → 3,011 |
| Wrong join | Joining on a key that doesn't relate the tables | `groups.id = incidents.assigned_to_id` | 125 → 6 for the top team |
| Wrong aggregation | Count instead of rate, sum instead of average | "percentage breached" answered with `count(*)` | 35.3 → 361 |
| Case trap | Matches one spelling of messy data | `department = 'FINANCE'` (most rows say 'Finance') | 181 → 3 |
| Wrong column | A similar-sounding column | agents ranked by `caller_id` instead of `assigned_to_id` | different people |
| Wrong unit | Right column, wrong arithmetic | "hours" computed with `/ 60` | 47.2 → 2,832.8 |
| Wrong time column | Filters or groups by the wrong date | month of `resolved_at` instead of `opened_at` | 11 rows → 12 rows |

**Worked example.** "How many open incidents are there?" The model writes `SELECT count(*) FROM incidents WHERE state = 'open'`. It parses, passes all ten guardrail rules, costs almost nothing, runs in 2 ms, and returns `0`. A user sees "0 open incidents" and believes it. Nothing in Phases 0-2 can catch this, because it is not unsafe. It is a lie with good manners.

**Real code.** Every row in the table is a case in `evals/planted_hallucinations.json`; run them with `scripts/hallucination_demo.py`.

**Common mistakes.**
- Treating "the query ran" as success. Execution success says nothing about meaning.
- Treating "results look reasonable" as success. 4,793 critical incidents looks reasonable if you don't know it should be 670.
- Building one detector for "hallucination" as if it were one thing. Each type needs a different signal (see Step 7's table).

### 5. How to see it working
```bash
uv run python -c "
import json; from sqlintellect.db import readonly_engine; from sqlintellect.guardrails.sandbox import execute
e = readonly_engine()
for c in json.load(open('evals/planted_hallucinations.json'))['cases']:
    print(c['id'], c['type'], execute(e, c['correct']).rows[:1], '->', execute(e, c['wrong']).rows[:1])"
```
Every wrong query runs, and every one returns a different answer.

---

## Step 2: Parsing SQL into checkable facts

### 1. What we are doing
Turning the SQL into a structured list of facts (tables, resolved columns, literal comparisons, time-window predicates, aggregates, GROUP BY, LIMIT, join pairs) that the deterministic checks can reason about.

### 2. The approach and why we chose it
We reuse sqlglot (Phase 2's parser) and walk the tree in `verification/sqlfacts.py`. The alternatives were asking the model what its SQL does, which is the thing we don't trust, or using regexes on SQL text, which breaks on aliases, casing and nesting. A parse tree answers "which columns does this touch?" exactly, in microseconds.

### 3. The principles behind the approach
- **Never ask the suspect for its alibi.** The model's `tables_used` and `columns_used` are claims. The parse tree is evidence.
- **Deterministic first.** Facts from a parser are repeatable, free and unit-testable.
- **Over-inclusive where a mistake is cheap.** An unqualified column is attributed to every table in the query that has that column. A false "yes, it touched `incidents.state`" only costs a missed warning, never a false alarm.

### 4. The topic, taught properly

**Intuition.** Before judging whether a sentence answers a question, you diagram it: subject, verb, object. `sqlfacts` diagrams the SQL.

**Mechanics.**
- *Alias resolution.* `FROM incidents i` maps `i` to `incidents`, so `i.opened_at` becomes `incidents.opened_at`.
- *Literal comparisons.* `col = 'x'`, `col IN ('a','b')`, and `lower(col) = 'x'` (marked case-insensitive) become `Comparison(columns, values, case_insensitive)`.
- *Time windows.* A predicate in WHERE or HAVING that compares a **time-typed column** (possibly inside `EXTRACT`, `date_trunc` or a cast) with a **literal, an interval or the clock**. `resolved_at IS NOT NULL` is not a window: it's a definition. `completed_at > due_at` is not a window either: it compares two columns, not a period.
- *Join pairs.* `JOIN g ON g.id = i.group_id` becomes `("assignment_groups.id", "incidents.group_id")`.

**Worked example.**
```sql
SELECT category, avg(...) FROM incidents
WHERE priority IN (1,2) AND resolved_at IS NOT NULL
  AND opened_at >= DATE '2026-11-30' - INTERVAL '1 month'
GROUP BY category
```
Facts: tables `{incidents}`; comparisons `priority ∈ {1,2}`; time_filters `["opened_at >= CAST('2026-11-30' AS DATE) - INTERVAL '1 MONTH'"]` (the `IS NOT NULL` is correctly *not* there); aggregates `["avg"]`; group_by `["category"]`.

**Real code.** `extract()` in `src/sqlintellect/verification/sqlfacts.py`. The time-window logic:
```python
for clause in [*tree.find_all(exp.Where), *tree.find_all(exp.Having)]:
    for p in clause.find_all(*preds):
        cols = set().union(*(_resolve(c, aliases, facts.tables, schema) for c in p.find_all(exp.Column)))
        if not _is_time_column(cols, schema):
            continue
        has_anchor = any(isinstance(n, (exp.Literal, exp.Interval, *_NOW)) for n in p.walk())
```

**Common mistakes.**
- Using `validation.columns` from Phase 2. That list contains raw names like `i.state`, without alias resolution.
- Calling `resolved_at IS NOT NULL` a time filter, which would make every resolution-time question look like it has an invented window. A unit test pins this down (`test_facts_do_not_mistake_definitions_for_windows`).
- Known limitation: `date_trunc('month', a) = date_trunc('month', b)` contains the literal `'month'` and would count as a window. This is rare, and documented in the code.

### 5. How to see it working
```bash
uv run pytest tests/test_verification.py -k facts -v
```

---

## Step 3: Grounding checks

### 1. What we are doing
Checking that every concrete thing in the SQL traces back to either the **question** or the **data**:
- values exist in the data;
- every time window was requested, and every requested window is present;
- joins follow declared foreign keys;
- "how many" questions aggregate;
- "top 5" means LIMIT 5.

### 2. The approach and why we chose it
These are simple rules in `verification/grounding.py`, each written for a failure we saw or planted. Each comes with a test that it fires and a test that the correct SQL does not trigger it. We chose rules over a learned classifier because we have no training data yet, and because a rule's reason can be shown to the user verbatim ("`state = 'open'` matches no stored value; known values: closed, in_progress, new, on_hold, resolved").

### 3. The principles behind the approach
- **Grounding:** an answer is only as good as its link to evidence. Anything the model "brought from outside" (an invented value, an unrequested filter) is a red flag.
- **Specific, actionable findings** beat vague scores. A user can fix "you probably meant 'Finance', not 'FINANCE'".
- **Precision matters as much as recall.** A detector that cries wolf gets switched off, so every rule has a "does not fire on correct SQL" test.

### 4. The topic, taught properly

**Intuition.** A fact-checker reading a news story asks of each claim: "where did this come from?" Grounding asks it of each literal and each filter.

**The rules, and what they cost to break:**

| Finding | Severity / cap | Example |
|---|---|---|
| `invented_value` | critical, cap 0.4 | `state = 'open'`; `change_type = 'failed'`; `g.name = 'Networking Team'` |
| `wrong_join_key` | major, cap 0.5 | `g.id = i.assigned_to_id` (assigned_to_id references users) |
| `unrequested_time_filter` | major, cap 0.6 | a window when the question has no time word at all |
| `missing_time_filter` | major, cap 0.6 | "in 2026" with no time predicate |
| `missing_aggregation` | major, cap 0.6 | "how many..." answered by listing rows |
| `uses_real_clock` | major, cap 0.7 | `now()`: our data ends 2026-11-30, the real clock doesn't |
| `top_n_mismatch` | minor | "top 5" with LIMIT 10 |
| `undeclared_join` | minor | a join with no FK either way (can be legitimate) |

**Two kinds of time cue.** A question either *mentions time at all* (`TEMPORAL_CUE`: years, months, "last", "since", "recent", ...) or *names a window* (`WINDOW_CUE`: "in 2026", "last 30 days", "this year"). An invented filter is a window in the SQL when the question has **no** time cue. A dropped filter is a window in the question with **no** time predicate in the SQL. "Per month" is grouping, not a window, so it is in neither list.

**Worked example: a bug the tests caught in my own rule.** My first `TEMPORAL_CUE` included "hours". The test built from the real Phase 2 failure, "average resolution time **in hours** ... for high priority incidents", then passed silently, because "hours" counted as a time reference and suppressed the finding. In that sentence "hours" is a *unit*, not a period. I removed it, and the comment in the code explains why.

**Invented values, done carefully.** We only check columns whose values we know: low-cardinality text columns, whose sample values were collected at introspection (Phase 1), and lookup-table names. The comparison is case-sensitive, because Postgres's is. If the case-insensitive version matches, the message says so: `'Network'` → "stored as 'network': comparison is case-sensitive". `lower(department) = 'finance'` is recognised as case-folded and passes.

**Real code.** `check_grounding()` and `check_joins()` in `src/sqlintellect/verification/grounding.py`.

**Common mistakes.**
- Flagging every literal not found in the question. `priority IN (1,2)` comes from the glossary definition of "high priority", not from the question text. We check literals against the **data**, and windows against the **question**.
- Thinking grounding catches wrong-but-real values. `priority = 4` for "critical" is a valid value, so grounding is blind to it (H02 in the results below). That is why other signals exist.
- Forgetting that the case trap (`'FINANCE'`) passes grounding too: the value exists. Only agreement can catch it (Step 6).

### 5. How to see it working
```bash
uv run pytest tests/test_verification.py -k "grounding or join" -v
uv run python scripts/ask.py --sql "SELECT count(*) FROM incidents WHERE state = 'open'"
```
The second command shows the sanity check flagging an empty result. Grounding needs a question, so it runs on `ask`, not on raw SQL.

---

## Step 4: Schema coverage and result sanity checks

### 1. What we are doing
Two more cheap checks:
- **Coverage:** does the SQL touch what the question needs? Using a glossary term or a named entity implies certain columns or tables.
- **Sanity:** does the *result* have a shape that the data could plausibly produce?

### 2. The approach and why we chose it
Coverage reuses Phase 1's schema linking. Linking already decided, deterministically, which glossary terms ("open incident", "breached SLA") and entities ("Network Operations") a question uses. We added `evidence_columns` to each glossary entry (`semantic_layer.py`); for example, "breached SLA" needs `incident_slas.breached` or `incident_slas.due_at`. Sanity looks only at the returned rows. The alternative for coverage, comparing the SQL's tables with the embedding-ranked tables, is too fuzzy: the top-ranked table is often irrelevant.

### 3. The principles behind the approach
- **Re-use decisions already made.** Linking computed expectations, so verification holds the SQL to them.
- **Absence of evidence is not evidence of correctness.** If a question uses no glossary term, coverage reports *not applicable*, not a perfect 1.0. A check with nothing to look at must not raise confidence.
- **Results have shapes.** Wrong SQL often leaves fingerprints: all-NULL columns, negative durations, percentages over 100, dates outside the data's range, duplicate rows after a join.

### 4. The topic, taught properly

**Coverage, worked example.** "How many incidents did Network Operations receive?", answered by the model with `WHERE group_id = 2`. The value hit "Network Operations" pins `assignment_groups`, and the SQL never touches it, so we get `missing_expected_column`. The model hard-coded an id it guessed. It might even be right, but nothing in the SQL proves it.

**Sanity, the fingerprints:**

| Finding | Why it signals a mistake |
|---|---|
| `empty_result` (minor) | usually an invented value or an impossible filter, but sometimes the true answer |
| `all_null_column` (major) | joined on the wrong key, or selected a column from the wrong side of an outer join |
| `null_heavy_column` (minor) | an outer join that rarely matched |
| `negative_value` (major) | a count or duration can't be negative: wrong arithmetic or column order |
| `percentage_out_of_range` (major) | a "rate" of 361 is a count with a misleading name (our H06) |
| `date_out_of_range` (major) | dates outside `data_start..data_as_of` (±31 days): wrong column or epoch arithmetic |
| `duplicate_rows` (minor) | a join fanned out: one incident counted once per related row |

**Real code.** `check_coverage()` in `coverage.py`; `check_results()` in `sanity.py`. `data_start` was added to `SchemaInfo` at introspection (`min(opened_at)`).

**Common mistakes.**
- Making sanity findings block. An empty result can be the true answer ("how many P1 incidents are open?" might really be 0), so sanity findings are minor or major, never a veto.
- Naming-based range checks are heuristics: a column called `rate` is assumed to be a percentage. They are documented as heuristics.
- Coverage only knows what the semantic layer knows. A question without glossary terms gets no coverage check, which is one more reason the glossary matters.

### 5. How to see it working
```bash
uv run pytest tests/test_verification.py -k "coverage or sanity" -v
```

---

## Step 5: Back-translation

### 1. What we are doing
Asking a model to describe in plain English what the SQL returns, **without showing it the user's question**, then asking a second model call to compare that description with the question and list material differences.

### 2. The approach and why we chose it
Two calls in `verification/backtranslate.py`:
1. **Describe (blind).** The prompt contains the SQL, the schema of its tables, and structure parsed from the SQL (grouping, aggregates, time windows). It never contains the question.
2. **Judge.** The prompt contains the question, the description, and the business definitions (so "open = state IN (...)" isn't flagged as a difference). The reply is a list of differences, then a verdict: match (1.0), partial (0.4) or mismatch (0.0). A mismatch is a critical finding (cap 0.5). A partial is a **minor** finding: it lowers the score through its weight but can't cap it alone. It started out as major; Step 9 shows the measurement that changed it.

We rejected scoring by **embedding similarity** between the two questions. We measured why: in a real run, the description of the SQL with the invented one-month window had cosine similarity **0.924** with the original question. Embeddings measure topic; we need meaning down to the filter. The similarity is still recorded in the evidence, so you can see this for yourself.

### 3. The principles behind the approach
- **Independence through blindness.** A describer that sees the question anchors on it and says "yes, this answers it". Blind, it has to report what the SQL actually does.
- **Split hard tasks into easy ones.** "Does this SQL answer this question?" is hard for a 7B model. "Describe this SQL" and "compare two English sentences" are each easier.
- **LLM-as-judge is a detector, not an oracle.** It has false positives and false negatives like any other check, and we measure them.

### 4. The topic, taught properly

**Intuition.** Translation teams check a translation by having someone else translate it *back* without seeing the original. If "the spirit is willing but the flesh is weak" comes back as "the vodka is good but the meat is rotten", something went wrong. The same works for SQL: English → SQL → English, then compare.

**Worked example (real run, recorded in the D-025 decision):**
- Question: "What is the average resolution time in hours by category for high priority incidents?"
- SQL (from qwen2.5:7b): `... WHERE priority IN (1,2) AND resolved_at IS NOT NULL AND opened_at >= DATE '2026-11-30' - INTERVAL '1 month' ...`
- Blind description: "What is the average time in hours to resolve critical and high priority incidents **from the last month**, categorized by incident type?"
- Judge: **partial**. Differences: "The query specifies a time window of the last month, whereas the user did not ask for a time constraint"; plus two noise items ("includes 'critical' incidents" and a pure wording difference).
- Embedding similarity: 0.924.

**Two failures of the describer, and the fix.** First, it once returned "What does this SQL query return?" as its question, which is useless. We added an explicit instruction and an example of the kind of question we want. Second, for the *correct* SQL `WHERE state IN ('new','in_progress','on_hold')` it wrote "...per state?", although there is no GROUP BY. The judge then saw a grouping difference and said "partial": a false alarm. The fix was to give the describer the parsed structure ("grouped by: nothing (one overall result)"). That keeps it blind to the question but anchors it to facts about the SQL.

**What back-translation can't see.** When the SQL text *says* the wrong thing plausibly. `state = 'open'` is described as "open incidents", which matches. `g.id = i.assigned_to_id` is described as "per team", which also matches. The describer translates the SQL faithfully; the SQL is what's wrong. Grounding catches both of these deterministically.

**Real code.**
```python
def check_back_translation(llm, question, sql, schema, tables, glossary) -> Signal:
    back = describe_sql(llm, sql, schema, tables)        # never sees `question`
    verdict = judge(llm, question, back, glossary)
```
`test_back_translation_describer_never_sees_the_question` puts a unique marker in the question and asserts that it is absent from the describer's prompt and present in the judge's.

**Common mistakes.**
- Showing the describer the question, which destroys the independence.
- Using embedding similarity as the score (0.924 for a wrong answer).
- Trusting the judge's every difference. It flagged "critical" even though the glossary says high priority means 1–2, it flagged pure wording, and it treated "between 1 Jan 2026 and 1 Jan 2027" as different from "in 2026". The verdict is useful; the details are noisy, and the false-alarm rate has to be measured (Step 9).

### 5. How to see it working
```bash
uv run python scripts/ask.py "What is the average resolution time in hours by category for high priority incidents?"
```
Look for `back_translated:` and the embedding similarity under `back_translation`.

---

## Step 6: Multi-query agreement

### 1. What we are doing
Generating a **second, independent** SQL for the same question, running it through the same guardrails and sandbox, and comparing the two **result sets**.

### 2. The approach and why we chose it
- *Compare results, not SQL text.* There are many correct ways to write a query (a JOIN vs a subquery, `count(*)` vs `count(id)`). The answer is what matters.
- *Make the second attempt independent.* It gets a different system prompt ("you are working independently as a second analyst"), **no worked SQL examples** to copy from (only the clarify and decline demos), and optionally a different model (`VERIFY_LLM_MODEL`).
- *Tolerant comparison* (`compare_results` in `agreement.py`). It ignores column names, column order, row order, extra columns and float rounding (1% relative or 0.051 absolute). It is strict about values. Columns are matched first as multisets of values, then rows are matched on the mapped columns. If row counts differ (say, one query keeps a NULL group), columns are matched by overlap instead.

### 3. The principles behind the approach
- **Self-consistency.** If independent attempts agree, the answer is more likely right; if they disagree, at least one is wrong.
- **Independence is the whole point.** Agreement between two copies of the same reasoning proves little. Self-consistency reduces *random* errors, not *systematic* ones.
- **The verifier's output is untrusted too.** The second SQL is LLM output, so it goes through `_guarded_run` like everything else (`test_verifiers_second_query_goes_through_guardrails` feeds it a `DELETE`).

### 4. The topic, taught properly

**Intuition.** Two accountants work through the same books separately. If they get the same total, you relax. If they trained together and use the same wrong spreadsheet template, they'll agree on the same wrong total, and their agreement means nothing. Independence is what turns agreement into evidence.

**We saw correlated errors live.** With qwen2.5:7b for both attempts, the *second* attempt also added a month window (`opened_at::DATE >= '2026-11-01'`). Both attempts shared the same date hint in the prompt and made the same mistake. Agreement only partly disagreed because the two windows differed slightly. With **llama3.1:8b** as the second model, the second attempt did *not* add the window, so the disagreement was clear. But the model swap on our 6 GB GPU cost about 68 s for that one check (the total question took 96 s).

**Scoring:**

| Outcome | Score | Finding |
|---|---|---|
| identical results, different SQL | 1.0 | |
| identical results, identical SQL text | 0.9 | agreement without independence is weaker evidence |
| same values, one query has extra columns | 0.95 | |
| partial: every column has a counterpart, ≥ half the rows line up | 0.5 × rows matched | minor |
| different | < 0.5 | major, cap 0.6 |
| second attempt asks for clarification | 0.5 | minor |
| second attempt declines | 0.3 | major, cap 0.6 |
| second attempt blocked or errors | not applicable | |
| different, but the second attempt has its own grounding problems | 0.5 | minor `alternative_unreliable` |

**Check the checker.** Disagreement says *one* of the two answers is wrong, not *which*. In Run A of the planted experiment (Step 9), most false alarms were cases where the primary answer was right and the **second attempt** was wrong: it invented a month window, or forgot to aggregate. So the second attempt's SQL now goes through the grounding check too. If it has its own major problems, the disagreement is explained by it, and agreement becomes uninformative (0.5) instead of condemning a correct answer.

**A bug in my own comparison, found by a real run.** Comparing the window and no-window answers, the 6 category names matched while every average differed. My first version called this "partial: 6 of 6 rows agree on 1/2 columns". That's wrong: matching *keys* with different *measures* means two different answers. The rule now says "partial" only if every column has a counterpart; otherwise the answers are "different". `test_agree_same_keys_different_measure_is_different` is built from that run.

**Real code.**
```python
second = run_sql(alt.sql, "llm")  # the SAME guardrails as any other LLM SQL
cmp = compare_results(primary.execution, second.execution)
same_sql = _normalise_sql(alt.sql) == _normalise_sql(primary.validation.sql_in)
score = round(cmp.score * (0.9 if same_sql else 1.0), 3)
```

**Common mistakes.**
- Comparing SQL strings: false disagreement on every rewrite.
- Exact float comparison: `ROUND(x, 1)` against unrounded `x` looks like disagreement.
- Assuming agreement means correctness. Both attempts can share a blind spot.
- Executing the second SQL without guardrails because "it's our own verifier".
- Treating disagreement as proof that the *primary* is wrong. A weaker second attempt produces disagreements that are its own fault.

### 5. How to see it working
```bash
uv run pytest tests/test_verification.py -k agree -v
uv run python scripts/ask.py --verify-model llama3.1:8b "What is the average resolution time in hours by category for high priority incidents?"
```

---

## Step 7: Combining signals into one confidence score

### 1. What we are doing
Turning five signals into one number and a band (high ≥ 0.8, medium ≥ 0.5, low < 0.5, or "unverified"), and keeping the breakdown visible.

### 2. The approach and why we chose it
```
composite = min( weighted mean of the APPLICABLE signals , every finding's cap ,
                 0.45 if ≥2 signals have major findings , 0.79 if too little evidence ran )
```
The weights are agreement 0.30, back-translation 0.25, grounding 0.20, coverage 0.15 and sanity 0.10, renormalised over the checks that could run. The model's own confidence is shown with weight 0.

Why not a plain average? Because an average is an "on the whole" number. Take `state = 'open'`: grounding *proves* that no row matches, while coverage, sanity and back-translation all look fine. Their average is above 0.8, and that is a lie. The cap makes the worst finding bound the score.

### 3. The principles behind the approach
- **Weakest link.** One proof of wrongness outweighs any amount of "looks fine".
- **Corroboration.** Two independent checks each finding a major problem is stronger evidence than either alone. It's the agreement principle applied to the doubts.
- **Not applicable ≠ pass.** Checks that couldn't run are excluded, and the remaining weights are renormalised.
- **Thin evidence can't be high.** User-typed SQL has no question, so only sanity can run. Its score is capped at 0.79 ("medium") however clean the result looks.
- **Explainability.** Every score comes with which signals ran, their weights, their findings, and which finding capped it.

### 4. The topic, taught properly

**Worked example (real run, before the prompt fix, llama3.1:8b as the second model).** For the "average resolution time ... high priority" question with the invented window:

| Signal | Score | Weight | Finding |
|---|---|---|---|
| grounding | 0.60 | 0.20 | unrequested_time_filter (major, cap 0.6) |
| coverage | 1.00 | 0.15 | |
| sanity | 1.00 | 0.10 | |
| back_translation | 0.40 | 0.25 | partial (major, cap 0.75 at the time; now minor, see Step 9) |
| agreement | 0.25 | 0.30 | recorded as "partial" (minor); under the corrected rule from Step 6 it is "different" (major, cap 0.6) |

The weighted mean was 0.545, and the score was capped to **0.45 (LOW)** by `corroborated_problems`: grounding and back-translation each had a major finding. The model's self-report: 0.9. One run earlier (qwen as the second model, before the corroboration rule existed), the same wrong answer scored **0.57 (medium)**, although three checks were each flagging a problem. That's why the corroboration rule exists.

**Why the weights are what they are, and why that's not good enough yet.** They are *priors*: agreement is weighted most because a truly independent attempt checks everything at once; sanity least because plausible-looking wrong numbers pass it. But "0.8" does not yet mean "right 80% of the time". That requires calibration (Step 8) on a labelled set, which is Phase 5.

**Real code.** `combine()` in `src/sqlintellect/verification/confidence.py`; `ConfidenceReport` in `models.py` keeps `weighted_mean` beside `score`, so the effect of a cap is visible.

**Common mistakes.**
- Showing one number with no breakdown. Users can't act on "0.62".
- Letting the model's self-report into the score. It said 0.9 for wrong SQL.
- Presenting uncalibrated scores as probabilities. We present *bands*, and say the number is for ranking until Phase 5.

### 5. How to see it working
```bash
uv run pytest tests/test_verification.py -k combine -v
uv run python scripts/ask.py --sql "SELECT count(*) FROM incidents"   # capped by insufficient_evidence
```

---

## Step 8: Calibration

### 1. What we are doing
Building the tools to check whether confidence scores mean what they say: reliability bins, expected calibration error (ECE) and Brier score (`verification/calibration.py`).

### 2. The approach and why we chose it
These are standard, simple formulas, written in about 60 lines with no dependencies and unit-tested on hand-computed cases. We apply them to the planted experiment now (Step 9) only as a *demonstration*: n = 24 is far too small to calibrate on. Phase 5 runs them on the 60+ question golden set and adjusts the weights.

### 3. The principles behind the approach
- **A score is a promise.** "0.8" promises that answers like this are right about 80% of the time. Calibration checks the promise.
- **You need labelled outcomes.** Calibration is measured against ground truth, never assumed.
- **Discrimination vs calibration.** A score can *rank* well (wrong answers score lower than right ones) while being *miscalibrated* (all scores too high). Both matter, and they are measured differently.

### 4. The topic, taught properly

**Intuition.** A weather forecaster who says "70% chance of rain" is calibrated if it rains on about 70% of those days. One who says 90% every day and is right half the time is overconfident. That's exactly what our model's self-report looks like.

**Mechanics.**
- *Reliability bins:* split scores into buckets (0–0.2, …, 0.8–1.0). Per bucket, compare the mean confidence with the fraction actually correct.
- *ECE* = Σ (bucket size / n) × |mean confidence − accuracy|. If everything says 0.9 and half is right, ECE = 0.4.
- *Brier* = mean of (confidence − outcome)², with outcome 1 if correct, 0 if not. Always saying 0.5 scores 0.25. Perfect scores 0.

**Worked example (from the unit test).** Ten answers at 0.9 with 9 correct, plus ten at 0.1 with 1 correct, gives ECE = 0: each bucket's confidence equals its accuracy. Ten answers at 0.9 with 5 correct gives ECE = 0.4.

**How Phase 5 will calibrate.** Score every golden-set answer, label it right or wrong by execution accuracy, plot the reliability bins, then adjust: re-weight signals by how well each separates right from wrong, or fit a simple mapping from score to probability (Platt scaling or isotonic regression) on one half and test on the other.

**Common mistakes.**
- Calibrating and evaluating on the same examples (overfitting the mapping).
- Reporting ECE on tiny samples as if it were a measurement.
- Thinking a high average score means good calibration.

### 5. How to see it working
```bash
uv run pytest tests/test_verification.py -k "calibration or brier" -v
```

---

## Step 9: Seeing it work with real models (honest results)

### 1. What we are doing
Running the whole verifier with real local models on the 12 planted cases (24 runs: each case's correct SQL and its wrong SQL), and on live questions. We record what it catches, what it wrongly flags, and what it costs.

### 2. The approach and why we chose it
`scripts/hallucination_demo.py` runs each SQL through the real pipeline (guardrails → sandbox → verifier) with the real LLM for back-translation and agreement. It counts a wrong SQL as **caught** if it scores below "high" (< 0.8), and a correct SQL as a **false alarm** if it scores below "high". It writes everything to `evals/results/`. We ran two configurations: qwen2.5:7b for both attempts, and qwen2.5:7b primary with llama3.1:8b as the second model.

We ran it **twice**:
- **Run A:** the verifier as first designed.
- **Run B:** after three changes that Run A's failures motivated:
  1. fixed a timestamp-vs-date comparison bug;
  2. "check the checker" (D-030);
  3. the judge's "partial" verdict downgraded to minor.

Because Run B was tuned on the same 12 cases, **Run B's numbers are optimistic by construction** (D-031). Phase 5 measures on cases these detectors have never seen.

### 3. The principles behind the approach
- **Measure false alarms as carefully as detections.** A detector that flags everything has 100% detection and is useless.
- **Report the run you didn't like.** Run A is in the repo, next to Run B.
- **Small n is a demonstration, not a measurement.** Every number below comes from 12 cases.

### 4. The topic, taught properly

**The results** (files: `evals/results/phase3_runA_*.json|.log`, `evals/results/phase3_runB_*.json`):

| Run | Second model | Wrong caught (< 0.8) | Wrong scored "low" | Correct falsely flagged | Mean score, correct | Mean score, wrong | Brier | ECE (5 bins) |
|---|---|---|---|---|---|---|---|---|
| A | qwen2.5:7b | 12/12 | 10/12 | **8/12** | 0.704 | 0.453 | 0.170 | 0.137 |
| A | llama3.1:8b | 12/12 | 11/12 | **8/12** | 0.729 | 0.441 | 0.153 | 0.214 |
| B | qwen2.5:7b | 10/12 | 7/12 | 2/12 | 0.857 | 0.532 | 0.173 | 0.195 |
| B | llama3.1:8b | 11/12 | 9/12 | 4/12 | 0.810 | 0.497 | 0.161 | 0.162 |

**Which signal caught what** (Run B, qwen as second model; counts are cases with a major or critical finding from that signal):

| Signal | Wrong SQL flagged | Correct SQL flagged |
|---|---|---|
| grounding | 5/12 | **0/12** |
| coverage | 2/12 | **0/12** |
| sanity | 1/12 | **0/12** |
| back-translation | 2/12 | 0/12 (Run A: 5/12) |
| agreement | 7/12 | 1/12 (Run A: 6/12) |

**What Run A taught us.** Detection was perfect, and 8 of 12 correct answers were flagged as well, which is useless in practice. I looked at every false alarm:
- **One was my bug.** One query returned `date_trunc` timestamps and the other returned dates, so the same months compared as different.
- **Five were the judge.** It said "partial" because "between 1 Jan 2026 and 1 Jan 2027" was worded differently from "in 2026", or because "critical and high" sounded different from "high priority", even though it had the definitions.
- **Most agreement false alarms were the second attempt's fault.** It invented month windows (again), forgot to aggregate, fell into the `'Finance'` case trap, or miscomputed the rate. Disagreement only says *one* answer is wrong, and here it was the second one.

**What Run B costs.** False alarms fell from 8/12 to 2/12, and two wrong answers got through with qwen as the second model:
- **H07, the case trap** (`department = 'FINANCE'`, 3 rows instead of 181). The second attempt wrote `department = 'finance' OR department = 'Finance'`. That returns 178, close to right, but grounding correctly flagged `'finance'` as a non-existent value. So "check the checker" discounted a disagreement that was actually informative. Nothing else can see this error, because `'FINANCE'` is a real value.
- **H11, the wrong unit** (hours computed with `/ 60`: 2,832.8 "hours"). The second attempt forgot to aggregate, so it was discounted, and the blind describer read `/ 60` without noticing that it gives minutes, not hours. No deterministic check knows units.

**Three things these numbers say:**
1. **The deterministic checks never cried wolf.** Grounding, coverage and sanity together flagged 0 of 12 correct answers in every run, and caught 7 of the 12 wrong ones between them. They're cheap, explainable and precise, but blind to plausible wrong values.
2. **The LLM checks are where both recall and noise come from.** Agreement caught errors nothing else could: the wrong priority value (H02), and in Run A the wrong unit (H11). It also produced most false alarms, because **a 7B model's second attempt is often wrong**. Of the three live questions timed below, in two the second attempt was the flawed one (an invented window, an invented value), and in the third it kept an extra row for unrouted incidents.
3. **A different second model helped detection, not noise.** In Run B llama caught one more wrong answer (11 vs 10) and raised two more false alarms (4 vs 2). It took 492 s for the run, against 168 s with qwen.

**Run-to-run variation.** The models run at temperature 0, but the second attempt's SQL still changed between Run A and Run B for some questions. That's GPU non-determinism; the prompts were identical. So the same configuration can give different counts on a rerun, which is one more reason n = 12 is a demonstration.

**Latency (live, model already loaded, qwen for both attempts).** Three end-to-end questions took 21.8 s, 23.5 s and 15.5 s. Back-translation took 1.6–2.2 s and agreement 6.4–10.4 s; the three deterministic checks took under 1 ms combined. With llama as the second model, one question took 96 s, 68 s of it for the agreement check (model swapping on a 6 GB GPU).

**The prompt fix (D-028).** Before: qwen added a "last 1 month" window to the resolution-time question in 2 of 2 runs, and dropped "in 2026" in Phase 1. After adding one system-prompt rule, the window was gone in 2 of 2 runs and the 2026 filter was kept in 1 of 1. The detector found the problem, and the generator got fixed.

**Calibration, read carefully.** Brier 0.15–0.17 and ECE 0.14–0.21 on 24 runs. With five bins and 24 points, some bins hold two or three runs, so ECE here is very noisy. What we *can* say is that the score **discriminates**: wrong answers average 0.44–0.53 and correct ones 0.70–0.86 in every run. It is not yet calibrated; "0.82" does not mean 82%. Phase 5.

### 5. How to see it working
```bash
uv run python scripts/hallucination_demo.py --tag myrun                          # ~3-8 min
uv run python scripts/hallucination_demo.py --tag myrun --verify-model llama3.1:8b   # ~8-10 min
uv run python scripts/ask.py "How many users are in the Finance department?"
```
Your counts may differ by a case or two from the tables above (see "run-to-run variation"). The JSON files keep every signal's score, summary and timing, plus the back-translated question and the second attempt's SQL for each run.

---

## Interview Questions & Answers

### Concept questions

**Q1. What is a hallucination in text-to-SQL, and how is it different from a SQL error?**
A SQL error is when the query doesn't run: bad syntax, a missing column. Postgres tells you immediately. A hallucination is SQL that runs perfectly and answers a different question: a wrong column, a wrong join, an invented value, a filter nobody asked for, or a dropped one. The database can't catch it, because nothing is invalid. That makes hallucinations more dangerous than errors: an error is visible, while a hallucination looks like an answer.

**Q2. Name the main types of SQL hallucination.**
I group them into six: wrong columns (ranking agents by caller instead of assignee), wrong joins (joining on a key that doesn't relate the tables), wrong aggregation (a count where a rate was asked), invented values (`state = 'open'` when no such state exists), invented filters (an unrequested time window), and dropped filters (ignoring "in 2026"). Two subtler ones are wrong units, like dividing seconds by 60 and calling it hours, and messy-data traps like matching only the uppercase spelling of a department. Each type needs a different detector, which is why we built several.

**Q3. What is back-translation, and why must the describer not see the question?**
Back-translation turns the SQL back into English and compares it with the user's question. If the describer sees the question, it anchors on it and tends to say "this answers your question", reading the intent into the SQL. Kept blind, it has to describe what the SQL actually does, including the "last month" filter nobody asked for. A separate call then compares the two English questions, which is an easier task than comparing SQL with English directly.

**Q4. What is self-consistency, and what are its limits?**
Self-consistency means solving the same problem several times and trusting the answer the attempts agree on. It works because random mistakes rarely repeat the same way. Its limit is systematic errors: if every attempt shares the same prompt, model and blind spot, they agree on the same wrong answer. We saw that live, when both qwen attempts added the same invented month window. So agreement is only strong evidence when the attempts are genuinely independent.

**Q5. Why is independent agreement such a strong signal?**
For two independent attempts to agree on a wrong answer, they have to make the *same* mistake, and for independent processes that's unlikely. Their agreement multiplies the evidence; it doesn't just add to it. The key word is independent: a different prompt, different examples, ideally a different model. In our run, llama3.1:8b didn't make qwen's mistake, so the disagreement exposed it.

**Q6. Why compare result sets instead of SQL text?**
There are many correct ways to write the same query: a join or a subquery, `count(*)` or `count(id)`, different aliases. Comparing text would report disagreement on every harmless rewrite. What the user cares about is the answer, so we compare rows, tolerating column names, column order, row order, extra columns and float rounding, but not different values.

**Q7. Why not use embedding similarity to compare the questions?**
Embeddings capture topic, not precise meaning. We measured it: the question with an invented one-month window had cosine similarity 0.924 to the original. As vectors they're nearly the same; as answers they're different. So we record the similarity as evidence but score with a judge that lists concrete differences.

**Q8. What does it mean for a confidence score to be calibrated?**
A score is calibrated if, among all answers given about 0.8, about 80% are actually correct. You check it with a labelled set: bucket the scores and compare average confidence with actual accuracy per bucket, which is a reliability diagram. ECE summarises the gaps, and the Brier score measures squared error against the 0/1 outcomes. Our weights are hand-set priors for now; Phase 5 measures calibration on the golden set.

**Q9. Why shouldn't you trust a model's self-reported confidence?**
LLMs are generally poorly calibrated about their own outputs; they tend to sound sure. In our run, the model reported 0.9 for SQL with an invented filter. Its confidence is generated text like everything else, with no access to whether the answer is right. We show it next to our score for contrast, with weight zero.

**Q10. What is LLM-as-judge, and what are its weaknesses?**
It's using a model to grade or compare outputs, here to compare the user's question with the back-translated one. It catches meaning-level differences rules can't express. But it's noisy: ours flagged "critical" as a difference even though the business definition of high priority includes priority 1, and it flagged a pure wording change. So we treat the judge as one detector among several and measure its false-alarm rate like any other check.

### Project questions

**Q11. Walk me through what happens after a query executes.**
The verifier parses the SQL into facts: tables, resolved columns, literal comparisons, time windows, joins, aggregates. Three deterministic checks run on those facts and on the result rows (grounding, coverage, sanity) in milliseconds. Then back-translation makes two LLM calls, a blind description and a judge. Agreement generates a second SQL with a different prompt and runs it through the same guardrails and sandbox, then compares the result sets. The combiner turns all of this into a score, a band and a per-signal breakdown attached to the result.

**Q12. How do you combine the signals into one number?**
A weighted mean over the checks that could actually run, with weights renormalised, then bounded by caps. Each serious finding caps the score; an invented value caps it at 0.4, for example. If two or more independent checks find major problems, the score is capped at 0.45. If the checks that ran carry less than half the total weight, it can't reach "high". The model's self-report is displayed but never counted.

**Q13. Why caps instead of just a weighted average?**
An average lets four clean signals outvote one that proves the answer wrong. With `state = 'open'`, grounding proves that no row matches, while coverage, sanity and even back-translation look fine, and the average would still say "high". The cap implements the weakest-link rule: one proof of wrongness bounds the score, whatever else looks fine.

**Q14. What does your grounding check catch, and what can't it see?**
It catches invented values (literals not in the column's known values, case-sensitive like Postgres), joins on a foreign key that points to a different table, time windows nobody asked for, requested windows that are missing, "how many" answered without aggregating, and top-N mismatches. It can't see wrong-but-real values: `priority = 4` for "critical" is a valid value, so grounding passes it. That's exactly the gap agreement covers.

**Q15. Give an example where your detector improved the generator.**
Grounding kept flagging `unrequested_time_filter` on the same question. Looking at the prompt, the "today's date is 2026-11-30 (use it for last month...)" line was priming the model to add windows. I added one rule to the system prompt: filter by date only when the question names a period. Two re-runs of the failing question had no window, and the "in 2026" question, which used to drop its filter, kept it. The detector stays in place, because prompt rules are advisory.

**Q16. How did you make sure the verifier itself can't be used to run unsafe SQL?**
The second attempt in the agreement check is LLM output, so it goes through the exact same `_guarded_run` path: parser rules, cost check, read-only sandbox. An integration test scripts the second attempt to return `DELETE FROM incidents`. The incident count is unchanged, the agreement signal is marked not applicable with "blocked" in its summary, and the user still gets the primary answer.

**Q17. What did your measurements show? Be honest about the limits.**
On 12 planted cases, the first design caught all 12 wrong answers but also flagged 8 of 12 correct ones, so it was useless in practice. Looking at each false alarm, the causes were a comparison bug, a noisy judge, and a second attempt that was itself wrong. After fixing those, false alarms dropped to 2 of 12, and 2 wrong answers slipped through: a case trap and a wrong unit. The deterministic checks never flagged a correct answer in any run. The important caveat is that the second run was tuned on the same 12 cases, so those numbers are optimistic. The held-out measurement is Phase 5.

### Harder follow-ups

**Q18. Your planted set was used while you built the detectors. Isn't that overfitting?**
Yes, partly. After seeing two planted cases I added the foreign-key join check and the parsed-structure hint for the describer, so the numbers on this set are development numbers and likely optimistic. I stopped tuning before the full run and say so in the doc. The honest measurement needs held-out cases, which is Phase 5: a 60+ question golden set and newly written planted errors the detectors have never seen.

**Q19. If both attempts in agreement come from the same model, what's the agreement signal really worth?**
Less than it looks. Same model and similar prompts mean correlated errors, and we saw both qwen attempts add the same invented window. We reduce the correlation by removing the worked examples and changing the system prompt, and we discount identical SQL text to 0.9. The real fix is a different model, which on our hardware cost about 68 s of model swapping per question. So the default trades evidence strength for latency, and the doc shows both configurations measured.

**Q20. How would you calibrate these scores properly?**
Run the full pipeline on a labelled set, label each answer right or wrong by execution accuracy, and plot reliability bins. I'd check discrimination first, meaning whether each signal separates right from wrong; that tells you how to re-weight. Then I'd fit a monotone mapping from score to probability, such as isotonic regression or Platt scaling, on one half of the set and evaluate ECE and Brier on the other. I'd recalibrate whenever the model or the prompt changes, because calibration is a property of the whole system.

**Q21. Verification turned a few-second answer into 15-25 seconds locally. How would you make it practical?**
First, it's tiered: the deterministic checks cost milliseconds, and the expensive ones could run only when they matter, for example when grounding is clean but the question is high-stakes, or asynchronously after showing the result marked "verifying". Second, with a hosted model the three extra calls would take seconds and could run in parallel, because describing and generating the second attempt are independent. Third, caching: the second attempt depends only on the question, so repeated questions reuse it. I'd still keep at least one LLM signal for anything shown as "high confidence".

**Q22. Why doesn't verification block low-confidence answers?**
Because it's a probability, not a proof. A low score often means "check this", and sometimes the answer is right; an empty result can be the true answer. Blocking on a noisy signal would hide good answers and train users to ignore the system. Safety is the hard gate, and correctness is a visible warning: the UI will show the band, the findings and the SQL so the user can judge.
