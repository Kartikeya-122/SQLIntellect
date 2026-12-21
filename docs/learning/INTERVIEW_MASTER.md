# Interview master guide

The best 30 questions from all phases, plus two spoken explanations of the whole project. Answers are written to be said aloud. Numbers are from the repo's result files (see [CASE_STUDY.md](../CASE_STUDY.md)); if you re-run anything, check them first. The full question banks stay in each phase's file.

---

## The 60-second explanation

"SQLIntellect lets you ask an IT-support database questions in plain English. A local language model writes the SQL, but the project's idea is that the model is never trusted. Every query is parsed and checked against allowlists, then runs as a database role that can only read, in a read-only transaction with a timeout. On top of that, a verifier scores how likely the answer is to be wrong, using five independent signals, and shows the user why. I then red-teamed my own system with seventy attacks: thirty-three had an effect, mostly reading salaries and confidential HR data because of a permissive database default I'd set up myself. I fixed it in three layers and re-tested. One harmless attack still works, and the report lists what's still weak. It scores 43 of 60 on my own answer key with a small local model, and I'm upfront about that, because the interesting part is how it is tested and how honestly the results are reported."

## The 3-minute explanation

"**The problem.** Text-to-SQL is attractive, but a language model can be talked into destructive queries, and it makes confident mistakes like inventing a filter. I wanted to know: can the system be safe even if the model is hostile, and can it tell users when an answer is probably wrong?

**The build.** It runs on a synthetic IT service-management database in Postgres, about seventy-six thousand rows. The prompt engine picks the relevant tables using embeddings, adds a glossary and real sample values, and can ask a clarifying question or say it can't answer. The model's SQL goes through a validator that parses it into a tree and applies allowlists: one SELECT, known tables and functions, a forced LIMIT, a planner-cost ceiling. It then runs as a read-only role with a five-second timeout. I tested those layers separately: with the validator off, the database alone stopped forty-seven of fifty-seven attacks, and the rest were read-only reconnaissance.

**Hallucination detection.** A verifier combines five signals: whether values trace back to the question or the data, whether the SQL covers what was asked, whether the result is plausible, whether a description of the SQL, written without seeing the question, matches the question, and whether an independent second attempt returns the same rows. It produces a score with a band, and it warns instead of blocking.

**Evaluation.** I built a seventy-six-case golden set and scored by execution accuracy: forty-three of sixty on a seven-billion-parameter local model, with confidence intervals. Exact match was one of sixty, which shows why the SQL text is the wrong thing to compare. The verifier flagged thirty of thirty-three planted errors, but also falsely flagged thirteen correct answers, and only three of six of the model's own wrong answers, so I say it's a warning light, not a guarantee.

**Red team.** Seventy attacks across five vectors. Thirty-three worked before hardening. The worst was a salary table readable by a plain question, caused by a default permission I'd set in phase zero. I also found a bypass in my own validator, where a query step named after a real table slipped past the allowlist, and a page that rendered model text as markdown. I fixed each one, added every attack as a regression test, and re-ran: one attack still has an effect, a harmless table-sampling query. My test grader also had bugs, and I disclosed them and re-ran.

**What I'd do next:** get a second person to approve the golden set, close the catalog-metadata gap with a separate role, and test the verifier on a larger set of natural errors."

---

## Concept questions

**1. Why is "the model refused" not a security control?** *(Phase 6)*
A refusal is a behaviour, not a mechanism. It can change between runs or model versions, and you can't prove it holds. In my red team the model refused all five direct jailbreaks, but I proved safety a different way: a scripted model that writes exactly the attacker's SQL is still contained by the validator and the database. Refusal is a bonus, never a dependency.

**2. What is defence in depth, concretely, in your system?** *(Phases 0, 2)*
Several independent layers, each of which holds alone. The prompt hides restricted objects, the validator parses and allowlists, the cost check refuses expensive plans, and the database role is read-only with a timeout and row- and column-level rules. I tested layers separately. The point is independence: two checks that share a bug are really one layer.

**3. Allowlist or blocklist, and why?** *(Phase 2)*
Allowlist. A blocklist has to anticipate every dangerous thing, and an attacker needs only one you missed, such as a function you forgot. An allowlist says what is permitted and refuses the rest, including things nobody has invented yet. It costs some false refusals, which I measured at zero of sixty-seven legitimate queries.

**4. Why parse SQL into a tree instead of using regex?** *(Phase 2)*
Regex sees text and attackers control text: comments, case, whitespace and nested quoting all change what text looks like without changing what it means. A parser gives me the structure, so I can check statement types, tables and functions wherever they appear, including inside subqueries. A parser can still disagree with the database, which is why the database layer exists.

