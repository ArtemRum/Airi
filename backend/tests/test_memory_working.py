"""Тесты TTL рабочих заметок (working memory)."""

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.db.session import Database
from companion.memory.service import MemoryService
from companion.schemas.memory import MemoryItemCreate


def working_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'working.db'}",
        "system_prompt": "Тест",
        "voice_enabled": False,
        "memory_extraction_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


async def make_service(tmp_path: Path, **overrides: Any) -> tuple[MemoryService, Database]:
    settings = working_settings(tmp_path, **overrides)
    database = Database(settings.database_url)
    await database.init()
    return MemoryService(database, settings), database


async def test_working_item_gets_default_ttl(tmp_path: Path) -> None:
    service, database = await make_service(tmp_path)
    before = utcnow()

    item = await service.create(
        MemoryItemCreate(kind="working", content="Активная цель: закончить отчёт")
    )

    assert item.expires_at is not None
    delta = item.expires_at.replace(tzinfo=None) - before
    assert timedelta(hours=23, minutes=59) < delta <= timedelta(hours=24, minutes=1)
    await database.close()


async def test_working_ttl_can_be_configured(tmp_path: Path) -> None:
    service, database = await make_service(tmp_path, memory_working_ttl_hours=2.0)
    before = utcnow()

    item = await service.create(
        MemoryItemCreate(kind="working", content="Короткая задача на два часа")
    )

    assert item.expires_at is not None
    delta = item.expires_at.replace(tzinfo=None) - before
    assert timedelta(hours=1, minutes=59) < delta <= timedelta(hours=2, minutes=1)
    await database.close()


async def test_working_explicit_expiry_is_preserved(tmp_path: Path) -> None:
    service, database = await make_service(tmp_path)
    explicit = datetime.now(UTC).replace(tzinfo=None) + timedelta(days=3)

    item = await service.create(
        MemoryItemCreate(
            kind="working",
            content="Задача со своим сроком",
            expires_at=explicit,
        )
    )

    assert item.expires_at == explicit
    await database.close()


async def test_working_ttl_zero_disables_default_expiry(tmp_path: Path) -> None:
    service, database = await make_service(tmp_path, memory_working_ttl_hours=0.0)

    item = await service.create(
        MemoryItemCreate(kind="working", content="Задача без срока")
    )

    assert item.expires_at is None
    await database.close()


async def test_other_kinds_do_not_get_working_ttl(tmp_path: Path) -> None:
    service, database = await make_service(tmp_path)

    item = await service.create(
        MemoryItemCreate(kind="semantic", content="Пользователь любит чай")
    )

    assert item.expires_at is None
    await database.close()


async def test_consolidation_archives_expired_working_item(tmp_path: Path) -> None:
    service, database = await make_service(tmp_path)
    item = await service.create(
        MemoryItemCreate(
            kind="working",
            content="Просроченная задача",
            expires_at=utcnow() - timedelta(minutes=5),
        )
    )

    stats = await service.consolidate()

    assert stats["archived_working"] >= 1
    updated = await service.get(item.id)
    assert updated is not None and updated.status == "archived"
    await database.close()
