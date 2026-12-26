"""Лёгкие системные метрики без внешних зависимостей и фоновых демонов."""

import os
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class SystemResources:
    """Последнее измерение; ``None`` означает, что метрика недоступна."""

    available_memory_mb: float | None = None
    load_per_cpu: float | None = None
    gpu_load_percent: float | None = None
    gpu_memory_used_mb: float | None = None
    gpu_memory_total_mb: float | None = None


class SystemProbe(Protocol):
    def read(self) -> SystemResources: ...


@dataclass(frozen=True)
class ProcessUsage:
    """Потребление одного отслеживаемого процесса."""

    role: str
    pid: int
    rss_mb: float | None = None
    cpu_percent: float | None = None


class ProcessProbe(Protocol):
    def read(self) -> list[ProcessUsage]: ...


def detect_process_role(argv: list[str], comm: str = "") -> str | None:
    """Определяет роль процесса по cmdline и имени; чужие процессы игнорируются."""
    if not argv:
        return None
    if any("qwen_ggml_service.py" in arg for arg in argv):
        return "qwen-tts"
    first = Path(argv[0]).name.lower()
    if first.startswith("ollama") or comm.strip().lower().startswith("ollama"):
        return "ollama"
    return None


def parse_proc_stat(content: str) -> tuple[int, int]:
    """Возвращает utime и stime из /proc/<pid>/stat с учётом пробелов в comm."""
    close = content.rfind(")")
    if close < 0:
        raise ValueError("Некорректный /proc/<pid>/stat")
    fields = content[close + 2 :].split()
    if len(fields) < 13:
        raise ValueError("Некорректный /proc/<pid>/stat")
    return int(fields[11]), int(fields[12])


class LinuxProcessProbe:
    """Читает RSS и CPU выбранных процессов из /proc без внешних зависимостей."""

    def __init__(self, *, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._previous: dict[int, tuple[int, float]] = {}

    def read(self) -> list[ProcessUsage]:
        proc = Path("/proc")
        if not proc.is_dir():
            return []
        now = self._clock()
        try:
            clock_ticks = float(os.sysconf("SC_CLK_TCK"))
        except (AttributeError, OSError, ValueError):
            clock_ticks = 100.0
        usages: list[ProcessUsage] = []
        seen: set[int] = set()
        try:
            entries = list(proc.iterdir())
        except OSError:
            return []
        for entry in entries:
            if not entry.name.isdigit():
                continue
            pid = int(entry.name)
            try:
                raw_argv = (entry / "cmdline").read_bytes().decode("utf-8", "replace")
                argv = [part for part in raw_argv.split("\0") if part]
                if not argv:
                    continue
                comm = (entry / "comm").read_text(encoding="utf-8", errors="replace")
                role = detect_process_role(argv, comm)
                if role is None:
                    continue
                rss_mb: float | None = None
                for line in (entry / "status").read_text(
                    encoding="utf-8", errors="replace"
                ).splitlines():
                    if line.startswith("VmRSS:"):
                        rss_mb = round(float(line.split()[1]) / 1024.0, 2)
                        break
                cpu_percent: float | None = None
                try:
                    utime, stime = parse_proc_stat(
                        (entry / "stat").read_text(encoding="utf-8", errors="replace")
                    )
                    ticks = utime + stime
                    previous = self._previous.get(pid)
                    if previous is not None and now > previous[1]:
                        delta = max(0, ticks - previous[0])
                        cpu_percent = round(
                            delta / clock_ticks / (now - previous[1]) * 100.0, 2
                        )
                    self._previous[pid] = (ticks, now)
                    seen.add(pid)
                except (OSError, ValueError, IndexError):
                    pass
                usages.append(
                    ProcessUsage(
                        role=role,
                        pid=pid,
                        rss_mb=rss_mb,
                        cpu_percent=cpu_percent,
                    )
                )
            except (OSError, ValueError):
                continue
        self._previous = {
            pid: value for pid, value in self._previous.items() if pid in seen
        }
        return usages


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


def gpu_memory_usage_mb() -> tuple[float | None, float | None]:
    """Занятая и полная память GPU из NVIDIA tooling или Linux DRM, если доступна."""
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=True,
            text=True,
            timeout=1.0,
        )
        pairs = []
        for line in result.stdout.splitlines():
            parts = [part.strip() for part in line.split(",")]
            if len(parts) != 2 or any(part.lower() == "n/a" for part in parts):
                continue
            try:
                pairs.append((float(parts[0]), float(parts[1])))
            except ValueError:
                continue
        if pairs:
            used, total = max(pairs, key=lambda pair: pair[1])
            return used, total
    except (OSError, subprocess.SubprocessError):
        pass

    pairs = []
    for device in Path("/sys/class/drm").glob("card*/device"):
        try:
            used = float((device / "mem_info_vram_used").read_text(encoding="ascii"))
            total = float((device / "mem_info_vram_total").read_text(encoding="ascii"))
        except (OSError, ValueError):
            continue
        pairs.append((used / (1024 * 1024), total / (1024 * 1024)))
    if pairs:
        return max(pairs, key=lambda pair: pair[1])
    return None, None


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
        self._gpu_memory: tuple[float | None, float | None] = (None, None)

    def _cached_gpu_load(self) -> float | None:
        now = time.monotonic()
        if self._gpu_at and now - self._gpu_at < self._gpu_cache_seconds:
            return self._gpu_value
        self._gpu_value = gpu_load_percent()
        self._gpu_memory = gpu_memory_usage_mb()
        self._gpu_at = now
        return self._gpu_value

    def read(self) -> SystemResources:
        gpu_load = self._cached_gpu_load()
        used, total = self._gpu_memory
        return SystemResources(
            available_memory_mb=available_memory_mb(),
            load_per_cpu=load_per_cpu(),
            gpu_load_percent=gpu_load,
            gpu_memory_used_mb=used,
            gpu_memory_total_mb=total,
        )
