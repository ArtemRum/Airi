"""Тесты управления моделями: простой координатора, выгрузка Ollama/Qwen, /health."""

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.main import create_app
from companion.resources.coordinator import ActivityKind, ResourceCoordinator
from companion.resources.models import (
    LoadedOllamaModel,
    LoadedQwenModel,
    ModelLifecycle,
    OllamaModelClient,
    QwenRuntimeClient,
)
from companion.resources.system import SystemResources
from tests.fakes import FakeProvider


class IdleProbe:
    def read(self) -> SystemResources:
        return SystemResources(8192.0, 0.1, 5.0)


def lifecycle_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'models.db'}",
        "voice_enabled": False,
        "resource_model_lifecycle_enabled": True,
        "resource_model_idle_unload_seconds": 0.01,
        "resource_model_check_interval_seconds": 1.0,
    }
    values.update(overrides)
    return Settings(**values)


class FakeOllama:
    def __init__(self, models: list[LoadedOllamaModel]) -> None:
        self.models = models
        self.unloaded: list[str] = []
        self.closed = False

    async def loaded(self) -> list[LoadedOllamaModel]:
        return list(self.models)

    async def unload(self, name: str) -> None:
        self.unloaded.append(name)
        self.models = [model for model in self.models if model.name != name]

    async def aclose(self) -> None:
        self.closed = True


class FakeQwen:
    def __init__(self, loaded: LoadedQwenModel) -> None:
        self.state = loaded
        self.unloaded = False
        self.closed = False

    async def loaded(self) -> LoadedQwenModel:
        return self.state

    async def unload(self) -> bool:
        self.unloaded = True
        self.state = LoadedQwenModel()
        return True

    async def aclose(self) -> None:
        self.closed = True


async def test_coordinator_tracks_idle_seconds(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(
        lifecycle_settings(tmp_path),
        probe=IdleProbe(),
        probe_cache_seconds=0,
    )
    assert coordinator.is_idle()
    await asyncio.sleep(0.01)
    assert coordinator.idle_seconds() > 0

    coordinator.begin_foreground(ActivityKind.CHAT)
    assert not coordinator.is_idle()
    assert coordinator.idle_seconds() == 0

    coordinator.end_foreground(ActivityKind.CHAT)
    assert coordinator.is_idle()

    async with coordinator.background("memory"):
        assert not coordinator.is_idle()
    assert coordinator.is_idle()


async def test_maybe_unload_releases_idle_models(tmp_path: Path) -> None:
    settings = lifecycle_settings(tmp_path)
    coordinator = ResourceCoordinator(settings, probe=IdleProbe(), probe_cache_seconds=0)
    ollama = FakeOllama(
        [
            LoadedOllamaModel(name="qwen3.5:4b", size_mb=512.0, vram_mb=0.0),
            LoadedOllamaModel(name="qwen3-embedding:0.6b", size_mb=100.0, vram_mb=0.0),
        ]
    )
    qwen = FakeQwen(LoadedQwenModel(loaded=True, mode="base", talker="talker.gguf"))
    lifecycle = ModelLifecycle(settings, coordinator, ollama=ollama, qwen=qwen)
    await asyncio.sleep(0.02)

    unloaded = await lifecycle.maybe_unload()

    assert unloaded == 3
    assert ollama.unloaded == ["qwen3.5:4b", "qwen3-embedding:0.6b"]
    assert qwen.unloaded is True
    assert lifecycle.status.unloads == 3
    assert lifecycle.status.ollama == ()
    assert lifecycle.status.qwen.loaded is False
    assert await lifecycle.maybe_unload() == 0
    await lifecycle.aclose()
    assert ollama.closed and qwen.closed


async def test_maybe_unload_waits_for_foreground_and_jobs(tmp_path: Path) -> None:
    settings = lifecycle_settings(tmp_path)
    coordinator = ResourceCoordinator(settings, probe=IdleProbe(), probe_cache_seconds=0)
    ollama = FakeOllama([LoadedOllamaModel(name="qwen3.5:4b")])
    qwen = FakeQwen(LoadedQwenModel(loaded=True, mode="base"))
    lifecycle = ModelLifecycle(settings, coordinator, ollama=ollama, qwen=qwen)
    await asyncio.sleep(0.02)

    coordinator.begin_foreground(ActivityKind.VOICE)
    try:
        assert await lifecycle.maybe_unload() == 0
    finally:
        coordinator.end_foreground(ActivityKind.VOICE)
    assert ollama.unloaded == []

    async def pending() -> bool:
        return True

    busy_jobs = ModelLifecycle(
        settings, coordinator, ollama=ollama, qwen=qwen, pending_jobs=pending
    )
    assert await busy_jobs.maybe_unload() == 0
    assert ollama.unloaded == []

    short = lifecycle_settings(tmp_path, resource_model_idle_unload_seconds=3600.0)
    patient = ModelLifecycle(short, coordinator, ollama=ollama, qwen=qwen)
    assert await patient.maybe_unload() == 0
    assert ollama.unloaded == []


async def test_maybe_unload_disabled_and_without_coordinator(tmp_path: Path) -> None:
    settings = lifecycle_settings(tmp_path, resource_model_idle_unload_seconds=0)
    coordinator = ResourceCoordinator(settings, probe=IdleProbe())
    ollama = FakeOllama([LoadedOllamaModel(name="qwen3.5:4b")])
    lifecycle = ModelLifecycle(
        settings, coordinator, ollama=ollama, qwen=FakeQwen(LoadedQwenModel())
    )
    await asyncio.sleep(0.02)
    assert await lifecycle.maybe_unload() == 0

    no_coordinator = ModelLifecycle(
        lifecycle_settings(tmp_path),
        None,
        ollama=ollama,
        qwen=FakeQwen(LoadedQwenModel(loaded=True)),
    )
    assert await no_coordinator.maybe_unload() == 0
    assert ollama.unloaded == []


async def test_refresh_survives_unavailable_runtimes(tmp_path: Path) -> None:
    class BrokenOllama:
        async def loaded(self) -> list[LoadedOllamaModel]:
            raise httpx.ConnectError("offline")

        async def unload(self, name: str) -> None:
            raise httpx.ConnectError("offline")

        async def aclose(self) -> None:
            pass

    class BrokenQwen:
        async def loaded(self) -> LoadedQwenModel:
            raise RuntimeError("offline")

        async def unload(self) -> bool:
            raise RuntimeError("offline")

        async def aclose(self) -> None:
            pass

    settings = lifecycle_settings(tmp_path)
    coordinator = ResourceCoordinator(settings, probe=IdleProbe())
    lifecycle = ModelLifecycle(
        settings, coordinator, ollama=BrokenOllama(), qwen=BrokenQwen()
    )
    await asyncio.sleep(0.02)

    snapshot = await lifecycle.refresh()
    assert snapshot.ollama == ()
    assert snapshot.qwen.loaded is False
    assert await lifecycle.maybe_unload() == 0


async def test_ollama_client_reads_ps_and_unloads() -> None:
    requests: list[tuple[str, str, dict[str, Any] | None]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = None
        if request.content:
            body = json.loads(request.content)
        requests.append((request.method, request.url.path, body))
        if request.url.path == "/api/ps":
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "qwen3.5:4b",
                            "size": 4 * 1024 * 1024,
                            "size_vram": 2 * 1024 * 1024,
                            "expires_at": "2026-12-26T15:05:05Z",
                        }
                    ]
                },
            )
        return httpx.Response(200, json={"done": True})

    async with httpx.AsyncClient(
        base_url="http://ollama", transport=httpx.MockTransport(handler)
    ) as client:
        ollama = OllamaModelClient("http://ollama", client=client)
        loaded = await ollama.loaded()
        await ollama.unload("qwen3.5:4b")

    assert loaded == [
        LoadedOllamaModel(
            name="qwen3.5:4b",
            size_mb=4.0,
            vram_mb=2.0,
            expires_at="2026-12-26T15:05:05Z",
        )
    ]
    assert requests == [
        ("GET", "/api/ps", None),
        ("POST", "/api/generate", {"model": "qwen3.5:4b", "keep_alive": 0}),
    ]


