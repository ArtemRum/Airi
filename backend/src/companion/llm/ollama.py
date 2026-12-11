"""Реализация LLMProvider для локального Ollama."""

import json
from collections.abc import AsyncIterator
from typing import Any

import httpx

from companion.llm.protocol import (
    LLMError,
    ModelNotFoundError,
    OllamaUnavailableError,
)

_TRANSPORT_ERRORS = (
    httpx.ConnectError,
    httpx.ConnectTimeout,
    httpx.ReadTimeout,
    httpx.WriteTimeout,
    httpx.PoolTimeout,
    httpx.NetworkError,
    httpx.RemoteProtocolError,
)


class OllamaProvider:
    def __init__(
        self,
        base_url: str,
        timeout: float,
        *,
        health_timeout: float = 2.0,
        think: bool = False,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=timeout)
        self._owns_client = client is None
        self._health_timeout = health_timeout
        self._think = think

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def list_models(self) -> list[dict[str, Any]]:
        data = await self._request_json("GET", "/api/tags")
        models = []
        for item in data.get("models", []):
            name = item.get("name") or item.get("model")
            if not name:
                continue
            models.append(
                {
                    "name": name,
                    "size": item.get("size"),
                    "modified_at": item.get("modified_at"),
                }
            )
        return models

    async def health_check(self) -> bool:
        try:
            response = await self._client.get("/api/tags", timeout=self._health_timeout)
            return response.status_code == 200
        except Exception:
            return False

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        model: str,
    ) -> AsyncIterator[str]:
        payload = {
            "model": model,
            "messages": messages,
            "stream": True,
            "think": self._think,
        }
        try:
            async with self._client.stream("POST", "/api/chat", json=payload) as response:
                if response.status_code == 404:
                    await response.aread()
                    raise ModelNotFoundError(f"Модель '{model}' не найдена в Ollama.")
                if response.status_code >= 400:
                    body = await response.aread()
                    raise OllamaUnavailableError(
                        f"Ollama вернула ошибку {response.status_code}: {body[:200]!r}"
                    )

                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError as exc:
                        raise LLMError("Не удалось разобрать потоковый ответ Ollama.") from exc
                    if isinstance(event, dict) and event.get("error"):
                        raise LLMError(str(event["error"]))
                    content = ""
                    message = event.get("message") if isinstance(event, dict) else None
                    if isinstance(message, dict):
                        content = message.get("content") or ""
                    if content:
                        yield content
                    if isinstance(event, dict) and event.get("done"):
                        break
        except _TRANSPORT_ERRORS as exc:
            raise OllamaUnavailableError("Не удалось подключиться к Ollama.") from exc

    async def _request_json(self, method: str, path: str) -> dict[str, Any]:
        try:
            response = await self._client.request(method, path)
        except _TRANSPORT_ERRORS as exc:
            raise OllamaUnavailableError("Не удалось подключиться к Ollama.") from exc

        if response.status_code >= 400:
            raise OllamaUnavailableError(f"Ollama вернула ошибку {response.status_code}.")

        try:
            data = response.json()
        except ValueError as exc:
            raise LLMError("Некорректный ответ Ollama.") from exc
        if not isinstance(data, dict):
            raise LLMError("Некорректный ответ Ollama.")
        return data
