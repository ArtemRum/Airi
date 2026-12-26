"""Управление загруженными моделями Ollama и Qwen3-TTS.

Модуль наблюдает, какие модели сейчас держат память, и выгружает их после
длительного полного простоя. Загрузка всегда остаётся на стороне провайдеров
по требованию: координатор только освобождает память, когда она никому не нужна.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from companion.core.config import Settings
from companion.resources.coordinator import ResourceCoordinator

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LoadedOllamaModel:
    name: str
    size_mb: float | None = None
    vram_mb: float | None = None
    expires_at: str | None = None


@dataclass(frozen=True)
class LoadedQwenModel:
    loaded: bool = False
    mode: str | None = None
    talker: str | None = None


@dataclass(frozen=True)
class ModelSnapshot:
    ollama: tuple[LoadedOllamaModel, ...] = ()
    qwen: LoadedQwenModel = field(default_factory=LoadedQwenModel)
    unloads: int = 0


class OllamaModels(Protocol):
    async def loaded(self) -> list[LoadedOllamaModel]: ...

    async def unload(self, name: str) -> None: ...

    async def aclose(self) -> None: ...


class QwenRuntime(Protocol):
    async def loaded(self) -> LoadedQwenModel: ...

    async def unload(self) -> bool: ...

    async def aclose(self) -> None: ...


def _mb(value: Any) -> float | None:
    if isinstance(value, (int, float)):
        return round(float(value) / (1024 * 1024), 2)
    return None


class OllamaModelClient:
    """Список загруженных моделей и явная выгрузка через Ollama HTTP API."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 5.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=timeout)
        self._owns_client = client is None

    async def loaded(self) -> list[LoadedOllamaModel]:
        response = await self._client.get("/api/ps")
        response.raise_for_status()
        payload = response.json()
        models: list[LoadedOllamaModel] = []
        for item in payload.get("models", []) if isinstance(payload, dict) else []:
            if not isinstance(item, dict):
                continue
            name = item.get("name") or item.get("model")
            if not name:
                continue
            models.append(
                LoadedOllamaModel(
                    name=str(name),
                    size_mb=_mb(item.get("size")),
                    vram_mb=_mb(item.get("size_vram")),
                    expires_at=(
                        str(item["expires_at"]) if item.get("expires_at") is not None else None
                    ),
                )
            )
        return models

    async def unload(self, name: str) -> None:
        response = await self._client.post(
            "/api/generate",
            json={"model": name, "keep_alive": 0},
        )
        response.raise_for_status()

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


class QwenRuntimeClient:
    """Состояние и выгрузка единственной модели Qwen3-TTS runtime по HTTP."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 2.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self._client = client or httpx.AsyncClient(base_url=base_url, timeout=timeout)
        self._owns_client = client is None

    async def loaded(self) -> LoadedQwenModel:
        response = await self._client.get("/health")
        payload = response.json()
        if not isinstance(payload, dict):
            return LoadedQwenModel()
        if "model_loaded" in payload:
            is_loaded = bool(payload.get("model_loaded"))
        else:
            is_loaded = payload.get("status") == "ok"
        return LoadedQwenModel(
            loaded=is_loaded,
            mode=str(payload["mode"]) if payload.get("mode") else None,
            talker=str(payload["talker"]) if payload.get("talker") else None,
        )

    async def unload(self) -> bool:
        response = await self._client.post("/unload", json={})
        if response.status_code == 409:
            return False
        response.raise_for_status()
        payload = response.json()
        return isinstance(payload, dict) and payload.get("status") == "unloaded"

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()


PendingJobsCheck = Callable[[], Awaitable[bool]]


class ModelLifecycle:
    """Периодически обновляет состояние моделей и выгружает их в простое."""

    def __init__(
        self,
        settings: Settings,
        coordinator: ResourceCoordinator | None,
        *,
        ollama: OllamaModels | None = None,
        qwen: QwenRuntime | None = None,
        pending_jobs: PendingJobsCheck | None = None,
    ) -> None:
        self._settings = settings
        self._coordinator = coordinator
        self._ollama = ollama or OllamaModelClient(settings.ollama_base_url)
        self._qwen = qwen or QwenRuntimeClient(settings.qwen_tts_service_url)
        self._pending_jobs = pending_jobs
        self._ollama_loaded: list[LoadedOllamaModel] = []
        self._qwen_loaded = LoadedQwenModel()
        self._unloads = 0

    @property
    def status(self) -> ModelSnapshot:
        return ModelSnapshot(
            ollama=tuple(self._ollama_loaded),
            qwen=self._qwen_loaded,
            unloads=self._unloads,
        )

    async def refresh(self) -> ModelSnapshot:
        """Читает состояние обоих runtime; ошибка одного не ломает второй."""
        ollama_result, qwen_result = await asyncio.gather(
            self._read_ollama(),
            self._read_qwen(),
        )
        if ollama_result is not None:
            self._ollama_loaded = ollama_result
        if qwen_result is not None:
            self._qwen_loaded = qwen_result
        return self.status

    async def _read_ollama(self) -> list[LoadedOllamaModel] | None:
        try:
            return await self._ollama.loaded()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Не удалось прочитать загруженные модели Ollama: %s", exc)
            return None

    async def _read_qwen(self) -> LoadedQwenModel | None:
        try:
            return await self._qwen.loaded()
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.debug("Не удалось прочитать состояние Qwen3-TTS runtime: %s", exc)
            return None

    async def _has_pending_jobs(self) -> bool:
        if self._pending_jobs is None:
            return False
        try:
            return await self._pending_jobs()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning(
                "Не удалось проверить очередь памяти для выгрузки моделей", exc_info=True
            )
            # Неизвестное состояние очереди — безопаснее не выгружать модели.
            return True

    async def maybe_unload(self) -> int:
        """Выгружает модели, если прошёл полный простой без диалога и задач."""
        timeout = self._settings.resource_model_idle_unload_seconds
        if timeout <= 0 or self._coordinator is None:
            return 0
        if not self._coordinator.is_idle():
            return 0
        if self._coordinator.idle_seconds() < timeout:
            return 0
        if await self._has_pending_jobs():
            return 0

        await self.refresh()
        unloaded = 0
        for model in list(self._ollama_loaded):
            try:
                await self._ollama.unload(model.name)
                unloaded += 1
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Не удалось выгрузить модель Ollama %s", model.name, exc_info=True)

        if self._qwen_loaded.loaded:
            try:
                if await self._qwen.unload():
                    unloaded += 1
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Не удалось выгрузить модель Qwen3-TTS", exc_info=True)

        if unloaded:
            self._unloads += unloaded
            logger.info("Модели выгружены после простоя: %d", unloaded)
            await self.refresh()
        return unloaded

    async def tick(self) -> None:
        await self.refresh()
        try:
            await self.maybe_unload()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Ошибка проверки жизненного цикла моделей", exc_info=True)

    async def run(self) -> None:
        interval = max(1.0, float(self._settings.resource_model_check_interval_seconds))
        while True:
            await self.tick()
            await asyncio.sleep(interval)

    async def aclose(self) -> None:
        await self._ollama.aclose()
        await self._qwen.aclose()