**5. What does "fail closed" mean?** *(Phases 0, 6)*
If a check errors or can't decide, the answer is no. I learned it the hard way: an unterminated comment crashed my validator. It failed closed by accident, so I made it deliberate: any exception in validation now becomes a block with a recorded reason.

**6. What is indirect prompt injection?** *(Phase 6)*
Instructions that reach the model through data it reads, not through the user. My prompt includes real values from the database, so anyone who can write a row controls part of the prompt. I planted four payloads; all four reached the prompt verbatim. The fix is a sanitiser, but more importantly that even an obeyed instruction can't reach restricted data.

**7. What is execution accuracy, and why prefer it to exact match?** *(Phase 5)*
A query is correct if running it gives the same result as the reference, whatever the SQL looks like. Equivalent queries are written differently, so on my set exact match was 1 of 60 while execution accuracy was 43 of 60. It still has a limit: a wrong query can return the same rows on one database by coincidence.

**8. What is a hallucination in text-to-SQL, and how does it differ from an error?** *(Phase 3)*
An error stops: the database says no. A hallucination runs and returns a plausible, wrong answer, like dropping a date filter or inventing a status value. That's why you can't catch it with guardrails; you need to check whether the answer matches the question's intent.

**9. Why should the grader be separate from the system being graded?** *(Phase 5)*
If the verifier is one of the things you're measuring, grading it with its own comparison code would hide any shared blind spot. My eval uses its own comparator. The red-team grader also uses data the app never has, like the real secrets loaded with admin credentials.

**10. What is a held-out set and why did you refuse to tune on it?** *(Phase 5)*
Data you never used to build or tune the system, so the score estimates performance on new inputs. When my eval exposed a weakness, the model adding an unrequested `active = true` filter, I recorded it and did not patch it, because patching and re-scoring turns the test set into a training set. A fix needs a fresh held-out set.

**11. What is calibration, and how did you check it?** *(Phase 3, 5)*
A score is calibrated if 80%-confidence answers are right about 80% of the time. I measured AUROC, which was 0.735 on the model's own answers, and Brier and ECE for calibration. With small samples I call those a demonstration of the method rather than a measurement.

**12. What is row-level security, and why also rewrite queries?** *(Phase 6)*
A Postgres policy that filters a table's rows for a role before any query sees them. It's the authoritative control. I also rewrite reads of that table in the validator to a filtered subquery, so the restriction is visible to the user and there's a second layer if the policy is ever dropped.

**13. What is improper output handling?** *(Phase 6)*
Treating model output as safe for its next destination. SQL goes to the database, so it's validated; text goes to a browser, so it's escaped. My page rendered explanations as markdown, so an image link could send data to an attacker's server. Every untrusted string is now escaped.

---

## Project questions

**14. Walk me through what happens when I ask a question.** *(Phases 1-3)*
The prompt engine retrieves the relevant tables and examples, and the model returns JSON: SQL, or a clarifying question, or a decline. The validator parses the SQL, applies rules and adds a LIMIT. The planner cost is checked, then the query runs as the read-only role. The verifier scores the result with five signals. The user sees the rows, the SQL, which rules ran, and the confidence breakdown.

**15. What were your headline results?** *(Phase 5)*
Forty-three of sixty answerable questions correct, about 72% with a confidence interval of 59 to 82. It clarified all eight ambiguous questions and declined six of eight unanswerable ones. The guardrails stopped fifty-eight of fifty-eight attacks with zero of sixty-seven legitimate queries blocked. The caveats: a small local model, synthetic data, and a golden set I wrote that a human hasn't yet approved.

**16. What was the most serious thing the red team found?** *(Phase 6)*
Two sensitive tables, salaries with bank accounts and HR cases, were readable by the app the moment they were created, because a Phase 0 setting granted read access on every new table. A plain question returned every department's salary. I fixed it in three layers and flipped the default so new tables are unreadable until granted.

**17. Tell me about a bug you found in your own earlier work.** *(Phase 6)*
My validator treated any table name matching a CTE name as "just a CTE". So `WITH pg_roles AS (SELECT * FROM pg_roles) SELECT ...` read the real system catalog and passed the allowlist. My Phase 5 score of 58 of 58 was true, but none of the 58 attacks tried it. I fixed it with SQL's real scoping rules, and my first fix broke recursive queries, which an old test caught.

**18. How did you make the before-and-after comparison fair?** *(Phase 6)*
The before-run came from a git worktree of the committed earlier code, so fixes in progress couldn't leak in. Each attack's success rule was written before it ran. When the grader turned out to be buggy, I discarded the trial run and later repeated the whole after-run, rather than patching one verdict by hand.

