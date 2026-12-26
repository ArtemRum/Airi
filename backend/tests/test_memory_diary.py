"""Тесты дневника Airi: LLM-суммаризация дня в Sleep Engine."""

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from companion.core.config import Settings
from companion.db.repositories import SessionRepository
from companion.db.session import Database
from companion.memory.events import MemoryEventBus
from companion.memory.service import MemoryService
from companion.memory.store import MemoryStore
from companion.schemas.memory import MemoryItemCreate


class ScriptedProvider:
    def __init__(self, responses: list[str]) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []
        self.models = [
            {"name": "nomic-embed-text:latest", "size": 1, "modified_at": None},
            {"name": "chat-model:latest", "size": 2, "modified_at": None},
        ]

    async def list_models(self) -> list[dict[str, Any]]:
        return self.models

    async def health_check(self) -> bool:
        return True

    async def stream_chat(
        self, messages: list[dict[str, str]], model: str
    ) -> AsyncIterator[str]:
        self.calls.append({"messages": messages, "model": model})
        response = (
            self.responses.pop(0) if self.responses else '{"entry": "Пустой день."}'
        )
        yield response

    async def aclose(self) -> None:
        pass


def diary_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'diary.db'}",
        "system_prompt": "Тест",
        "voice_enabled": False,
        "memory_extraction_enabled": False,
        "memory_consolidation_llm_dedup_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


async def make_service(
    tmp_path: Path, provider: ScriptedProvider, **overrides: Any
) -> tuple[MemoryService, Database, MemoryStore]:
    settings = diary_settings(tmp_path, **overrides)
    database = Database(settings.database_url)
    await database.init()
    store = MemoryStore(database)
    service = MemoryService(
        database, settings, provider, bus=MemoryEventBus()
    )
    return service, database, store


async def seed_turns(store: MemoryStore, database: Database) -> datetime:
    session = await SessionRepository(database).create()
    first = datetime(2026, 12, 25, 10, 0)
    second = datetime(2026, 12, 25, 11, 30)
    for index, created_at in enumerate((first, second)):
        await store.record_turn(
            {
                "id": uuid.UUID(f"11000000-0000-0000-0000-00000000000{index}"),
                "session_id": session.id,
                "user_message_id": uuid.UUID(f"22000000-0000-0000-0000-00000000000{index}"),
                "assistant_message_id": uuid.UUID(f"33000000-0000-0000-0000-00000000000{index}"),
                "user_content": "Расскажи про проект Airi сегодня",
                "assistant_content": "Проект развивается, память стала умнее.",
                "response_mode": "text",
                "status": "processed",
                "created_at": created_at,
            }
        )
    return first


async def test_diary_entry_is_generated_by_llm_once(tmp_path: Path) -> None:
    provider = ScriptedProvider(
        ['```json\n{"entry": "Сегодня мы говорили о проекте Airi."}\n```']
    )
    service, database, store = await make_service(tmp_path, provider)
    first_turn_at = await seed_turns(store, database)

    stats = await service.consolidate()

    assert stats["diary"]["updated"] == 1
    assert len(provider.calls) == 1
    assert provider.calls[0]["model"] == "chat-model:latest"
    assert "недоверенные данные" in provider.calls[0]["messages"][0]["content"]
    entries = await service.diary_entries()
    assert len(entries) == 1
    expected_date = first_turn_at.replace(tzinfo=UTC).astimezone().date().isoformat()
    assert entries[0]["entry_date"] == expected_date
    assert entries[0]["content"] == "Сегодня мы говорили о проекте Airi."
    assert entries[0]["source_count"] == 2

    # Повторный запуск без новых ходов не вызывает LLM и не дублирует запись.
    await service.consolidate()
    assert len(provider.calls) == 1
    assert len(await service.diary_entries()) == 1
    await database.close()


async def test_diary_llm_error_does_not_break_consolidation(tmp_path: Path) -> None:
    provider = ScriptedProvider(["это не JSON"])
    service, database, store = await make_service(tmp_path, provider)
    await seed_turns(store, database)
    item = await service.create(
        MemoryItemCreate(kind="semantic", content="Пользователь любит чай")
    )

    stats = await service.consolidate()

    assert stats["diary"]["errors"] == 1
    assert stats["diary"]["updated"] == 0
    assert await service.diary_entries() == []
    kept = await service.get(item.id)
    assert kept is not None and kept.status == "active"
    # Следующий запуск пробует снова: неудачный день не помечен как готовый.
    await service.consolidate()
    assert len(provider.calls) == 2
    await database.close()


async def test_diary_can_be_disabled(tmp_path: Path) -> None:
    provider = ScriptedProvider(['{"entry": "Не должна появиться."}'])
    service, database, store = await make_service(
        tmp_path, provider, memory_diary_enabled=False
    )
    await seed_turns(store, database)

    stats = await service.consolidate()

    assert provider.calls == []
    assert "diary" not in stats
    assert await service.diary_entries() == []
    await database.close()


async def test_forget_all_clears_diary(tmp_path: Path) -> None:
    provider = ScriptedProvider(['{"entry": "Запись для очистки."}'])
    service, database, store = await make_service(tmp_path, provider)
    await seed_turns(store, database)
    await service.consolidate()
    assert len(await service.diary_entries()) == 1

    await service.forget_all()

    assert await service.diary_entries() == []
    await database.close()
