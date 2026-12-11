"""Интерфейс провайдера LLM и ошибки, общие для всех реализаций."""

from collections.abc import AsyncIterator
from typing import Any, Protocol


class LLMError(Exception):
    code = "LLM_ERROR"

    @property
    def message(self) -> str:
        return str(self) or self.code


class OllamaUnavailableError(LLMError):
    code = "OLLAMA_UNAVAILABLE"


class ModelNotFoundError(LLMError):
    code = "MODEL_NOT_FOUND"


class InvalidRequestError(LLMError):
    code = "INVALID_REQUEST"


class LLMProvider(Protocol):
    """Минимальный контракт, от которого зависит ChatService."""

    async def list_models(self) -> list[dict[str, Any]]: ...

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        model: str,
    ) -> AsyncIterator[str]: ...

    async def health_check(self) -> bool: ...

    async def aclose(self) -> None: ...
