"""Интеграция ResourceCoordinator с JobRunner, чатом, голосом и health."""

import asyncio
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.db.repositories import SessionRepository
from companion.db.session import Database
from companion.llm.protocol import LLMError, LLMProvider
from companion.main import create_app
from companion.memory.jobs import JobRunner
from companion.memory.store import MemoryStore
from companion.resources.coordinator import ActivityKind, ResourceCoordinator
from companion.resources.system import SystemResources
from companion.services.chat import ChatService
from companion.voice.filler_preloader import IdleFillerPreloader
from companion.voice.manager import VoiceManager
from companion.voice.providers.tts_protocol import AudioChunk
from tests.fakes import FakeProvider


class RichProbe:
    def read(self) -> SystemResources:
        return SystemResources(8192.0, 0.1, 5.0)


def make_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'resources.db'}",
        "voice_enabled": False,
        "resource_model_lifecycle_enabled": False,
        "resource_process_monitor_enabled": False,
        "memory_job_poll_interval": 0.01,
    }
    values.update(overrides)
    return Settings(**values)


async def test_job_runner_does_not_claim_while_foreground_active(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    database = Database(settings.database_url)
    await database.init()
    store = MemoryStore(database)
    coordinator = ResourceCoordinator(settings, probe=RichProbe(), probe_cache_seconds=0)
    job = await store.enqueue("prospective_check", {}, key="test-check")

    claims = 0
    original_claim = store.claim_jobs

    async def counting_claim(*args: Any, **kwargs: Any) -> Any:
        nonlocal claims
        claims += 1
        return await original_claim(*args, **kwargs)

    store.claim_jobs = counting_claim  # type: ignore[method-assign]
    async def handler(_payload: dict[str, Any]) -> dict[str, Any]:
        return {"ok": True}

    runner = JobRunner(
        store, settings, {"prospective_check": handler}, coordinator=coordinator
    )
    task = asyncio.create_task(runner.run())

    async with coordinator.foreground(ActivityKind.CHAT):
        await asyncio.sleep(0.08)
        assert claims == 0
        current = await store.get_job(job.id)
        assert current is not None
        assert current.status == "queued"
        assert current.attempts == 0

    async def wait_for_completion() -> None:
        while True:
            current = await store.get_job(job.id)
            if current is not None and current.status == "completed":
                return
            await asyncio.sleep(0.02)

    await asyncio.wait_for(wait_for_completion(), timeout=2.0)
    assert claims >= 1
    current = await store.get_job(job.id)
    assert current is not None and current.status == "completed"
    assert current.attempts == 1
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await database.close()


class GatedProvider(FakeProvider):
    def __init__(self, started: asyncio.Event, release: asyncio.Event) -> None:
        super().__init__(tokens=["готово"])
        self.started = started
        self.release = release

    async def stream_chat(self, messages: list[dict[str, str]], model: str) -> Any:
        self.started.set()
        await self.release.wait()
        for token in self.tokens:
            yield token


async def test_chat_service_marks_foreground_during_and_after_generation(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    database = Database(settings.database_url)
    await database.init()
    session = await SessionRepository(database).create()
    coordinator = ResourceCoordinator(settings, probe=RichProbe())
    started, release = asyncio.Event(), asyncio.Event()
    chat = ChatService(database, GatedProvider(started, release), settings, coordinator=coordinator)

    events: list[Any] = []

    async def consume() -> None:
        async for event in chat.generate(
            request_id=uuid.uuid4(),
            session_id=session.id,
            content="Привет, как дела?",
            model="fake-model:latest",
        ):
            events.append(event)

    task = asyncio.create_task(consume())
    await asyncio.wait_for(started.wait(), timeout=2.0)
    assert coordinator.snapshot().active["chat"] == 1
    assert coordinator.snapshot().blocked_reason == "foreground:chat"
    release.set()
    await task
    assert events[-1].__class__.__name__ == "ChatCompleted"
    assert coordinator.snapshot().active["chat"] == 0
    assert coordinator.can_run_now()
    await database.close()


async def test_chat_service_releases_foreground_on_provider_error(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    database = Database(settings.database_url)
    await database.init()
    session = await SessionRepository(database).create()
    coordinator = ResourceCoordinator(settings, probe=RichProbe())
    provider: LLMProvider = FakeProvider(error=LLMError("Ollama недоступна"))
    chat = ChatService(database, provider, settings, coordinator=coordinator)
    with pytest.raises(LLMError):
        async for _ in chat.generate(
            request_id=uuid.uuid4(),
            session_id=session.id,
            content="Текст для проверки ошибки",
            model="fake-model:latest",
        ):
            pass
    assert coordinator.snapshot().active["chat"] == 0
    await database.close()


def test_voice_manager_activity_uses_coordinator(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, voice_enabled=True)
    coordinator = ResourceCoordinator(settings, probe=RichProbe())
    manager = VoiceManager(settings, coordinator)
    manager.begin_activity()
    manager.begin_activity()
    assert coordinator.snapshot().active["voice"] == 2
    manager.end_activity()
    assert not coordinator.can_run_now()
    manager.end_activity()
    assert coordinator.can_run_now()


class CountingTTS:
    def __init__(self) -> None:
        self.calls = 0

    async def generate_next_filler(self) -> dict[str, object]:
        self.calls += 1
        return {"status": "complete"}


class DesignStubTTS:
    def __init__(self, observed: list[int], coordinator_holder: dict[str, Any]) -> None:
        self.observed = observed
        self.holder = coordinator_holder

    async def design_voice(self, text: str, instruct: str) -> AudioChunk:
        coordinator: ResourceCoordinator | None = self.holder.get("coordinator")
        self.observed.append(coordinator.snapshot().active["tts"] if coordinator else -1)
        return AudioChunk(data=b"\x00\x00" * 100, sample_rate=24000)

    async def aclose(self) -> None:
        pass


async def test_filler_preloader_respects_foreground_and_background_slot(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        voice_enabled=True,
        speech_filler_pregen_idle_seconds=10,
        speech_filler_pregen_interval_seconds=2,
    )
    coordinator = ResourceCoordinator(settings, probe=RichProbe(), probe_cache_seconds=0)
    manager = VoiceManager(settings, coordinator)
    tts = CountingTTS()
    manager.tts = tts  # type: ignore[assignment]
    manager._last_activity = time.monotonic() - 30
    preloader = IdleFillerPreloader(manager, coordinator)
    task = asyncio.create_task(preloader.run())

    async with coordinator.foreground(ActivityKind.CHAT):
        await asyncio.sleep(2.3)
        assert tts.calls == 0
    async with coordinator.background("memory"):
        await asyncio.sleep(2.3)
        assert tts.calls == 0

    async def wait_for_generation() -> None:
        while tts.calls < 1:
            await asyncio.sleep(0.05)

    await asyncio.wait_for(wait_for_generation(), timeout=4.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task


def test_health_reports_coordinator_snapshot(client: TestClient) -> None:
    body = client.get("/api/v1/health").json()
    resources = body["resources"]
    assert resources is not None
    assert "chat" in resources["active"]
    assert resources["blocked_checks"] >= 0


def test_health_with_coordinator_disabled(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, resource_coordinator_enabled=False)
    app = create_app(settings, provider=FakeProvider())
    with TestClient(app) as test_client:
        assert test_client.get("/api/v1/health").json()["resources"] is None


def test_voice_design_preview_marks_tts_foreground(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, voice_enabled=True)
    holder: dict[str, Any] = {}
    observed: list[int] = []
    manager = VoiceManager(settings)
    manager.tts = DesignStubTTS(observed, holder)  # type: ignore[assignment]
    app = create_app(settings, provider=FakeProvider(), voice_manager=manager)

    with TestClient(app) as test_client:
        holder["coordinator"] = app.state.resource_coordinator
        response = test_client.post(
            "/api/v1/voice/design/preview",
            json={"text": "Проверка", "instruct": "спокойно"},
        )
        assert response.status_code == 200
        assert observed == [1]
        assert app.state.resource_coordinator.snapshot().active["tts"] == 0


async def test_coordinator_waiter_cancellation_does_not_leak_slot(tmp_path: Path) -> None:
    """Ожидание фона при активном чате не оставляет слот занятым после отмены."""
    settings = make_settings(tmp_path)
    coordinator = ResourceCoordinator(settings, probe=RichProbe())
    coordinator.begin_foreground(ActivityKind.VOICE)

    async def wait_for_slot() -> None:
        async with coordinator.background("memory"):
            pass

    task = asyncio.create_task(wait_for_slot())
    await asyncio.sleep(0.02)
    assert not coordinator.can_run_now()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    coordinator.end_foreground(ActivityKind.VOICE)
    assert coordinator.can_run_now()


async def test_job_runner_preempts_current_job_and_requeues(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        memory_consolidation_enabled=False,
        memory_prospective_check_interval=10**12,
    )
    database = Database(settings.database_url)
    await database.init()
    store = MemoryStore(database)
    coordinator = ResourceCoordinator(settings, probe=RichProbe(), probe_cache_seconds=0)
    job = await store.enqueue("prospective_check", {}, key="preempt-me")
    started = asyncio.Event()
    calls = 0

    async def handler(_payload: dict[str, Any]) -> dict[str, Any]:
        nonlocal calls
        calls += 1
        if calls == 1:
            started.set()
            await asyncio.Event().wait()
        return {"ok": True}

    runner = JobRunner(store, settings, {"prospective_check": handler}, coordinator=coordinator)
    task = asyncio.create_task(runner.run())
    await asyncio.wait_for(started.wait(), timeout=2.0)
    assert coordinator.snapshot().background_kind == "memory"

    coordinator.begin_foreground(ActivityKind.CHAT)

    async def wait_for_requeue() -> None:
        while True:
            current = await store.get_job(job.id)
            if current is not None and current.status == "queued" and current.lease_until is None:
                return
            await asyncio.sleep(0.01)

    try:
        await asyncio.wait_for(wait_for_requeue(), timeout=2.0)
        current = await store.get_job(job.id)
        assert current is not None and current.attempts == 0
        assert calls == 1
        assert coordinator.snapshot().preemptions == 1
    finally:
        coordinator.end_foreground(ActivityKind.CHAT)

    async def wait_for_completion() -> None:
        while True:
            current = await store.get_job(job.id)
            if current is not None and current.status == "completed":
                return
            await asyncio.sleep(0.01)

    await asyncio.wait_for(wait_for_completion(), timeout=2.0)
    current = await store.get_job(job.id)
    assert current is not None and current.attempts == 1
    assert calls == 2
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await database.close()


async def test_job_runner_processes_high_priority_job_first(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        memory_consolidation_enabled=False,
        memory_prospective_check_interval=10**12,
    )
    database = Database(settings.database_url)
    await database.init()
    store = MemoryStore(database)
    coordinator = ResourceCoordinator(settings, probe=RichProbe(), probe_cache_seconds=0)
    order: list[str] = []

    async def handler(kind: str) -> dict[str, Any]:
        order.append(kind)
        return {"ok": True}

    coordinator.begin_foreground(ActivityKind.CHAT)
    await store.enqueue("consolidate", {}, key="priority-low")
    await store.enqueue("embed_item", {}, key="priority-high")
    runner = JobRunner(
        store,
        settings,
        {
            "consolidate": lambda _payload: handler("consolidate"),
            "embed_item": lambda _payload: handler("embed_item"),
        },
        coordinator=coordinator,
    )
    task = asyncio.create_task(runner.run())
    await asyncio.sleep(0.05)
    assert order == []

    coordinator.end_foreground(ActivityKind.CHAT)

    async def wait_both() -> None:
        while len(order) < 2:
            await asyncio.sleep(0.01)

    await asyncio.wait_for(wait_both(), timeout=2.0)
    assert order == ["embed_item", "consolidate"]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    await database.close()


class BlockingTTS:
    def __init__(self) -> None:
        self.started = asyncio.Event()
        self.calls = 0

    async def generate_next_filler(self) -> dict[str, object]:
        self.calls += 1
        if self.calls == 1:
            self.started.set()
            await asyncio.Event().wait()
        return {"status": "complete"}


async def test_filler_preloader_survives_preemption_and_retries(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        voice_enabled=True,
        speech_filler_pregen_idle_seconds=10,
        speech_filler_pregen_interval_seconds=2,
    )
    coordinator = ResourceCoordinator(settings, probe=RichProbe(), probe_cache_seconds=0)
    manager = VoiceManager(settings, coordinator)
    tts = BlockingTTS()
    manager.tts = tts  # type: ignore[assignment]
    manager._last_activity = time.monotonic() - 30
    preloader = IdleFillerPreloader(manager, coordinator)
    task = asyncio.create_task(preloader.run())
    await asyncio.wait_for(tts.started.wait(), timeout=4.0)
    assert coordinator.snapshot().background_kind == "filler"

    coordinator.begin_foreground(ActivityKind.CHAT)
    await asyncio.sleep(0.05)
    assert not task.done()
    assert coordinator.snapshot().background_kind is None
    assert coordinator.snapshot().preemptions == 1
    coordinator.end_foreground(ActivityKind.CHAT)

    async def wait_second_call() -> None:
        while tts.calls < 2:
            await asyncio.sleep(0.05)

    await asyncio.wait_for(wait_second_call(), timeout=4.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