async def test_qwen_client_reads_health_and_unloads() -> None:
    state = {"loaded": True}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/health":
            return httpx.Response(
                200,
                json={"status": "ok", "model_loaded": state["loaded"], "mode": "base"},
            )
        if request.url.path == "/unload":
            if not state["loaded"]:
                return httpx.Response(409, json={"status": "busy"})
            state["loaded"] = False
            return httpx.Response(200, json={"status": "unloaded"})
        return httpx.Response(404)

    async with httpx.AsyncClient(
        base_url="http://qwen", transport=httpx.MockTransport(handler)
    ) as client:
        qwen = QwenRuntimeClient("http://qwen", client=client)
        assert (await qwen.loaded()).loaded is True
        assert await qwen.unload() is True
        assert (await qwen.loaded()).loaded is False
        assert await qwen.unload() is False


def test_health_reports_loaded_models(tmp_path: Path) -> None:
    settings = lifecycle_settings(
        tmp_path,
        resource_model_lifecycle_enabled=True,
    )
    ollama = FakeOllama(
        [LoadedOllamaModel(name="qwen3.5:4b", size_mb=4.0, vram_mb=0.0)]
    )
    qwen = FakeQwen(LoadedQwenModel(loaded=True, mode="base"))
    lifecycle = ModelLifecycle(settings, None, ollama=ollama, qwen=qwen)
    asyncio.run(lifecycle.refresh())

    app = create_app(
        settings,
        provider=FakeProvider(),
        model_lifecycle=lifecycle,
    )
    with TestClient(app) as client:
        body = client.get("/api/v1/health").json()

    assert body["models"] is not None
    assert body["models"]["ollama"][0]["name"] == "qwen3.5:4b"
    assert body["models"]["ollama"][0]["size_mb"] == 4.0
    assert body["models"]["qwen_loaded"] is True
    assert body["models"]["qwen_mode"] == "base"
    assert body["models"]["unloads"] == 0
