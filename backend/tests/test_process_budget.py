"""Тесты наблюдения за процессами и бюджета RSS/CPU для фоновых задач."""

import asyncio
from dataclasses import asdict
from pathlib import Path
from typing import Any

import pytest

from companion.core.config import Settings
from companion.resources.coordinator import ActivityKind, ResourceCoordinator
from companion.resources.system import (
    LinuxProcessProbe,
    ProcessUsage,
    SystemResources,
    detect_process_role,
    parse_proc_stat,
)
from companion.schemas.chat import ResourceStatus


class SystemProbeStub:
    def read(self) -> SystemResources:
        return SystemResources(8192.0, 0.1, 5.0)


class MutableProcessProbe:
    def __init__(self, usages: list[ProcessUsage] | None = None) -> None:
        self.usages = usages or []

    def read(self) -> list[ProcessUsage]:
        return list(self.usages)


def budget_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'processes.db'}",
        "voice_enabled": False,
        "resource_process_rss_budget_mb": 1000.0,
        "resource_process_cpu_budget_percent": 250.0,
    }
    values.update(overrides)
    return Settings(**values)


def test_detect_process_role_and_parse_stat() -> None:
    assert detect_process_role(["python3", "qwen_ggml_service.py"]) == "qwen-tts"
    assert (
        detect_process_role(["python3", "/opt/Airi/tts-runtime/qwen_ggml_service.py"])
        == "qwen-tts"
    )
    assert detect_process_role(["/usr/local/bin/ollama", "serve"], "ollama") == "ollama"
    assert detect_process_role(["/usr/bin/uvicorn", "main:app"]) is None
    assert detect_process_role([], "ollama") is None

    stat = "123 (ollama runner) S 1 2 3 4 5 6 7 8 9 10 111 222 0 0"
    assert parse_proc_stat(stat) == (111, 222)
    with pytest.raises(ValueError):
        parse_proc_stat("broken")


@pytest.mark.parametrize(
    ("usages", "reason"),
    [
        (
            [
                ProcessUsage("ollama", 10, 600.0, 20.0),
                ProcessUsage("qwen-tts", 20, 500.0, 10.0),
            ],
            "resources:process-memory",
        ),
        (
            [
                ProcessUsage("ollama", 10, 600.0, 200.0),
                ProcessUsage("qwen-tts", 20, 100.0, 60.0),
            ],
            "resources:process-cpu",
        ),
    ],
)
async def test_process_budget_blocks_background_only(
    tmp_path: Path, usages: list[ProcessUsage], reason: str
) -> None:
    probe = MutableProcessProbe(usages)
    coordinator = ResourceCoordinator(
        budget_settings(tmp_path),
        probe=SystemProbeStub(),
        probe_cache_seconds=0,
        process_probe=probe,
        processes_cache_seconds=0,
        wait_retry_seconds=0.01,
    )

    assert not coordinator.can_run_now()
    snapshot = coordinator.snapshot()
    assert snapshot.blocked_reason == reason
    assert snapshot.background_allowed is False
    assert snapshot.processes == tuple(usages)

    status = ResourceStatus(**asdict(snapshot))
    assert status.processes[0].role == "ollama"
    assert status.processes[0].rss_mb == usages[0].rss_mb

    # Foreground не ждёт бюджет и не блокируется им.
    coordinator.begin_foreground(ActivityKind.CHAT)
    assert coordinator.snapshot().active["chat"] == 1
    coordinator.end_foreground(ActivityKind.CHAT)


async def test_background_retries_when_process_budget_frees(tmp_path: Path) -> None:
    probe = MutableProcessProbe(
        [ProcessUsage("ollama", 10, 900.0, 20.0), ProcessUsage("qwen-tts", 20, 300.0, 5.0)]
    )
    coordinator = ResourceCoordinator(
        budget_settings(tmp_path),
        probe=SystemProbeStub(),
        probe_cache_seconds=0,
        process_probe=probe,
        processes_cache_seconds=0,
        wait_retry_seconds=0.01,
    )
    granted = asyncio.Event()
    release = asyncio.Event()

    async def background_job() -> None:
        async with coordinator.background("memory"):
            granted.set()
            await release.wait()

    task = asyncio.create_task(background_job())
    await asyncio.sleep(0.05)
    assert not granted.is_set()
    assert coordinator.snapshot().waiting == ["memory"]

    probe.usages = [ProcessUsage("ollama", 10, 400.0, 20.0)]
    await asyncio.wait_for(granted.wait(), timeout=1.0)
    assert coordinator.snapshot().background_kind == "memory"
    release.set()
    await task
    assert coordinator.snapshot().background_kind is None


def test_linux_process_probe_reads_without_errors() -> None:
    probe = LinuxProcessProbe()
    result = probe.read()
    assert isinstance(result, list)
    for usage in result:
        assert usage.role in {"ollama", "qwen-tts"}
        assert usage.pid > 0
