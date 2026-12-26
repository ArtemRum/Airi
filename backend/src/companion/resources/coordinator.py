"""Координация локальных ресурсов: активный диалог важнее фоновых задач.

Принципы:
- foreground (чат, голос, TTS/STT, интерактивный поиск) никогда не ждёт фон;
- фоновые задачи получают доступ только в паузе диалога через один общий слот;
- ожидание не держит lease SQLite-очереди: задача не захватывается, пока нет допуска;
- у фоновых задач есть приоритеты: HIGH, BACKGROUND и OPPORTUNISTIC;
- начало интерактивной активности прерывает текущую preemptible фоновую задачу,
  она получает BackgroundPreempted и возвращает работу в очередь.
"""

import asyncio
import logging
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from companion.core.config import Settings
from companion.resources.system import (
    LinuxSystemProbe,
    ProcessProbe,
    ProcessUsage,
    SystemProbe,
    SystemResources,
)

logger = logging.getLogger(__name__)


class ActivityKind(StrEnum):
    CHAT = "chat"
    VOICE = "voice"
    TTS = "tts"
    STT = "stt"
    RECALL = "recall"


class BackgroundPriority(StrEnum):
    HIGH = "high"
    BACKGROUND = "background"
    OPPORTUNISTIC = "opportunistic"


PRIORITY_RANK: dict[BackgroundPriority, int] = {
    BackgroundPriority.HIGH: 0,
    BackgroundPriority.BACKGROUND: 1,
    BackgroundPriority.OPPORTUNISTIC: 2,
}


class BackgroundPreempted(Exception):
    """Фоновая задача прервана началом интерактивной активности."""

    def __init__(self, kind: str) -> None:
        super().__init__(f"Фоновая задача '{kind}' прервана активным диалогом")
        self.kind = kind


@dataclass(frozen=True)
class ResourceSnapshot:
    active: dict[str, int] = field(default_factory=dict)
    background_kind: str | None = None
    background_priority: str | None = None
    background_allowed: bool = False
    blocked_reason: str | None = None
    blocked_checks: int = 0
    preemptions: int = 0
    waiting: list[str] = field(default_factory=list)
    processes: tuple[ProcessUsage, ...] = ()
    last_probe: SystemResources | None = None


@dataclass
class BackgroundLease:
    """Владение единственным фоновым слотом на время одной операции."""

    kind: str
    priority: BackgroundPriority
    task: asyncio.Task[Any] | None
    preemptible: bool = True
    preempted: bool = False


@dataclass
class _Waiter:
    kind: str
    priority: BackgroundPriority
    task: asyncio.Task[Any] | None
    preemptible: bool
    event: asyncio.Event = field(default_factory=asyncio.Event)
    lease: BackgroundLease | None = None


