from types import SimpleNamespace

from companion.resources import system
from companion.voice import filler_preloader


def test_gpu_usage_is_read_from_nvidia_smi(monkeypatch) -> None:
    monkeypatch.setattr(
        system.subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(stdout="12\n48\n"),
    )

    assert system.gpu_load_percent() == 48.0


def test_gpu_busy_blocks_idle_pregeneration_before_memory_check(monkeypatch) -> None:
    monkeypatch.setattr(system.os, "getloadavg", lambda: (0.1, 0.1, 0.1))
    monkeypatch.setattr(system.os, "cpu_count", lambda: 4)
    monkeypatch.setattr(filler_preloader, "gpu_load_percent", lambda: 82.0)
    monkeypatch.setattr(filler_preloader, "available_memory_mb", lambda: 8192.0)

    assert not filler_preloader._resources_allow_generation(
        min_free_memory_mb=512,
        max_load_per_cpu=0.75,
        max_gpu_load_percent=35,
    )
