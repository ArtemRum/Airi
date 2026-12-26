"""Тесты расписания консолидации памяти (интервал и ночное окно)."""

import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from companion.core.config import Settings
from companion.db.repositories import SessionRepository
from companion.db.session import Database
from companion.memory.jobs import JobRunner, in_night_window
from companion.memory.store import MemoryStore


def schedule_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'schedule.db'}",
        "system_prompt": "Тест",
        "voice_enabled": False,
        "memory_extraction_enabled": False,
        "memory_consolidation_enabled": True,
        "memory_consolidation_idle_seconds": 0,
        "memory_consolidation_interval_seconds": 3600,
        "memory_consolidation_schedule": "nightly",
        "memory_consolidation_night_start_hour": 2,
        "memory_consolidation_night_end_hour": 5,
    }
    values.update(overrides)
    return Settings(**values)


async def make_runner(
    tmp_path: Path, **overrides: Any
) -> tuple[JobRunner, MemoryStore, Database]:
    settings = schedule_settings(tmp_path, **overrides)
    database = Database(settings.database_url)
    await database.init()
    session = await SessionRepository(database).create()
    store = MemoryStore(database)
    await store.record_turn(
        {
            "id": uuid.uuid4(),
            "session_id": session.id,
            "user_message_id": uuid.uuid4(),
            "assistant_message_id": uuid.uuid4(),
            "user_content": "Привет",
            "assistant_content": "Здравствуй",
        }
    )
    return JobRunner(store, settings, {}), store, database


def test_night_window_handles_daytime_and_midnight_ranges() -> None:
    assert in_night_window(3, 2, 5)
    assert not in_night_window(5, 2, 5)
    assert not in_night_window(12, 2, 5)

    assert in_night_window(23, 23, 6)
    assert in_night_window(0, 23, 6)
    assert in_night_window(5, 23, 6)
    assert not in_night_window(6, 23, 6)
    assert in_night_window(15, 7, 7)


async def test_nightly_consolidation_runs_once_per_night(tmp_path: Path) -> None:
    runner, store, database = await make_runner(tmp_path)
    night = datetime(2026, 12, 26, 3, 0, tzinfo=UTC)

    async def consolidate_jobs():
        return [
            job
            for job in await store.list_jobs()
            if job.kind == "consolidate"
        ]

    await runner._schedule(now_local=night)
    jobs = await consolidate_jobs()
    assert len(jobs) == 1
    assert "consolidate:nightly:2026-12-26" in str(jobs[0].payload_json)

    # Повторный проход в ту же ночь не создаёт дубль.
    await runner._schedule(now_local=night)
    assert len(await consolidate_jobs()) == 1

    # Завершённая ночная задача не ставится заново в ту же дату.
    await store.complete_job(jobs[0].id, {})
    await runner._schedule(now_local=night)
    assert len(await consolidate_jobs()) == 1

    # Следующая ночь — новая задача.
    await runner._schedule(now_local=datetime(2026, 12, 27, 4, 30, tzinfo=UTC))
    assert len(await consolidate_jobs()) == 2
    await database.close()


async def test_nightly_consolidation_skips_daytime(tmp_path: Path) -> None:
    runner, store, database = await make_runner(tmp_path)

    await runner._schedule(now_local=datetime(2026, 12, 26, 12, 0, tzinfo=UTC))

    assert [
        job for job in await store.list_jobs() if job.kind == "consolidate"
    ] == []
    await database.close()


async def test_nightly_consolidation_waits_for_idle(tmp_path: Path) -> None:
    runner, store, database = await make_runner(
        tmp_path, memory_consolidation_idle_seconds=3600
    )

    await runner._schedule(now_local=datetime(2026, 12, 26, 3, 0, tzinfo=UTC))

    assert [
        job for job in await store.list_jobs() if job.kind == "consolidate"
    ] == []
    await database.close()


async def test_interval_schedule_still_works(tmp_path: Path) -> None:
    runner, store, database = await make_runner(
        tmp_path, memory_consolidation_schedule="interval"
    )

    async def consolidate_jobs():
        return [
            job
            for job in await store.list_jobs()
            if job.kind == "consolidate"
        ]

    await runner._schedule()
    assert len(await consolidate_jobs()) == 1

    await runner._schedule()
    first = await consolidate_jobs()
    assert len(first) == 1

    await runner._schedule()
    assert len(await consolidate_jobs()) == 1

    await store.complete_job(first[0].id, {})
    runner._last_consolidation = time.monotonic() - 7200
    await runner._schedule()
    assert len(await consolidate_jobs()) == 2
    await database.close()
