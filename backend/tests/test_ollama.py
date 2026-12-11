"""Тесты OllamaProvider на HTTPX MockTransport (без реальной модели)."""

import httpx
import pytest

from companion.llm.ollama import OllamaProvider
from companion.llm.protocol import LLMError, ModelNotFoundError, OllamaUnavailableError

BASE_URL = "http://127.0.0.1:11434"


def make_provider(handler) -> OllamaProvider:
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url=BASE_URL)
    return OllamaProvider(BASE_URL, 5, client=client)


async def test_list_models_parses_tags() -> None:
    provider = make_provider(
        lambda _request: httpx.Response(
            200,
            json={
                "models": [
                    {"name": "qwen3:4b", "size": 100, "modified_at": "2026-01-01T00:00:00Z"},
                    {"model": "llama3:8b", "size": 200},
                ]
            },
        )
    )

    models = await provider.list_models()

    assert [model["name"] for model in models] == ["qwen3:4b", "llama3:8b"]
    assert models[0]["size"] == 100
    await provider.aclose()


async def test_stream_chat_parses_ndjson() -> None:
    chunks = [
        b'{"message":{"role":"assistant","content":"\xd0\x9f\xd1\x80\xd0\xb8\xd0\xb2\xd0\xb5\xd1\x82"}}\n',
        b'{"message":{"role":"assistant","content":", "}}\n',
        b'{"message":{"role":"assistant","content":"\xd0\xbc\xd0\xb8\xd1\x80!"},"done":true}\n',
        b'{"done":true,"done_reason":"stop"}\n',
    ]

    def handler(_request: httpx.Request) -> httpx.Response:
        assert _request.url.path == "/api/chat"
        assert b'"stream":true' in _request.content
        assert b'"think":false' in _request.content
        return httpx.Response(200, content=b"".join(chunks))

    provider = make_provider(handler)
    messages = [{"role": "user", "content": "hi"}]
    result = [token async for token in provider.stream_chat(messages, "m")]

    assert result == ["Привет", ", ", "мир!"]
    await provider.aclose()


async def test_stream_chat_handles_unknown_model() -> None:
    provider = make_provider(
        lambda _request: httpx.Response(404, json={"error": "model 'x' not found"})
    )

    with pytest.raises(ModelNotFoundError):
        async for _ in provider.stream_chat([], "x"):
            pass

    await provider.aclose()


async def test_stream_chat_handles_connection_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    provider = make_provider(handler)

    with pytest.raises(OllamaUnavailableError):
        async for _ in provider.stream_chat([], "m"):
            pass

    with pytest.raises(OllamaUnavailableError):
        await provider.list_models()

    await provider.aclose()


async def test_stream_chat_handles_broken_json() -> None:
    provider = make_provider(lambda _request: httpx.Response(200, content=b"not-json\n"))

    with pytest.raises(LLMError):
        async for _ in provider.stream_chat([], "m"):
            pass

    await provider.aclose()


async def test_health_check() -> None:
    available = make_provider(lambda _request: httpx.Response(200, json={"models": []}))
    unavailable = make_provider(lambda _request: httpx.Response(500))

    assert await available.health_check() is True
    assert await unavailable.health_check() is False

    await available.aclose()
    await unavailable.aclose()
