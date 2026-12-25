"""Координация локальных ресурсов: активный диалог важнее фоновых задач.

Принципы:
- foreground (чат, голос, TTS/STT, интерактивный поиск) никогда не ждёт фон;
- фоновые задачи получают доступ только в паузе диалога через один общий слот;
- ожидание не держит lease SQLite-очереди: задача не захватывается, пока нет допуска;
- оппортунистическая подготовка филлеров дополнительно проверяет CPU/RAM/GPU.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import StrEnum

from companion.core.config import Settings
from companion.resources.system import LinuxSystemProbe, SystemProbe, SystemResources

logger = logging.getLogger(__name__)


class ActivityKind(StrEnum):
    CHAT = "chat"
    VOICE = "voice"
    TTS = "tts"
    STT = "stt"
    RECALL = "recall"


class BackgroundPriority(StrEnum):
    BACKGROUND = "background"
    OPPORTUNISTIC = "opportunistic"


@dataclass(frozen=True)
class ResourceSnapshot:
    active: dict[str, int] = field(default_factory=dict)
    background_kind: str | None = None
    background_allowed: bool = False
    blocked_reason: str | None = None
    blocked_checks: int = 0
    last_probe: SystemResources | None = None


class _Waiters:
    """Неблокирующая рассылка пробуждения для ожидающих фоновых задач."""

    def __init__(self) -> None:
        self._events: set[asyncio.Event] = set()

    def register(self) -> asyncio.Event:
        event = asyncio.Event()
        self._events.add(event)
        return event

    def discard(self, event: asyncio.Event) -> None:
        self._events.discard(event)

    def notify_all(self) -> None:
        for event in list(self._events):
            event.set()


class ResourceCoordinator:
    def __init__(
        self,
        settings: Settings,
        *,
        probe: SystemProbe | None = None,
        probe_cache_seconds: float = 2.0,
    ) -> None:
        self._settings = settings
        self._probe = probe or LinuxSystemProbe()
        self._probe_cache_seconds = max(0.0, probe_cache_seconds)
        self._active: dict[str, int] = {kind.value: 0 for kind in ActivityKind}
        # Флаг владельца слота проверяется и выставляется без await между ними:
        # в event loop это атомарная операция, у asyncio.Lock нет blocking=False.
        self._background_owner: str | None = None
        self._waiters = _Waiters()
        self._blocked_checks = 0
        self._blocked_reason: str | None = None
        self._last_probe: SystemResources | None = None
        self._probe_at: float = 0.0

    # --- foreground ------------------------------------------------------

    def begin_foreground(self, kind: str | ActivityKind) -> None:
        key = str(kind)
        self._active[key] = self._active.get(key, 0) + 1

    def end_foreground(self, kind: str | ActivityKind) -> None:
        key = str(kind)
        count = self._active.get(key, 0)
        if count <= 1:
            self._active[key] = 0
        else:
            self._active[key] = count - 1
        self._waiters.notify_all()

    @asynccontextmanager
    async def foreground(self, kind: str | ActivityKind) -> AsyncIterator[None]:
        self.begin_foreground(kind)
        try:
            yield
        finally:
            self.end_foreground(kind)

    def _foreground_reason(self) -> str | None:
        for kind, count in self._active.items():
            if count > 0:
                return f"foreground:{kind}"
        return None

    def can_continue(self) -> bool:
        """Можно ли продолжать задачи внутри уже занятого фонового слота."""
        if self._foreground_reason() is not None:
            return False
        floor = self._settings.memory_job_min_free_memory_mb
        available = self._last_probe.available_memory_mb if self._last_probe else None
        return not (floor > 0 and available is not None and available < floor)

    def can_run_now(self) -> bool:
        """Быстрая синхронная проверка перед захватом нового фонового слота."""
        return self.can_continue() and self._background_owner is None

    # --- background ------------------------------------------------------

    @asynccontextmanager
    async def background(
        self,
        kind: str,
        *,
        priority: BackgroundPriority = BackgroundPriority.BACKGROUND,
    ) -> AsyncIterator[None]:
        """Ждёт безопасного окна, затем держит единственный фоновый слот."""
        waiter = self._waiters.register()
        try:
            while True:
                allowed, reason = self._allowed(priority)
                if allowed and self._background_owner is None:
                    self._background_owner = kind
                    break
                self._record_blocked(reason if not allowed else "background:busy")
                await waiter.wait()
                waiter.clear()
        finally:
            self._waiters.discard(waiter)

        try:
            yield
        finally:
            self._background_owner = None
            self._waiters.notify_all()

    @asynccontextmanager
    async def try_background(
        self,
        kind: str,
        *,
        priority: BackgroundPriority = BackgroundPriority.OPPORTUNISTIC,
    ) -> AsyncIterator[bool]:
        """Неблокирующая попытка: оппортунистическая задача пропускается, если занято."""
        allowed, reason = self._allowed(priority)
        if not allowed or self._background_owner is not None:
            self._record_blocked(reason if not allowed else "background:busy")
            yield False
            return
        self._background_owner = kind
        try:
            yield True
        finally:
            self._background_owner = None
            self._waiters.notify_all()

    def _allowed(self, priority: BackgroundPriority) -> tuple[bool, str | None]:
        reason = self._foreground_reason()
        if reason is not None:
            return False, reason
        if self._background_owner is not None:
            return False, f"background:{self._background_owner}"

        resources = self._read_probe()
        # Повторная проверка на случай подмены probe с побочными эффектами.
        reason = self._foreground_reason()
        if reason is not None:
            return False, reason
        if self._background_owner is not None:
            return False, f"background:{self._background_owner}"

        if priority == BackgroundPriority.OPPORTUNISTIC:
            denied = self._opportunistic_denial(resources)
            if denied is not None:
                return False, denied
        else:
            floor = self._settings.memory_job_min_free_memory_mb
            if floor > 0 and resources.available_memory_mb is not None:
                if resources.available_memory_mb < floor:
                    return False, "resources:memory"
        return True, None

    def _opportunistic_denial(self, resources: SystemResources) -> str | None:
        """Проверка условий для оппортунистической подготовки филлеров."""
        if resources.load_per_cpu is None or resources.available_memory_mb is None:
            return "resources:unavailable"
        if resources.load_per_cpu > self._settings.speech_filler_pregen_max_load_per_cpu:
            return "resources:cpu"
        gpu = resources.gpu_load_percent
        if gpu is not None and gpu > self._settings.speech_filler_pregen_max_gpu_load_percent:
            return "resources:gpu"
        if resources.available_memory_mb < self._settings.speech_filler_pregen_min_free_memory_mb:
            return "resources:memory"
        return None

    def _read_probe(self) -> SystemResources:
        now = time.monotonic()
        if self._last_probe is not None and now - self._probe_at < self._probe_cache_seconds:
            return self._last_probe
        try:
            result = self._probe.read()
        except Exception:
            logger.warning("Не удалось прочитать системные метрики", exc_info=True)
            result = SystemResources()
        self._last_probe = result
        self._probe_at = now
        return result

    def _record_blocked(self, reason: str | None) -> None:
        self._blocked_checks += 1
        self._blocked_reason = reason

    def snapshot(self) -> ResourceSnapshot:
        reason = self._foreground_reason()
        if reason is None and self._background_owner is not None:
            reason = f"background:{self._background_owner}"
        if reason is None and not self.can_continue():
            reason = "resources:memory"
        if reason is None:
            reason = self._blocked_reason
        return ResourceSnapshot(
            active=dict(self._active),
            background_kind=self._background_owner,
            background_allowed=self.can_run_now(),
            blocked_reason=reason,
            blocked_checks=self._blocked_checks,
            last_probe=self._last_probe,
        )


@asynccontextmanager
async def track_foreground(
    coordinator: ResourceCoordinator | None, kind: str | ActivityKind
) -> AsyncIterator[None]:
    """Учитывает интерактивную операцию, если координатор подключён."""
    if coordinator is None:
        yield
        return
    async with coordinator.foreground(kind):
        yield
