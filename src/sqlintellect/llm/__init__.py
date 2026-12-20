"""LLM provider interface and factory."""

from sqlintellect.config import Settings, get_settings
from sqlintellect.llm.base import LLMClient, LLMError
from sqlintellect.llm.providers import AnthropicClient, GeminiClient, OllamaClient, OpenAIClient

__all__ = ["LLMClient", "LLMError", "make_client"]


def _key(secret, provider: str) -> str:
    if secret is None or not secret.get_secret_value():
        raise LLMError(f"LLM_PROVIDER={provider} but its API key is not set in .env")
    return secret.get_secret_value()


def make_client(settings: Settings | None = None) -> LLMClient:
    s = settings or get_settings()
    match s.llm_provider:
        case "ollama":
            return OllamaClient(s.llm_model, s.embed_model, s.ollama_base_url, num_ctx=s.llm_num_ctx)
        case "openai":
            return OpenAIClient(s.llm_model, _key(s.openai_api_key, "openai"))
        case "anthropic":
            return AnthropicClient(s.llm_model, _key(s.anthropic_api_key, "anthropic"))
        case "gemini":
            return GeminiClient(s.llm_model, _key(s.gemini_api_key, "gemini"))
    raise LLMError(f"unknown provider {s.llm_provider!r}")  # unreachable: Literal-validated
