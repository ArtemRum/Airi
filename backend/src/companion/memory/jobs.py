"""Persistent SQLite-очередь и воркер фоновых задач Memory Engine.

Одна задача обрабатывается за раз: это исключает параллельную тяжёлую
консолидацию и не мешает потоку ответа пользователю. За softly истёкшие lease
задачи повторно подхватываются после перезапуска приложения.
"""

import asyncio
import logging
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.memory.embeddings import EmbeddingPermanentError, EmbeddingTemporaryError
from companion.memory.extraction import MemoryExtractionError
from companion.memory.models import BackgroundJob
from companion.memory.store import MemoryStore
from companion.resources.coordinator import ResourceCoordinator

logger = logging.getLogger(__name__)

JobHandler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class JobRunner:
    def __init__(
        self,
        store: MemoryStore,
        settings: Settings,
        handlers: dict[str, JobHandler],
        *,
        coordinator: ResourceCoordinator | None = None,
    ) -> None:
        self._store = store
        self._settings = settings
        self._handlers = handlers
        self._coordinator = coordinator
        self._last_consolidation: float = 0.0
        self._last_prospective: float = 0.0

    async def run(self) -> None:
        while True:
            try:
                await self._schedule()
                if self._coordinator is None:
                    jobs = await self._store.claim_jobs(
                        self._settings.memory_job_batch_size,
                        self._settings.memory_job_lease_seconds,
                    )
                    if not jobs:
                        await asyncio.sleep(self._settings.memory_job_poll_interval)
                        continue
                    for job in jobs:
                        await self.process_job(job)
                    continue

                # На пустой очереди не трогаем координатор и не читаем метрики.
                stats = await self._store.job_stats()
                if stats["queued"] == 0 and stats["running"] == 0:
                    await asyncio.sleep(self._settings.memory_job_poll_interval)
                    continue

                # Задачи захватываются по одной только после допуска: ожидание
                # активного диалога не расходует lease и не увеличивает attempts.
                processed = 0
                async with self._coordinator.background("memory"):
                    while (
                        processed < self._settings.memory_job_batch_size
                        and self._coordinator.can_continue()
                    ):
                        jobs = await self._store.claim_jobs(
                            1, self._settings.memory_job_lease_seconds
                        )
                        if not jobs:
                            break
                        await self.process_job(jobs[0])
                        processed += 1
                if processed == 0:
                    await asyncio.sleep(self._settings.memory_job_poll_interval)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.warning("Ошибка цикла фоновых задач памяти", exc_info=True)
                await asyncio.sleep(self._settings.memory_job_poll_interval)

    async def process_job(self, job: BackgroundJob) -> None:
        """Обработка одной задачи: успех, корректный пропуск или ошибка с retry."""
        handler = self._handlers.get(job.kind)
        if handler is None:
            await self._store.fail_job(job.id, f"Неизвестный тип задачи: {job.kind}", retry=False)
            return
        try:
            result = await handler(job.payload_json)
            await self._store.complete_job(job.id, result)
        except asyncio.CancelledError:
            # Не помечаем задачу проваленной:lease истекёт и её подхватят.
            raise
        except EmbeddingTemporaryError as exc:
            # Временная недоступность Ollama: повторяем через задержку,
            # но не более max_attempts попыток.
            logger.warning("Задача %s будет повторена: %s", job.kind, exc)
            await self._store.fail_job(
                job.id,
                f"{type(exc).__name__}: {exc}",
                retry=True,
                retry_delay=self._settings.memory_embedding_retry_delay,
            )
        except EmbeddingPermanentError as exc:
            # Некорректная модель/ответ — повтор не поможет.
            logger.warning("Задача %s отклонена: %s", job.kind, exc)
            await self._store.fail_job(job.id, f"{type(exc).__name__}: {exc}", retry=False)
        except MemoryExtractionError as exc:
            # Извлечение фактов могло не состояться из-за временной недоступности LLM
            # или невалидного ответа: повторяем с задержкой и сохраняем причину.
            logger.warning("Задача %s будет повторена: %s", job.kind, exc)
            await self._store.fail_job(
                job.id,
                f"{type(exc).__name__}: {exc}",
                retry=True,
                retry_delay=self._settings.memory_extraction_retry_delay,
            )
        except Exception as exc:
            logger.warning("Задача %s не выполнена: %s", job.kind, exc)
            await self._store.fail_job(job.id, f"{type(exc).__name__}: {exc}", retry=True)

    async def _schedule(self) -> None:
        now = time.monotonic()
        last_activity = await self._store.last_activity()
        idle = False
        if last_activity is not None:
            idle = (utcnow() - last_activity) >= timedelta(
                seconds=self._settings.memory_consolidation_idle_seconds
            )
        if (
            self._settings.memory_consolidation_enabled
            and idle
            and now - self._last_consolidation
            >= self._settings.memory_consolidation_interval_seconds
        ):
            self._last_consolidation = now
            await self._store.enqueue(
                "consolidate", {}, key=f"consolidate:{int(time.time() // 60)}"
            )
        if now - self._last_prospective >= self._settings.memory_prospective_check_interval:
            self._last_prospective = now
            await self._store.enqueue(
                "prospective_check", {}, key=f"prospective:{int(time.time() // 60)}"
            )
