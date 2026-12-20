"""PromptEngine: question in, (prompt, SQLDraft) out. Does NOT execute anything.

Execution belongs to Phase 2, after the guardrails. Until then the draft is just text.
"""

from __future__ import annotations

import logging
from functools import cached_property

from sqlalchemy import Engine

from sqlintellect.llm import LLMClient
from sqlintellect.prompting.builder import BuiltPrompt, build_prompt
from sqlintellect.prompting.examples import EXAMPLES
from sqlintellect.prompting.introspect import introspect
from sqlintellect.prompting.models import SchemaInfo, SQLDraft
from sqlintellect.prompting.retrieval import SchemaIndex
from sqlintellect.prompting.semantic_layer import AMBIGUOUS, GLOSSARY

log = logging.getLogger(__name__)


class PromptEngine:
    def __init__(self, llm: LLMClient, readonly_engine: Engine, max_prompt_tokens: int = 3500):
        self.llm, self.db, self.max_prompt_tokens = llm, readonly_engine, max_prompt_tokens

    @cached_property
    def schema(self) -> SchemaInfo:
        return introspect(self.db)

    @cached_property
    def index(self) -> SchemaIndex:
        return SchemaIndex(self.llm, self.schema, EXAMPLES, GLOSSARY, AMBIGUOUS)

    def build(self, question: str) -> BuiltPrompt:
        linked = self.index.link(question)
        built = build_prompt(self.schema, linked, question, self.max_prompt_tokens)
        log.info("prompt built", extra={"tables": built.tables, "dropped": built.dropped_tables,
                                        "tokens": built.tokens, "glossary": built.glossary,
                                        "ambiguity_hints": built.ambiguity_hints})
        return built

    def generate(self, question: str) -> tuple[BuiltPrompt, SQLDraft]:
        built = self.build(question)
        return built, self.llm.generate_structured(built.user, SQLDraft, system=built.system)
