"""Schema linking: decide which tables, glossary terms and examples are relevant.

Hybrid on purpose:
  * embeddings find semantically related tables ("who fixes laptops" -> incidents);
  * glossary alias matches FORCE the tables that a business term needs, because
    embeddings are fuzzy and a missing table makes correct SQL impossible;
  * foreign-key bridging adds the tables that connect the selected ones, because
    a join path with a missing middle table is another way to make SQL impossible.
"""

from __future__ import annotations

import math
import re
from collections import deque
from dataclasses import dataclass, field

from sqlintellect.llm import LLMClient
from sqlintellect.prompting.models import FewShotExample, GlossaryEntry, SchemaInfo


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


def term_matches(question: str, entry: GlossaryEntry) -> bool:
    """Whole-word/phrase match, case-insensitive ('p1' must not match inside 'p10')."""
    q = question.lower()
    return any(re.search(rf"\b{re.escape(t.lower())}\b", q) for t in [entry.term, *entry.aliases])


@dataclass
class Linked:
    tables: list[str]                       # ranked, most relevant first
    scores: dict[str, float]
    forced: set[str] = field(default_factory=set)   # added by glossary, never dropped for budget
    bridged: set[str] = field(default_factory=set)  # added to connect other tables
    value_hits: dict[str, str] = field(default_factory=dict)  # table -> the value found in the question
    glossary: list[GlossaryEntry] = field(default_factory=list)
    ambiguous: list[GlossaryEntry] = field(default_factory=list)
    examples: list[FewShotExample] = field(default_factory=list)


class SchemaIndex:
    """Embeds every table description and example question ONCE, then answers many questions."""

    def __init__(self, llm: LLMClient, schema: SchemaInfo, examples: list[FewShotExample],
                 glossary: list[GlossaryEntry], ambiguous: list[GlossaryEntry]):
        self.llm, self.schema, self.examples = llm, schema, examples
        self.glossary, self.ambiguous = glossary, ambiguous
        names = list(schema.tables)
        docs = [self._table_doc(schema.tables[n]) for n in names]
        # nomic-embed-text expects a task prefix; the same text embeds differently as a
        # "document" than as a "query", and mixing them up hurts retrieval quality.
        self.table_vecs = dict(zip(names, llm.embed([f"search_document: {d}" for d in docs])))
        self.example_vecs = llm.embed([f"search_document: {e.question}" for e in examples])
        self._graph = self._fk_graph()

    @staticmethod
    def _table_doc(t) -> str:
        cols = "; ".join(f"{c.name} ({c.description})" if c.description else c.name for c in t.columns)
        return f"Table {t.name}: {t.description} Columns: {cols}"

    def _fk_graph(self) -> dict[str, set[str]]:
        g: dict[str, set[str]] = {n: set() for n in self.schema.tables}
        for t in self.schema.tables.values():
            for fk in t.foreign_keys:
                g[t.name].add(fk.ref_table)
                g[fk.ref_table].add(t.name)
        return g

    def _bridge(self, selected: list[str]) -> set[str]:
        """Shortest FK path between each pair of selected tables; keep the intermediates."""
        extra: set[str] = set()
        for i, a in enumerate(selected):
            for b in selected[i + 1:]:
                prev, queue = {a: None}, deque([a])
                while queue:
                    cur = queue.popleft()
                    if cur == b:
                        break
                    for nxt in self._graph[cur]:
                        if nxt not in prev:
                            prev[nxt] = cur
                            queue.append(nxt)
                node = prev.get(b)
                while node and node != a:
                    if node not in selected:
                        extra.add(node)
                    node = prev[node]
        return extra

    def link(self, question: str, top_k: int = 3, n_examples: int = 3) -> Linked:
        qvec = self.llm.embed([f"search_query: {question}"])[0]
        scores = {n: cosine(qvec, v) for n, v in self.table_vecs.items()}
        ranked = sorted(scores, key=scores.__getitem__, reverse=True)

        hits = [g for g in self.glossary if term_matches(question, g)]
        amb = [g for g in self.ambiguous if term_matches(question, g)]
        forced = {t for g in [*hits, *amb] for t in g.tables}
        # Value linking: a literal entity name in the question ('Network Operations') pins its table.
        value_hits = {}
        for table, values in self.schema.lookup_values.items():
            for v in values:
                if re.search(rf"\b{re.escape(v.lower())}\b", question.lower()):
                    value_hits[table] = v
                    break
        forced |= set(value_hits)

        selected = ranked[:top_k]
        for t in sorted(forced):  # glossary tables are always included
            if t not in selected:
                selected.append(t)
        bridged = self._bridge(selected)
        order = sorted(set(selected) | bridged, key=lambda t: (t not in forced, -scores[t]))

        ex_scores = sorted(zip(self.examples, (cosine(qvec, v) for v in self.example_vecs)),
                           key=lambda p: p[1], reverse=True)
        # Two kinds of example are ALWAYS shown, however unrelated the question: how to ask for
        # clarification and how to decline an unanswerable question. Models only use a
        # behaviour they have seen demonstrated, and these are the rare, easily-forgotten ones.
        normal = [e for e, _ in ex_scores if e.draft.sql]
        special = [e for e in self.examples if not e.draft.sql]
        return Linked(tables=order, scores=scores, forced=forced, bridged=bridged - set(selected),
                      value_hits=value_hits, glossary=hits, ambiguous=amb, examples=normal[:n_examples] + special)
