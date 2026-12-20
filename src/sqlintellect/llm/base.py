"""Provider-neutral LLM interface.

The rest of the codebase depends only on `LLMClient`. Swapping Ollama for
Anthropic/OpenAI/Gemini is a config change, never a code change.

Design note: subclasses implement `_complete_json` (provider-specific wire
format). The shared `generate_structured` then validates the reply with Pydantic
and retries once, feeding the validation error back. The model's output is
untrusted input until it has passed that validation.
"""

from __future__ import annotations

import json
import logging
from abc import ABC, abstractmethod
from typing import TypeVar

from pydantic import BaseModel, ValidationError

log = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Raised when a provider call fails or never returns valid structured output."""


class LLMClient(ABC):
    name: str

    @abstractmethod
    def _complete_json(self, system: str, prompt: str, schema: dict) -> str:
        """Return the model's raw reply, constrained to `schema` where the provider allows."""

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding vector per input text."""

    def generate_structured(self, prompt: str, model: type[T], system: str = "", retries: int = 1) -> T:
        schema = model.model_json_schema()
        current = prompt
        last_err: Exception | None = None
        for attempt in range(retries + 1):
            raw = self._complete_json(system, current, schema)
            try:
                return model.model_validate(json.loads(raw))
            except (json.JSONDecodeError, ValidationError) as err:
                last_err = err
                log.warning("invalid structured output", extra={"provider": self.name, "attempt": attempt})
                current = (
                    f"{prompt}\n\nYour previous reply was invalid: {err}\n"
                    "Reply again with ONLY valid JSON matching the schema."
                )
        raise LLMError(f"{self.name}: no valid structured output after {retries + 1} attempts: {last_err}")
