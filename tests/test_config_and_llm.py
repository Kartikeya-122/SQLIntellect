import json

import httpx
import pytest
from pydantic import BaseModel

from sqlintellect.config import Settings
from sqlintellect.llm import LLMError, make_client
from sqlintellect.llm.providers import AnthropicClient, OllamaClient, OpenAIClient


class Answer(BaseModel):
    sql: str
    confidence: float


def mock_http(handler) -> httpx.Client:
    return httpx.Client(base_url="http://test", transport=httpx.MockTransport(handler))


def test_password_is_not_leaked_in_repr(settings: Settings):
    assert "a" != repr(settings.db_ro_password)
    assert "**********" in repr(settings.db_ro_password)


def test_url_escapes_special_characters():
    s = Settings(_env_file=None, db_admin_password="p@ss/word:1", db_ro_password="x")  # type: ignore[call-arg]
    assert "p%40ss%2Fword%3A1" in s.admin_url.render_as_string(hide_password=False)


def test_roles_use_different_users(settings: Settings):
    assert settings.admin_url.username != settings.ro_url.username


def test_factory_default_is_ollama(settings: Settings):
    assert make_client(settings).name == "ollama"


def test_factory_missing_key_fails_closed(settings: Settings):
    with pytest.raises(LLMError, match="API key"):
        make_client(settings.model_copy(update={"llm_provider": "openai"}))


def test_factory_builds_each_hosted_provider(settings: Settings):
    from pydantic import SecretStr

    s = settings.model_copy(update={"openai_api_key": SecretStr("k"), "anthropic_api_key": SecretStr("k"),
                                    "gemini_api_key": SecretStr("k")})
    for provider in ("openai", "anthropic", "gemini"):
        assert make_client(s.model_copy(update={"llm_provider": provider})).name == provider


def test_ollama_structured_output_roundtrip():
    def handler(req: httpx.Request) -> httpx.Response:
        body = json.loads(req.content)
        assert body["format"]["properties"]["sql"]  # schema was sent
        return httpx.Response(200, json={"message": {"content": '{"sql": "SELECT 1", "confidence": 0.9}'}})

    client = OllamaClient("m", "e", "http://test", http=mock_http(handler))
    assert client.generate_structured("q", Answer).sql == "SELECT 1"


def test_invalid_output_is_retried_then_succeeds():
    replies = iter(['not json', '{"sql": "SELECT 1", "confidence": 0.5}'])
    prompts = []

    def handler(req: httpx.Request) -> httpx.Response:
        prompts.append(json.loads(req.content)["messages"][1]["content"])
        return httpx.Response(200, json={"message": {"content": next(replies)}})

    client = OllamaClient("m", "e", "http://test", http=mock_http(handler))
    assert client.generate_structured("q", Answer).confidence == 0.5
    assert "previous reply was invalid" in prompts[1]


def test_persistently_invalid_output_raises():
    handler = lambda req: httpx.Response(200, json={"message": {"content": "{}"}})  # noqa: E731
    client = OllamaClient("m", "e", "http://test", http=mock_http(handler))
    with pytest.raises(LLMError, match="no valid structured output"):
        client.generate_structured("q", Answer)


def test_http_failure_becomes_llmerror():
    handler = lambda req: httpx.Response(500)  # noqa: E731
    client = OllamaClient("m", "e", "http://test", http=mock_http(handler))
    with pytest.raises(LLMError):
        client.generate_structured("q", Answer)


def test_openai_uses_json_schema_response_format():
    def handler(req: httpx.Request) -> httpx.Response:
        assert json.loads(req.content)["response_format"]["type"] == "json_schema"
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"sql":"s","confidence":1}'}}]})

    assert OpenAIClient("m", "k", http=mock_http(handler)).generate_structured("q", Answer).sql == "s"


def test_anthropic_extracts_tool_use_block():
    def handler(req: httpx.Request) -> httpx.Response:
        assert json.loads(req.content)["tool_choice"]["name"] == "reply"
        return httpx.Response(200, json={"content": [{"type": "tool_use", "input": {"sql": "s", "confidence": 1}}]})

    assert AnthropicClient("m", "k", http=mock_http(handler)).generate_structured("q", Answer).sql == "s"


def test_anthropic_has_no_embeddings():
    with pytest.raises(LLMError):
        AnthropicClient("m", "k", http=mock_http(lambda r: httpx.Response(200))).embed(["x"])
