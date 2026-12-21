# Phase 7: Portfolio polish

No new system code. This phase turns six phases of work into something a stranger can understand, check and trust in five minutes, without overselling it. The skill being taught is **honest technical communication**: claims that survive someone re-running them.

**Deliverables:** the safety block at the top of [README.md](../../README.md), [CASE_STUDY.md](../CASE_STUDY.md), [DEMO_SCRIPT.md](../DEMO_SCRIPT.md), [INTERVIEW_MASTER.md](INTERVIEW_MASTER.md).

---

## Step 1: Lead with safety, but only with what is true

### 1. What we are doing
Writing the README's headline: what the attacks showed, with the source for each number.

### 2. The approach and why we chose it
The spec suggested the line "zero unsafe queries executed across N attack cases", *only if true*. It is not literally true here: one red-team query (`TABLESAMPLE`) ran, and with the validator off ten read-only reconnaissance calls executed. So the README says what was measured: 58 guardrail attacks all stopped with 0 of 67 legitimate queries blocked; 33 of 70 red-team attacks had an effect before hardening and 1 after; the database was unchanged; and, in plain words, none changed data and (after hardening) none returned restricted data. It also says plainly that the attack lists were written by the builder.

### 3. The principles behind the approach
- **Every number has a file and a command.** A reader can re-run it.
- **State the claim you can defend, not the one that sounds best.** A reviewer who finds one overstated sentence discounts the rest.
- **Lead with the strongest *true* fact, then the caveats** in the same place, not three screens down.

### 4. The topic, taught properly
**Intuition.** A reference you can't check is worth nothing; a modest claim that checks out is worth more than a big one that doesn't.

**Worked example.**

| Draft | Problem | Final |
|---|---|---|
| "Zero unsafe queries executed" | One harmless query did run | "None changed data; after hardening, none returned restricted data; one harmless `TABLESAMPLE` ran" |
| "43/60 = 72% accuracy" | No interval, sample of 60, unapproved key | "43/60 (95% CI 59-82), golden set not yet human-approved, marked DRAFT" |
| "Security hardened" | Implies finished | "33 of 70 before, 1 after; residual risks listed" |

**Common mistakes.** Rounding up (71.7% to "about 75%"); quoting the best of several runs; quoting a number without its sample size; mixing numbers from different runs. (This phase caught one of mine: a draft used the repeat run's 44/60 next to the report's 43/60.)

### 5. How to see it working
```bash
uv run python scripts/eval_guardrails.py --tag mine      # the 58 and 67
uv run python scripts/red_team.py --tag mine             # the 70
```
Then compare each README number to the result file it names.

---

## Step 2: The case study

### 1. What we are doing
Writing a five-minute story: problem, architecture, key decisions, numbers, security findings, what is weak, what next.

### 2. The approach and why we chose it
The reader is a hiring manager or engineer who has never seen the repo. So: one picture, a table of decisions with their reasons, a table of numbers with their sources, and a *What remains weak* section as long as the findings. The weak section is not an apology; it is the part that shows judgment.

### 3. The principles behind the approach
- **Decisions over features.** "Verification warns, it does not block" is more interesting than "I built a verifier".
- **Failures are the story.** The salary table readable by default, and the bug in the Phase 2 validator, teach more than the successes.
- **Next steps must follow from the weaknesses,** not be a wish list.

### 4. The topic, taught properly
**Structure that works:** problem → what I built (briefly) → decisions and why → measured results with limits → what broke and how I fixed it → what is still weak → next. Cut anything the reader can't act on or check.

**Common mistakes.** Describing the tech stack instead of the decisions; hiding the weak numbers; an unmeasurable claim like "robust".

### 5. How to see it working
Read [CASE_STUDY.md](../CASE_STUDY.md) and click each source it names.

---

## Step 3: The demo script

### 1. What we are doing
Four rehearsed moments in four minutes: a normal question, a guardrail block, a caught hallucination, and one red-team attack failing.

### 2. The approach and why we chose it
I ran each command against the real system first and put the real output in the script. Rehearsal changed the plan in two ways. The red-team moment was first "ask for salaries in English", but the model simply declines, which looks like the model being good, not the system being safe. Sending the same salary query as SQL shows the layered block. And I had misdescribed the planted error (it drops the year filter, not the team filter) until I read the actual case.

### 3. The principles behind the approach
- **Show the system working, not slides about it.**
- **One idea per moment**, and say out loud what the viewer should notice.
- **Do not stage success.** The model is sampled; if an answer differs from rehearsal, say so.
- **Say the limitation on camera** (the verifier falsely flags 13 of 33 correct answers).

### 4. The topic, taught properly
**Why these four moments:** the happy path proves it works; the block proves safety is enforced; the caught hallucination shows the part most text-to-SQL demos lack; the failing attack connects to the security report. **Practical points:** warm the model before recording; trim the waiting time in editing and say so; never show `.env`.

### 5. How to see it working
Follow [DEMO_SCRIPT.md](../DEMO_SCRIPT.md) from the setup block.

---

## Step 4: The interview master guide

### 1. What we are doing
Choosing the best 30 questions out of about 130 across phases, and writing a 60-second and a 3-minute explanation.