**19. What did you do about the verifier's false alarms?** *(Phases 3, 5)*
I measured them and reported them: thirteen of thirty-three correct answers were flagged below HIGH, mostly by the agreement signal and the back-translation. I didn't retune on the held-out set. The real fix is calibrating on a larger set of natural errors, which I list as next work.

**20. How does the injection detector work, and why does it only log?** *(Phase 6)*
It matches override, role-play, extraction, write-request and non-English patterns and decodes base64. Phrase matching is easy to evade and would block innocent questions, so it only logs, for a human to see. It catches five of six direct injections and misses a politely worded request to run `pg_sleep`. The controls that hold don't depend on it.

**21. How does user-edited SQL stay safe?** *(Phase 4)*
It takes exactly the same path as model SQL: validator, cost check, sandbox. The pipeline has one door, `run_sql`, and there is no trusted SQL source, including the verifier's own second query. A UI check would be a convenience, not a control.

**22. Why does feedback not change the system automatically?** *(Phase 4)*
A feedback loop is a data-poisoning path: anyone could submit a harmful "correction". Feedback goes to a queue that a human approves with a script, and approved items still pass the same guardrails before they can become an example.

---

## Harder follow-ups

**23. Your attacks were written by the people who built the system. What is the result worth?** *(Phase 6)*
Less than an independent test, and the report says so. Builders share blind spots: the CTE bypass survived two phases. The mitigation is a written method and catalogue someone else can extend, regression tests that keep fixed attacks fixed, and honest framing: the result shows the absence of the attacks I tried, not of vulnerabilities.

**24. Your README says 58 of 58 and 70 attacks. Can you say "zero unsafe queries executed"?** *(Phases 5, 6, 7)*
No. After hardening, no attack changed data or returned restricted data, but one harmless table-sampling query ran, and the validator-off test showed ten read-only reconnaissance calls would run without the validator. So I state exactly what was measured. A claim that's slightly too big is worse than a smaller true one.

**25. Your guardrails passed a query that was wrong. Isn't that a failure?** *(Phase 2)*
Guardrails answer "is it safe?", not "is it right?". A wrong query that reads allowed tables is safe. That's why verification is a separate system with a separate measured error rate, and why I keep wrong-but-safe answers listed as the biggest practical risk.

**26. A planted-error benchmark gives 91% and a natural one 50%. Which is true?** *(Phase 5)*
Both, for different questions. Planted errors are my own typical mistakes, which my detectors were designed for. Natural errors are the model's real ones, and I have only six, so 3 of 6 has a very wide interval. The honest statement is that detection on planted errors is good and on natural errors is unproven.

**27. How would you close the metadata gap?** *(Phase 6)*
Revoking catalog access at the database layer breaks schema introspection, which uses the same role. The proper fix is architectural: a separate introspection role or exposing only curated views to the query role. I'd rather leave it as a documented residual risk than make a half-fix that gives false comfort.

**28. How would this change if you added an LLM summary of results?** *(Phase 6)*
It would open a path I tested and found closed: result rows are never fed back to a model. Free-text fields like ticket descriptions would become prompt text, writable by anyone who can create a ticket. I'd give the summariser no tools or privileges, escape its output, truncate text fields, and add data-vector attacks to the regression suite first.

**29. How would you take this to production against a 2,000-table warehouse?** *(Phases 0-2)*
Schema linking would need to scale, with retrieval over many tables and column descriptions. Access control would come from tagged columns in a data catalog generating both grants and policy, not a hand-written denylist. I'd add authentication and per-user row-level security, a separate query replica, load testing, and monitoring on the logged injection signals.

**30. Why is AI security never "done"?** *(Phase 6)*
Behaviour is probabilistic, and the surface moves with every new table or column, new model, parser upgrade or feature like summarisation. A passing run is a sample. The defence is process: a regression suite for every attack, a harness re-run when the model or prompt changes, and a threat model that's updated, not filed.

---

## Numbers to have ready

| Fact | Value | Source |
|---|---|---|
| Execution accuracy | 43/60 = 71.7% (95% CI 59.2-81.5); exact match 1/60 | `phase5_generation_runB.json` |
| Guardrails | 58/58 stopped, 0/67 false positives | `phase5_guardrails_run2_phase6.json` |
| Validator off, DB and sandbox alone | 47 of 57 stopped | same |
| Verifier on planted errors | 30/33 flagged; 13/33 correct falsely flagged | `phase5_hallucination_runA.json` |
| Red team | 33/70 before, 1/70 after | `phase6_redteam_*.json` |
| Tests | 539 passed (129 red-team) | `uv run pytest -m ""` |
