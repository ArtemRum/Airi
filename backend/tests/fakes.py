"""Подменяемый провайдер LLM для тестов (без реальной Ollama)."""

from collections.abc import AsyncIterator
from typing import Any


class FakeProvider:
    def __init__(
        self,
        *,
        tokens: list[str] | None = None,
        error: Exception | None = None,
        available: bool = True,
        models: list[dict[str, Any]] | None = None,
    ) -> None:
        self.tokens = tokens if tokens is not None else ["Привет", ", ", "мир!"]
        self.error = error
        self.available = available
        self.models = models if models is not None else [
            {"name": "fake-model:latest", "size": 1000, "modified_at": None}
        ]
        self.calls: list[dict[str, Any]] = []

    async def list_models(self) -> list[dict[str, Any]]:
        return self.models

    async def health_check(self) -> bool:
        return self.available

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        model: str,
    ) -> AsyncIterator[str]:
        self.calls.append({"messages": messages, "model": model})
        if self.error is not None:
            raise self.error
        for token in self.tokens:
            yield token

    async def aclose(self) -> None:
        pass
