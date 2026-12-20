"""Back-translation: SQL -> English, then compare with the user's question.

Two separate LLM calls, on purpose:
  1. DESCRIBE. The model sees ONLY the SQL and the schema of the tables it uses, never
     the user's question. If it saw the question it would tend to say "this answers your
     question" (anchoring). Blind, it has to report what the SQL actually does, including
     the "last 1 month" filter nobody asked for.
  2. JUDGE. A second call compares the user's question with that description and lists
     material differences. Comparing two English sentences is a much easier task for a
     small model than reading SQL and a question together.

We also record the embedding similarity of the two questions, but do NOT score on it:
"average resolution time by category" and "average resolution time by category in the
last month" are ~0.9 similar as vectors and different as answers. Embeddings measure
topic; we need meaning down to the filter.
"""

from __future__ import annotations

from sqlintellect.llm import LLMClient
from sqlintellect.prompting.builder import render_table
from sqlintellect.prompting.models import GlossaryEntry, SchemaInfo
from sqlintellect.prompting.retrieval import cosine
from sqlintellect.verification.models import BackTranslation, Finding, Judgement, Signal
from sqlintellect.verification.sqlfacts import extract

DESCRIBE_SYSTEM = """You explain SQL queries to non-technical people.
You will see a PostgreSQL query and the tables it uses. Describe exactly what the query
returns. Mention EVERY filter (including time windows and specific values), what is
counted/summed/averaged, and what it is grouped by. Ignore the LIMIT if it is 100 or more
(it is only a display cap). Describe what the SQL does, not what someone probably wanted.
Write `question` as the question a business user would type to get exactly this result,
e.g. "How many critical incidents were opened in March 2026, per team?". Never write a
generic question like "What does this query return?".
Reply with JSON only."""

JUDGE_SYSTEM = """You check whether a database query answers a user's question.
You get the USER QUESTION and a DESCRIPTION of what the query actually returns.
List every MATERIAL difference: a filter the user asked for that is missing, a filter or
time window the query adds that the user did not ask for, a different value (e.g. a
different priority, team or state), a different aggregation (count vs average vs list),
a different grouping, or a different subject.
Do NOT count as differences: wording, column names, sort order, a display row limit, or
anything that is just the stated business definition of a term in the question.
Then give the verdict: match (no material difference), partial (same subject but at least one
filter, value, grouping or aggregation differs), mismatch (a different question).
Reply with JSON only."""

VERDICT_SCORE = {"match": 1.0, "partial": 0.4, "mismatch": 0.0}


def _structure(sql: str, schema: SchemaInfo) -> str:
    """Parsed facts about the SQL, to stop the describer inventing structure (it once
    described `state IN (...)` as "per state" with no GROUP BY). Derived from the SQL only,
    so the description stays blind to the user's question."""
    try:
        f = extract(sql, schema)
    except Exception:  # noqa: BLE001 - unparseable SQL never reaches here; be safe anyway
        return ""
    return (f"PARSED STRUCTURE (authoritative):\n- grouped by: {', '.join(f.group_by) or 'nothing (one overall result)'}\n"
            f"- aggregates: {', '.join(f.aggregates) or 'none (lists rows)'}\n"
            f"- time-window filters: {'; '.join(f.time_filters) or 'none'}\n")


def describe_sql(llm: LLMClient, sql: str, schema: SchemaInfo, tables: list[str]) -> BackTranslation:
    ddl = "\n".join(render_table(schema.tables[t]) for t in tables if t in schema.tables)
    prompt = f"TABLES:\n{ddl}\n\nSQL:\n{sql}\n\n{_structure(sql, schema)}\nDescribe it."
    return llm.generate_structured(prompt, BackTranslation, system=DESCRIBE_SYSTEM)


def judge(llm: LLMClient, question: str, back: BackTranslation, glossary: list[GlossaryEntry]) -> Judgement:
    defs = "\n".join(f"- {g.term}: {g.definition}" for g in glossary)
    desc = back.question
    if back.filters:
        desc += "\nFilters: " + "; ".join(back.filters)
    if back.aggregation:
        desc += f"\nAggregation: {back.aggregation}"
    if back.grouping:
        desc += f"\nGrouped by: {back.grouping}"
    prompt = (f"BUSINESS DEFINITIONS (these are not differences):\n{defs or '(none)'}\n\n"
              f"USER QUESTION:\n{question}\n\nDESCRIPTION OF WHAT THE QUERY RETURNS:\n{desc}\n\nCompare them.")
    return llm.generate_structured(prompt, Judgement, system=JUDGE_SYSTEM)


def check_back_translation(llm: LLMClient, question: str, sql: str, schema: SchemaInfo, tables: list[str],
                           glossary: list[GlossaryEntry]) -> Signal:
    back = describe_sql(llm, sql, schema, tables)
    verdict = judge(llm, question, back, glossary)
    try:
        qv, bv = llm.embed([f"search_query: {question}", f"search_query: {back.question}"])
        similarity = round(cosine(qv, bv), 3)
    except Exception:  # noqa: BLE001 - providers without embeddings (Anthropic) still get the judge
        similarity = None

    findings = []
    if verdict.verdict != "match":
        # "partial" is MINOR: on the Phase 3 planted run the judge said "partial" for 5 of 12
        # CORRECT queries (reworded date ranges, definitions restated). It still lowers the
        # score through its weight; it just can't cap or corroborate on its own.
        severity, cap = ("critical", 0.5) if verdict.verdict == "mismatch" else ("minor", None)
        diffs = "; ".join(verdict.differences) or "the judge gave no details"
        findings.append(Finding(code=f"back_translation_{verdict.verdict}", severity=severity, cap=cap,
                                message=f"the SQL answers: \"{back.question}\". Differences: {diffs}"))
    return Signal(name="back_translation", score=VERDICT_SCORE[verdict.verdict],
                  summary=f"judge verdict: {verdict.verdict}", findings=findings,
                  evidence={"back_translated_question": back.question, "filters": back.filters,
                            "aggregation": back.aggregation, "grouping": back.grouping,
                            "differences": verdict.differences, "embedding_similarity": similarity})