class ResourceCoordinator:
    def __init__(
        self,
        settings: Settings,
        *,
        probe: SystemProbe | None = None,
        probe_cache_seconds: float = 2.0,
        process_probe: ProcessProbe | None = None,
        processes_cache_seconds: float = 2.0,
        wait_retry_seconds: float = 1.0,
    ) -> None:
        self._settings = settings
        self._probe = probe or LinuxSystemProbe()
        self._probe_cache_seconds = max(0.0, probe_cache_seconds)
        self._process_probe = process_probe
        self._processes_cache_seconds = max(0.0, processes_cache_seconds)
        self._processes: tuple[ProcessUsage, ...] | None = None
        self._processes_at: float = 0.0
        self._wait_retry_seconds = max(0.01, wait_retry_seconds)
        self._active: dict[str, int] = {kind.value: 0 for kind in ActivityKind}
        # Слот проверяется и выставляется без await между ними: в event loop это
        # атомарная операция, у asyncio.Lock нет blocking=False.
        self._lease: BackgroundLease | None = None
        self._waiters: list[_Waiter] = []
        self._blocked_checks = 0
        self._blocked_reason: str | None = None
        self._preemptions = 0
        self._last_probe: SystemResources | None = None
        self._probe_at: float = 0.0
        self._idle_since: float | None = None
        self._refresh_idle()

    # --- foreground ------------------------------------------------------

    def begin_foreground(self, kind: str | ActivityKind) -> None:
        key = str(kind)
        self._active[key] = self._active.get(key, 0) + 1
        self._refresh_idle()
        self._preempt_running_background()

    def end_foreground(self, kind: str | ActivityKind) -> None:
        key = str(kind)
        count = self._active.get(key, 0)
        if count <= 1:
            self._active[key] = 0
        else:
            self._active[key] = count - 1
        self._refresh_idle()
        self._dispatch()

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

    def _preempt_running_background(self) -> None:
        lease = self._lease
        if lease is None or not lease.preemptible or lease.preempted:
            return
        task = lease.task
        if task is None or task.done():
            return
        try:
            current = asyncio.current_task()
        except RuntimeError:
            current = None
        if task is current:
            return
        lease.preempted = True
        self._preemptions += 1
        task.cancel()

    def can_continue(self) -> bool:
        """Можно ли продолжать задачи внутри уже занятого фонового слота."""
        if self._foreground_reason() is not None:
            return False
        floor = self._settings.memory_job_min_free_memory_mb
        available = self._last_probe.available_memory_mb if self._last_probe else None
        return not (floor > 0 and available is not None and available < floor)

    def can_run_now(self) -> bool:
        """Быстрая синхронная проверка перед захватом нового фонового слота."""
        return (
            self.can_continue()
            and self._lease is None
            and self._process_budget_denial() is None
        )

    def is_idle(self) -> bool:
        """Нет foreground, фонового слота и ожидающих задач."""
        return (
            self._foreground_reason() is None
            and self._lease is None
            and not self._waiters
        )

    def idle_seconds(self) -> float:
        """Сколько секунд длится полный простой без диалога и фоновых задач."""
        if not self.is_idle() or self._idle_since is None:
            return 0.0
        return max(0.0, time.monotonic() - self._idle_since)

    def _refresh_idle(self) -> None:
        if self.is_idle():
            if self._idle_since is None:
                self._idle_since = time.monotonic()
        else:
            self._idle_since = None

    # --- background ------------------------------------------------------

    @asynccontextmanager
    async def background(
        self,
        kind: str,
        *,
        priority: BackgroundPriority = BackgroundPriority.BACKGROUND,
        preemptible: bool = True,
    ) -> AsyncIterator[BackgroundLease]:
        """Ждёт безопасного окна с учётом приоритета, затем держит фоновый слот."""
        waiter = _Waiter(
            kind=kind,
            priority=priority,
            task=asyncio.current_task(),
            preemptible=preemptible,
        )
        self._waiters.append(waiter)
        self._refresh_idle()
        self._dispatch()
        try:
            while waiter.lease is None:
                try:
                    await asyncio.wait_for(
                        waiter.event.wait(), timeout=self._wait_retry_seconds
                    )
                except TimeoutError:
                    # Бюджет ресурсов мог освободиться без события foreground.
                    self._dispatch()
        except asyncio.CancelledError:
            if waiter in self._waiters:
                self._waiters.remove(waiter)
            elif waiter.lease is not None:
                self._release_lease(waiter.lease)
            self._refresh_idle()
            self._dispatch()
            raise

        lease = waiter.lease
        assert lease is not None
        try:
            yield lease
        except asyncio.CancelledError:
            if lease.preempted:
                raise BackgroundPreempted(lease.kind) from None
            raise
        finally:
            self._release_lease(lease)

    @asynccontextmanager
    async def try_background(
        self,
        kind: str,
        *,
        priority: BackgroundPriority = BackgroundPriority.OPPORTUNISTIC,
        preemptible: bool = True,
    ) -> AsyncIterator[bool]:
        """Неблокирующая попытка: задача пропускается, если слот занят."""
        # Сначала даём шанс уже ожидающим приоритетным задачам.
        self._dispatch()
        allowed, reason = self._allowed(priority)
        if not allowed or self._lease is not None:
            self._record_blocked(reason if not allowed else f"background:{self._lease.kind}")
            yield False
            return
        if self._waiters:
            # Приоритетная очередь важнее неблокирующей оппортунистической попытки.
            self._record_blocked("background:queued")
            yield False
            return

        lease = BackgroundLease(
            kind=kind,
            priority=priority,
            task=asyncio.current_task(),
            preemptible=preemptible,
        )
        self._lease = lease
        self._refresh_idle()
        try:
            yield True
        except asyncio.CancelledError:
            if lease.preempted:
                raise BackgroundPreempted(lease.kind) from None
            raise
        finally:
            self._release_lease(lease)

    def _dispatch(self) -> None:
        """Выдаёт свободный слот самому приоритетному ожидающему, если можно."""
        self._refresh_idle()
        if self._lease is not None:
            return
        while self._waiters:
            if self._foreground_reason() is not None:
                self._refresh_idle()
                return
            self._waiters.sort(key=lambda waiter: PRIORITY_RANK[waiter.priority])
            waiter = self._waiters[0]
            if waiter.task is not None and waiter.task.done():
                self._waiters.pop(0)
                continue
            allowed, reason = self._allowed(waiter.priority)
            if not allowed:
                self._record_blocked(reason)
                self._refresh_idle()
                return
            self._waiters.pop(0)
            lease = BackgroundLease(
                kind=waiter.kind,
                priority=waiter.priority,
                task=waiter.task,
                preemptible=waiter.preemptible,
            )
            self._lease = lease
            waiter.lease = lease
            waiter.event.set()
            self._refresh_idle()
            return
        self._refresh_idle()

    def _release_lease(self, lease: BackgroundLease) -> None:
        if self._lease is lease:
            self._lease = None
            self._dispatch()
            self._refresh_idle()

    def _allowed(self, priority: BackgroundPriority) -> tuple[bool, str | None]:
        reason = self._foreground_reason()
        if reason is not None:
            return False, reason
        if self._lease is not None:
            return False, f"background:{self._lease.kind}"
        process_reason = self._process_budget_denial()
        if process_reason is not None:
            return False, process_reason

        resources = self._read_probe()
        # Повторная проверка на случай подмены probe с побочными эффектами.
        reason = self._foreground_reason()
        if reason is not None:
            return False, reason
        if self._lease is not None:
            return False, f"background:{self._lease.kind}"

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

    def _read_processes(self) -> tuple[ProcessUsage, ...]:
        if self._process_probe is None:
            return ()
        now = time.monotonic()
        if (
            self._processes is not None
            and now - self._processes_at < self._processes_cache_seconds
        ):
            return self._processes
        try:
            result = tuple(self._process_probe.read())
        except Exception:
            logger.warning("Не удалось прочитать потребление процессов", exc_info=True)
            result = ()
        self._processes = result
        self._processes_at = now
        return result

    def _process_budget_denial(self) -> str | None:
        processes = self._read_processes()
        if not processes:
            return None
        rss_budget = self._settings.resource_process_rss_budget_mb
        if rss_budget > 0:
            total_rss = sum(process.rss_mb or 0.0 for process in processes)
            if total_rss > rss_budget:
                return "resources:process-memory"
        cpu_budget = self._settings.resource_process_cpu_budget_percent
        if cpu_budget > 0:
            total_cpu = sum(process.cpu_percent or 0.0 for process in processes)
            if total_cpu > cpu_budget:
                return "resources:process-cpu"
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
        if reason is None and self._lease is not None:
            reason = f"background:{self._lease.kind}"
        if reason is None and not self.can_continue():
            reason = "resources:memory"
        if reason is None:
            reason = self._process_budget_denial() or self._blocked_reason
        waiting = [
            waiter.kind
            for waiter in sorted(self._waiters, key=lambda item: PRIORITY_RANK[item.priority])
        ]
        return ResourceSnapshot(
            active=dict(self._active),
            background_kind=self._lease.kind if self._lease is not None else None,
            background_priority=(
                self._lease.priority.value if self._lease is not None else None
            ),
            background_allowed=self.can_run_now(),
            blocked_reason=reason,
            blocked_checks=self._blocked_checks,
            preemptions=self._preemptions,
            waiting=waiting,
            processes=self._read_processes(),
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
