"""Тесты ResourceCoordinator: приоритет активного диалога и допуск фона."""

import asyncio
from pathlib import Path

import pytest

from companion.core.config import Settings
from companion.resources.coordinator import (
    ActivityKind,
    BackgroundPreempted,
    BackgroundPriority,
    ResourceCoordinator,
    track_foreground,
)
from companion.resources.system import SystemResources


class FakeProbe:
    def __init__(self, resources: SystemResources) -> None:
        self.resources = resources
        self.calls = 0

    def read(self) -> SystemResources:
        self.calls += 1
        return self.resources


def coordinator_settings(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'coordinator.db'}",
        "voice_enabled": False,
        "memory_job_min_free_memory_mb": 256,
    }
    values.update(overrides)
    return Settings(**values)


@pytest.mark.asyncio
async def test_foreground_blocks_background_until_all_activities_finish(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(
        coordinator_settings(tmp_path),
        probe=FakeProbe(SystemResources(4096.0, 0.1, 10.0)),
        probe_cache_seconds=0,
    )
    entered = asyncio.Event()
    released = asyncio.Event()

    async def background_job() -> None:
        async with coordinator.background("memory"):
            entered.set()
            await released.wait()

    coordinator.begin_foreground(ActivityKind.CHAT)
    coordinator.begin_foreground(ActivityKind.VOICE)
    task = asyncio.create_task(background_job())
    await asyncio.sleep(0.05)
    assert not entered.is_set()
    assert coordinator.snapshot().blocked_reason == "foreground:chat"

    coordinator.end_foreground(ActivityKind.CHAT)
    await asyncio.sleep(0.05)
    assert not entered.is_set()
    assert coordinator.snapshot().blocked_reason == "foreground:voice"

    coordinator.end_foreground(ActivityKind.VOICE)
    await asyncio.wait_for(entered.wait(), timeout=1.0)
    assert coordinator.snapshot().background_kind == "memory"
    released.set()
    await task
    assert coordinator.snapshot().background_kind is None


@pytest.mark.asyncio
async def test_foreground_never_waits_for_background_slot(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(
        coordinator_settings(tmp_path),
        probe=FakeProbe(SystemResources(4096.0, 0.1, 10.0)),
    )
    entered = asyncio.Event()
    release = asyncio.Event()

    async def background_job() -> None:
        async with coordinator.background("memory"):
            entered.set()
            await release.wait()

    task = asyncio.create_task(background_job())
    await asyncio.wait_for(entered.wait(), timeout=1.0)
    async with coordinator.foreground(ActivityKind.CHAT):
        assert coordinator.snapshot().active["chat"] == 1
        assert not coordinator.can_run_now()
        # Начало диалога прерывает текущую фоновую задачу и освобождает слот.
        with pytest.raises(BackgroundPreempted):
            await asyncio.wait_for(task, timeout=1.0)
        assert coordinator.snapshot().background_kind is None
        assert coordinator.snapshot().preemptions == 1
    assert coordinator.snapshot().active["chat"] == 0
    assert coordinator.can_run_now()
    release.set()


@pytest.mark.asyncio
async def test_foreground_releases_on_exception(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(coordinator_settings(tmp_path))
    with pytest.raises(RuntimeError):
        async with coordinator.foreground(ActivityKind.TTS):
            raise RuntimeError("boom")
    assert coordinator.snapshot().active["tts"] == 0
    assert coordinator.can_run_now()


@pytest.mark.asyncio
async def test_background_slot_serializes_memory_and_filler(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(
        coordinator_settings(tmp_path),
        probe=FakeProbe(SystemResources(8192.0, 0.1, 5.0)),
        probe_cache_seconds=0,
    )
    entered = asyncio.Event()
    release = asyncio.Event()

    async def memory_job() -> None:
        async with coordinator.background("memory"):
            entered.set()
            await release.wait()

    task = asyncio.create_task(memory_job())
    await asyncio.wait_for(entered.wait(), timeout=1.0)
    async with coordinator.try_background("filler") as admitted:
        assert not admitted
    assert coordinator.snapshot().blocked_reason == "background:memory"
    release.set()
    await task
    async with coordinator.try_background("filler") as admitted:
        assert admitted
    assert coordinator.snapshot().background_kind is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("resources", "reason"),
    [
        (SystemResources(8192.0, 0.9, 5.0), "resources:cpu"),
        (SystemResources(8192.0, 0.1, 90.0), "resources:gpu"),
        (SystemResources(64.0, 0.1, 5.0), "resources:memory"),
        (SystemResources(None, 0.1, 5.0), "resources:unavailable"),
        (SystemResources(None, None, None), "resources:unavailable"),
    ],
)
async def test_opportunistic_admission_checks_resources(
    tmp_path: Path, resources: SystemResources, reason: str
) -> None:
    coordinator = ResourceCoordinator(
        coordinator_settings(tmp_path), probe=FakeProbe(resources), probe_cache_seconds=0
    )
    async with coordinator.try_background("filler") as admitted:
        assert not admitted
    assert coordinator.snapshot().blocked_reason == reason


@pytest.mark.asyncio
async def test_memory_background_checks_ram_floor_and_fails_open(tmp_path: Path) -> None:
    low = ResourceCoordinator(
        coordinator_settings(tmp_path),
        probe=FakeProbe(SystemResources(64.0, 0.1, 5.0)),
        probe_cache_seconds=0,
    )
    async with low.try_background("memory", priority=BackgroundPriority.BACKGROUND) as admitted:
        assert not admitted
    assert low.snapshot().blocked_reason == "resources:memory"

    unknown = ResourceCoordinator(
        coordinator_settings(tmp_path),
        probe=FakeProbe(SystemResources()),
        probe_cache_seconds=0,
    )
    async with unknown.background("memory"):
        pass
    assert unknown.snapshot().background_kind is None


@pytest.mark.asyncio
async def test_background_slot_released_on_exception(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(
        coordinator_settings(tmp_path), probe=FakeProbe(SystemResources(4096.0, 0.1, 5.0))
    )
    with pytest.raises(RuntimeError):
        async with coordinator.background("memory"):
            assert not coordinator.can_run_now()
            raise RuntimeError("handler failed")
    assert coordinator.can_run_now()
    assert coordinator.snapshot().background_kind is None


@pytest.mark.asyncio
async def test_track_foreground_handles_none_and_coordinator(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(coordinator_settings(tmp_path))
    async with track_foreground(None, ActivityKind.RECALL):
        assert coordinator.can_run_now()
    async with track_foreground(coordinator, ActivityKind.RECALL):
        assert not coordinator.can_run_now()
        assert coordinator.snapshot().blocked_reason == "foreground:recall"
    assert coordinator.can_run_now()


@pytest.mark.asyncio
async def test_background_waiters_are_admitted_by_priority(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(
        coordinator_settings(tmp_path),
        probe=FakeProbe(SystemResources(8192.0, 0.1, 5.0)),
        probe_cache_seconds=0,
    )
    entered: dict[str, asyncio.Event] = {
        "low": asyncio.Event(),
        "high": asyncio.Event(),
    }
    release = asyncio.Event()

    async def waiter(kind: str, priority: BackgroundPriority) -> None:
        async with coordinator.background(kind, priority=priority):
            entered[kind].set()
            await release.wait()

    coordinator.begin_foreground(ActivityKind.CHAT)
    low = asyncio.create_task(waiter("low", BackgroundPriority.BACKGROUND))
    await asyncio.sleep(0.01)
    high = asyncio.create_task(waiter("high", BackgroundPriority.HIGH))
    await asyncio.sleep(0.01)
    assert coordinator.snapshot().waiting == ["high", "low"]

    coordinator.end_foreground(ActivityKind.CHAT)
    await asyncio.wait_for(entered["high"].wait(), timeout=1.0)
    assert not entered["low"].is_set()
    assert coordinator.snapshot().background_kind == "high"
    assert coordinator.snapshot().background_priority == "high"

    release.set()
    await asyncio.wait_for(entered["low"].wait(), timeout=1.0)
    await asyncio.gather(high, low)


@pytest.mark.asyncio
async def test_non_preemptible_background_finishes_when_foreground_starts(
    tmp_path: Path,
) -> None:
    coordinator = ResourceCoordinator(
        coordinator_settings(tmp_path),
        probe=FakeProbe(SystemResources(8192.0, 0.1, 5.0)),
        probe_cache_seconds=0,
    )
    entered = asyncio.Event()
    release = asyncio.Event()

    async def background_job() -> None:
        async with coordinator.background("memory", preemptible=False):
            entered.set()
            await release.wait()

    task = asyncio.create_task(background_job())
    await asyncio.wait_for(entered.wait(), timeout=1.0)
    coordinator.begin_foreground(ActivityKind.CHAT)
    await asyncio.sleep(0.02)
    assert not task.done()
    assert coordinator.snapshot().preemptions == 0
    assert coordinator.snapshot().background_kind == "memory"
    release.set()
    await task
    coordinator.end_foreground(ActivityKind.CHAT)
    assert coordinator.can_run_now()


@pytest.mark.asyncio
async def test_background_external_cancellation_is_not_preemption(tmp_path: Path) -> None:
    coordinator = ResourceCoordinator(
        coordinator_settings(tmp_path),
        probe=FakeProbe(SystemResources(8192.0, 0.1, 5.0)),
        probe_cache_seconds=0,
    )
    entered = asyncio.Event()

    async def background_job() -> None:
        async with coordinator.background("memory"):
            entered.set()
            await asyncio.Event().wait()

    task = asyncio.create_task(background_job())
    await asyncio.wait_for(entered.wait(), timeout=1.0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert coordinator.snapshot().preemptions == 0
    assert coordinator.can_run_now()
