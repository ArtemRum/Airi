"""Лёгкие системные метрики без внешних зависимостей и фоновых демонов."""

import os
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class SystemResources:
    """Последнее измерение; ``None`` означает, что метрика недоступна."""

    available_memory_mb: float | None = None
    load_per_cpu: float | None = None
    gpu_load_percent: float | None = None


class SystemProbe(Protocol):
    def read(self) -> SystemResources: ...


def gpu_load_percent() -> float | None:
    """Загрузка GPU из NVIDIA tooling или Linux DRM, если доступна."""
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=True,
            text=True,
            timeout=1.0,
        )
        values = [
            float(line.strip().replace("%", ""))
            for line in result.stdout.splitlines()
            if line.strip() and line.strip().lower() != "n/a"
        ]
        if values:
            return max(values)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass

    values = []
    for path in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent"):
        try:
            values.append(float(path.read_text(encoding="ascii").strip()))
        except (OSError, ValueError):
            continue
    return max(values) if values else None


def available_memory_mb() -> float | None:
    try:
        available_kb = next(
            int(line.split()[1])
            for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines()
            if line.startswith("MemAvailable:")
        )
    except (OSError, StopIteration, ValueError, IndexError):
        return None
    return available_kb / 1024.0


def load_per_cpu() -> float | None:
    try:
        return os.getloadavg()[0] / max(1, os.cpu_count() or 1)
    except (AttributeError, OSError):
        return None


class LinuxSystemProbe:
    """Читает /proc напрямую; редкий nvidia-smi кешируется, не блокируя event loop."""

    def __init__(self, gpu_cache_seconds: float = 10.0) -> None:
        self._gpu_cache_seconds = gpu_cache_seconds
        self._gpu_at: float = 0.0
        self._gpu_value: float | None = None

    def _cached_gpu_load(self) -> float | None:
        now = time.monotonic()
        if self._gpu_at and now - self._gpu_at < self._gpu_cache_seconds:
            return self._gpu_value
        self._gpu_value = gpu_load_percent()
        self._gpu_at = now
        return self._gpu_value

    def read(self) -> SystemResources:
        return SystemResources(
            available_memory_mb=available_memory_mb(),
            load_per_cpu=load_per_cpu(),
            gpu_load_percent=self._cached_gpu_load(),
        )
