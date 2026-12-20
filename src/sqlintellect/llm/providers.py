"""Concrete providers, all over plain HTTP (httpx) to keep dependencies small.

Honest status: Ollama is exercised against a real local model. Anthropic, OpenAI
and Gemini are implemented from their public API docs and unit-tested against
mocked HTTP only, because we have no keys for them yet.
"""

from __future__ import annotations

import httpx

from sqlintellect.llm.base import LLMClient, LLMError

_TIMEOUT = httpx.Timeout(300.0, connect=10.0)  # local 7B models can be slow


def _post(client: httpx.Client, url: str, **kwargs) -> dict:
    try:
        resp = client.post(url, **kwargs)
        resp.raise_for_status()
        return resp.json()
    except httpx.HTTPError as err:
        raise LLMError(f"HTTP call to {url} failed: {err}") from err


class OllamaClient(LLMClient):
    name = "ollama"

    def __init__(self, model: str, embed_model: str, base_url: str, http: httpx.Client | None = None,
                 num_ctx: int = 8192):
        self.model, self.embed_model, self.num_ctx = model, embed_model, num_ctx
        self.http = http or httpx.Client(base_url=base_url, timeout=_TIMEOUT)

    def _complete_json(self, system: str, prompt: str, schema: dict) -> str:
        body = {
            "model": self.model,
            "stream": False,
            "format": schema,  # Ollama constrains decoding to this JSON schema
            "options": {"temperature": 0, "num_ctx": self.num_ctx},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        }
        return _post(self.http, "/api/chat", json=body)["message"]["content"]

    def embed(self, texts: list[str]) -> list[list[float]]:
        data = _post(self.http, "/api/embed", json={"model": self.embed_model, "input": texts})
        return data["embeddings"]


class OpenAIClient(LLMClient):
    name = "openai"

    def __init__(self, model: str, api_key: str, http: httpx.Client | None = None,
                 embed_model: str = "text-embedding-3-small"):
        self.model, self.embed_model = model, embed_model
        self.http = http or httpx.Client(
            base_url="https://api.openai.com/v1", timeout=_TIMEOUT,
            headers={"Authorization": f"Bearer {api_key}"},
        )

    def _complete_json(self, system: str, prompt: str, schema: dict) -> str:
        body = {
            "model": self.model,
            "temperature": 0,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "reply", "schema": schema}},
        }
        return _post(self.http, "/chat/completions", json=body)["choices"][0]["message"]["content"]

    def embed(self, texts: list[str]) -> list[list[float]]:
        data = _post(self.http, "/embeddings", json={"model": self.embed_model, "input": texts})
        return [row["embedding"] for row in data["data"]]


class AnthropicClient(LLMClient):
    name = "anthropic"

    def __init__(self, model: str, api_key: str, http: httpx.Client | None = None):
        self.model = model
        self.http = http or httpx.Client(
            base_url="https://api.anthropic.com/v1", timeout=_TIMEOUT,
            headers={"x-api-key": api_key, "anthropic-version": "2023-06-01"},
        )

    def _complete_json(self, system: str, prompt: str, schema: dict) -> str:
        import json

        # Forcing a tool call is the reliable way to get schema-shaped JSON from Claude.
        body = {
            "model": self.model, "max_tokens": 2048, "temperature": 0, "system": system,
            "messages": [{"role": "user", "content": prompt}],
            "tools": [{"name": "reply", "description": "Return the structured reply.",
                       "input_schema": schema}],
            "tool_choice": {"type": "tool", "name": "reply"},
        }
        data = _post(self.http, "/messages", json=body)
        for block in data["content"]:
            if block["type"] == "tool_use":
                return json.dumps(block["input"])
        raise LLMError("anthropic: no tool_use block in reply")

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise LLMError("Anthropic has no embeddings API; set the embedding provider to ollama/openai/gemini.")


class GeminiClient(LLMClient):
    name = "gemini"

    def __init__(self, model: str, api_key: str, http: httpx.Client | None = None,
                 embed_model: str = "text-embedding-004"):
        self.model, self.embed_model = model, embed_model
        self.http = http or httpx.Client(
            base_url="https://generativelanguage.googleapis.com/v1beta", timeout=_TIMEOUT,
            headers={"x-goog-api-key": api_key},
        )

    def _complete_json(self, system: str, prompt: str, schema: dict) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                 "responseJsonSchema": schema},
        }
        data = _post(self.http, f"/models/{self.model}:generateContent", json=body)
        return data["candidates"][0]["content"]["parts"][0]["text"]

    def embed(self, texts: list[str]) -> list[list[float]]:
        body = {"requests": [{"model": f"models/{self.embed_model}",
                              "content": {"parts": [{"text": t}]}} for t in texts]}
        data = _post(self.http, f"/models/{self.embed_model}:batchEmbedContents", json=body)
        return [e["values"] for e in data["embeddings"]]