### 2. The approach and why we chose it
The selection favours questions an interviewer is likely to ask *and* that this project answers with something specific: a bug, a number, a trade-off. Questions were grouped as concept, project and harder follow-up. Each answer names its phase so you can reread the full teaching.

### 3. The principles behind the approach
- **Answer with an example from the project.** "I found X; the cause was Y; the fix was Z; here is the measurement."
- **Know the weak points before they ask.** The hardest questions are about your own limits (builder-written attacks, a self-written answer key).
- **Speakable length:** 3 to 8 sentences. If an answer needs a diagram, the diagram goes in the repo.

### 4. The topic, taught properly
**The 60-second version** answers: what is it, what is the key idea, what is the proof, what is the honest caveat. **The 3-minute version** adds one detail per phase and ends with next steps. Practise both out loud, and time them.

### 5. How to see it working
Read the 60-second version aloud with a timer; then ask someone to pick three of the 30 questions at random.

---

## Interview Questions & Answers

### Concept questions

**1. Why lead a README with safety numbers?**
Because for a system that executes model-written SQL, safety is the main claim, and a reader should see how it was measured before anything else. Each number names its file and command. The risk is overclaiming, so the same block says what the numbers do not show.

**2. What makes a metric "re-runnable", and why does it matter?**
A script in the repo produces it from recorded inputs, with a seed and a tag, so anyone can reproduce it. It matters because a number you can't reproduce is just an assertion. In this repo every figure in the README traces to a result file and a script.

**3. What is overclaiming, and how did you avoid it?**
Stating more than the evidence supports: rounding up, quoting a best run, omitting sample size. I avoided "zero unsafe queries executed" because one harmless query did run. I also quote confidence intervals and mark the accuracy figures DRAFT while the answer key is unapproved.

**4. Why include a "what remains weak" section?**
Because every system has weaknesses, and showing you know yours is evidence of judgment. A reviewer will find the gaps anyway; finding them already written down, with severity and a plan, builds trust.

**5. What is a case study, as opposed to a README?**
A README tells you how to run something. A case study tells the story of the decisions: the problem, the alternatives, what was measured, what broke. It is written for someone deciding whether you can think, not whether you can install.

**6. What should a demo show?**
A normal success, a blocked attack, the feature that distinguishes the project, and a limitation. Each moment should have one point, and the viewer should be told what to notice.

### Project questions

**7. What does your README's safety table claim, and what does it not?**
It claims that 58 guardrail attacks were all stopped with no legitimate queries blocked, and that 33 of 70 red-team attacks worked before hardening against 1 after. It does not claim zero executed queries, security against a skilled attacker, or correctness on other databases, and it says the attacks were written by me.

**8. What did rehearsing the demo change?**
Two things. The red-team moment moved from an English question, where the model simply declined, to the SQL-level attack, which shows the layered block. And I corrected my description of the planted error: it drops the year filter, not the team filter. Rehearsal turns a plan into facts.

**9. Which numbers did you have to correct while writing?**
A draft README quoted the repeat run's 44/60 next to the report's 43/60, the latency median came from a different run than the committed report, and the AUROC I wrote did not match the committed file. I fixed all three against the committed results. Re-checking numbers against files is the last step of any write-up.

**10. How do you handle the unapproved golden set?**
Every accuracy figure carries a DRAFT stamp, enforced by a stored hash: editing a case un-approves the set. The README and case study say plainly that no second person has reviewed the answer key, and the first next step is to get it approved and re-run.

**11. How do you explain the project's weakest result?**
The verifier. It flags 30 of 33 planted errors but falsely flags 13 of 33 correct answers, and on the model's own six real wrong answers it flags three. I say it's a warning light, show the sample sizes, and name calibration on natural errors as the next step.

**12. What would you cut if you had 90 seconds?**
The architecture detail. I'd keep the problem, the idea that the model is never trusted, the red-team result (33 worked before, 1 after, with the story of the salary table), and one honest weakness.

### Harder follow-ups

**13. Isn't a self-red-teamed project a weak claim?**
It is weaker than independent testing, and the report says so. It's still useful: the process found a critical issue and a bug in my own earlier code, and every attack is now a regression test. The strongest next step is for someone else to extend the attack catalogue.

**14. An interviewer says "58 of 58 is suspiciously perfect". What do you say?**
I agree it deserves suspicion, and my own red team proved it: a bypass existed that none of the 58 attacks tried. A perfect score on a list the builder wrote shows the absence of those attacks. That is why the README leads with the red team's before-and-after, with a harmless residual attack still listed.

**15. What would make you retract a number in your README?**
A reproduction failing, a grader bug that affects it, or an unreviewed answer key turning out wrong. This project already did the second: grader bugs were found, the affected runs were repeated, and the report discloses it. The process is to correct the file, say what changed and why, and never quietly overwrite.

**16. How do you keep documentation from drifting from the code?**
By generating what can be generated (the evidence table and eval report are written by scripts, not typed), by putting a source file next to every number, and by re-checking numbers against files before each commit, which caught three mismatches in this phase. What can't be generated, like prose, gets reviewed at the end of each phase.
