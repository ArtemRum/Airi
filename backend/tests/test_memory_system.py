"""Тесты полной Memory System: FTS5, embeddings, RRF, очередь, сон, prospective."""

import json
import uuid
from datetime import timedelta
from pathlib import Path

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.db.repositories import SessionRepository
from companion.db.session import Database
from companion.memory.consolidation import Consolidator
from companion.memory.events import MemoryEventBus
from companion.memory.models import MemorySource
from companion.memory.repository import MemoryRepository
from companion.memory.service import MemoryService
from companion.memory.store import MemoryStore
from companion.schemas.memory import (
    MemoryItemCreate,
    MemoryItemUpdate,
    MemoryRelationCreate,
)


class FakeEmbeddings:
    def __init__(self, dimension: int = 4) -> None:
        self.model = "fake-embed"
        self.dimension = dimension
        self.calls: list[list[str]] = []
        self.fail = False

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        self.calls.append(texts)
        if self.fail:
            return None
        return [[1.0, 0.0, 0.0, 0.0][: self.dimension] for _ in texts]


def memory_settings(tmp_path: Path, **overrides: object) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'system.db'}",
        system_prompt="Тест",
        voice_enabled=False,
        memory_extraction_enabled=False,
        **overrides,
    )


async def make(tmp_path: Path, settings: Settings, embeddings=None):
    database = Database(settings.database_url)
    await database.init()
    bus = MemoryEventBus()
    service = MemoryService(database, settings, embeddings=embeddings, bus=bus)
    return service, database, MemoryStore(database), bus


async def test_fts_sync_on_create_update_delete(tmp_path: Path) -> None:
    service, database, store, _ = await make(tmp_path, memory_settings(tmp_path))
    item = await service.create(
        MemoryItemCreate(kind="semantic", content="Пользователь использует Arch Linux")
    )
    assert str(item.id) in await store.fts_search('"Arch"', 10)
    await service.update(item.id, MemoryItemUpdate(content="Пользователь использует Debian"))
    assert str(item.id) not in await store.fts_search('"Arch"', 10)
    assert str(item.id) in await store.fts_search('"Debian"', 10)
    await service.delete(item.id)
    assert str(item.id) not in await store.fts_search('"Debian"', 10)
    await database.close()


async def test_hybrid_rrf_and_degradation(tmp_path: Path) -> None:
    embeddings = FakeEmbeddings()
    settings = memory_settings(
        tmp_path, memory_embedding_enabled=True, memory_embedding_model="fake-embed"
    )
    service, database, store, _ = await make(tmp_path, settings, embeddings)
    item = await service.create(
        MemoryItemCreate(
            kind="semantic",
            content="Пользователь выбрал Arch Linux для работы",
            title="ОС",
        )
    )
    indexed = await service.index_item(item.id)
    assert indexed["indexed"] is True and indexed["verified"] is True
    ranked = await service.search("какой дистрибутив у пользователя", None)
    assert any(found.id == item.id for found in ranked)

    embeddings.fail = True
    second = await service.index_item(item.id)
    assert second["skipped"] is True  # неизменённый текст повторно не эмбеддим
    ranked = await service.search("Arch Linux", None)
    assert any(found.id == item.id for found in ranked)  # FTS продолжает работать
    diagnostics = await service.search_diagnostics()
    assert diagnostics["fts_available"] is True
    assert diagnostics["embedding_model"] == "fake-embed"
    await database.close()


async def test_job_claim_retry_and_lease_recovery(tmp_path: Path) -> None:
    service, database, store, _ = await make(tmp_path, memory_settings(tmp_path))
    job = await store.enqueue("extract_turn", {"turn_id": str(uuid.uuid4())}, key="test")
    duplicate = await store.enqueue("extract_turn", {}, key="test")
    assert duplicate.id == job.id  # дедупликация
    claimed = await store.claim_jobs(10, lease_seconds=0)
    assert [item.id for item in claimed] == [job.id]
    await store.fail_job(job.id, "временная ошибка", retry=True)
    assert (await store.get_job(job.id)).status == "queued"
    claimed = await store.claim_jobs(10, lease_seconds=60)
    assert [item.id for item in claimed] == [job.id]
    await store.complete_job(job.id, {"ok": True})
    assert (await store.get_job(job.id)).result_json == {"ok": True}
    stats = await store.job_stats()
    assert stats.get("completed") == 1
    await database.close()


async def test_consolidation_is_idempotent_and_promotes_facts(tmp_path: Path) -> None:
    settings = memory_settings(tmp_path)
    service, database, store, bus = await make(tmp_path, settings)
    repository = MemoryRepository(database)
    item = await service.create(
        MemoryItemCreate(
            kind="semantic",
            content="Пользователь использует Python",
            importance=0.95,
            confidence=0.8,
            status="candidate",
        )
    )
    # Два источника подтверждают факт — он может быть повышен до active.
    async with database.session() as session:
        for source_id in ("m1", "m2"):
            session.add(
                MemorySource(
                    memory_item_id=item.id,
                    source_type="message",
                    source_id=source_id,
                    evidence_type="explicit",
                )
            )
    session = await SessionRepository(database).create()
    await service.create(
        MemoryItemCreate(
            kind="semantic",
            content="Пользователь использует Python",
            session_id=session.id,
        )
    )
    consolidator = Consolidator(repository, store, bus)
    first = await consolidator.consolidate()
    assert first["promoted"] == 1
    assert first["duplicates"] == 1
    assert first["core_suggestions"] >= 1
    second = await consolidator.consolidate()
    # Повторный запуск не создаёт новых дубликатов/предложений/связей.
    assert all(
        second[key] == 0
        for key in ("duplicates", "promoted", "archived_working", "core_suggestions")
    )
    updated = await repository.get(item.id)
    assert updated is not None and updated.status == "active"
    assert len(await repository.relations(item.id)) >= 1
    suggestions = await service.suggestions()
    assert any(suggestion["target"] == "core" for suggestion in suggestions)
    await database.close()


async def test_consolidation_merges_sources_and_promotes_repeated_candidate(
    tmp_path: Path,
) -> None:
    settings = memory_settings(tmp_path)
    service, database, store, bus = await make(tmp_path, settings)
    repository = MemoryRepository(database)
    session_one = await SessionRepository(database).create()
    session_two = await SessionRepository(database).create()
    first = await service.create(
        MemoryItemCreate(
            kind="semantic",
            content="Пользователь работает с локальной SQLite",
            importance=0.9,
            confidence=0.85,
            status="candidate",
            session_id=session_one.id,
            sources=[
                {
                    "source_type": "message",
                    "source_id": "msg-1",
                    "evidence_type": "inferred",
                }
            ],
        )
    )
    second = await service.create(
        MemoryItemCreate(
            kind="semantic",
            content="Пользователь работает с локальной SQLite",
            importance=0.8,
            confidence=0.7,
            status="candidate",
            session_id=session_two.id,
            sources=[
                {
                    "source_type": "message",
                    "source_id": "msg-2",
                    "evidence_type": "inferred",
                }
            ],
        )
    )
    consolidator = Consolidator(repository, store, bus)
    stats = await consolidator.consolidate()
    assert stats["duplicates"] == 1
    assert stats["promoted"] == 1
    keeper = await repository.get(first.id)
    assert keeper is not None and keeper.status == "active"
    assert len(await repository.sources(keeper.id)) >= 2
    duplicate = await repository.get(second.id)
    assert duplicate is not None and duplicate.status == "superseded"
    await database.close()


async def test_prospective_due_and_ws_event(tmp_path: Path) -> None:
    service, database, store, bus = await make(tmp_path, memory_settings(tmp_path))
    due = (utcnow() + timedelta(seconds=-10)).isoformat()
    await service.create(
        MemoryItemCreate(
            kind="prospective",
            content="Проверить результат тестов",
            metadata={"details": {"task_state": "pending", "due_at": due}},
        )
    )
    async with bus.subscribe() as queue:
        stats = await service.check_prospective()
        assert stats["due"] == 1
        event = await queue.get()
        assert event["type"] == "memory.prospective.due"
    item = (await service.list(kinds=["prospective"]))[0]
    assert item.metadata.details["task_state"] == "due"
    await service.set_prospective_state(item.id, "completed")
    after = (await service.list(kinds=["prospective"]))[0]
    assert after.metadata.details["task_state"] == "completed"
    await database.close()


async def test_export_import_without_duplicates(tmp_path: Path) -> None:
    settings = memory_settings(tmp_path)
    service, database, _, _ = await make(tmp_path, settings)
    first = await service.create(
        MemoryItemCreate(kind="semantic", content="Факт для переноса", title="Факт")
    )
    second = await service.create(MemoryItemCreate(kind="episodic", content="Эпизод для переноса"))
    await service.add_relation(
        first.id,
        MemoryRelationCreate(target_id=second.id, relation_type="related_to"),
    )
    exported = await service.export_memory()
    assert exported["version"] == 1
    result = await service.import_memory(exported)
    assert result["duplicates"] == 2

    other_path = tmp_path / "other.db"
    other_settings = Settings(database_url=f"sqlite+aiosqlite:///{other_path}", voice_enabled=False)
    other, other_db, _, _ = await make(other_path, other_settings)
    result = await other.import_memory(exported)
    assert result["imported"] == 2
    assert result["relations"] == 1
    assert len(await other.list()) == 2
    await database.close()
    await other_db.close()


async def test_audit_does_not_store_deleted_content(tmp_path: Path) -> None:
    service, database, store, _ = await make(tmp_path, memory_settings(tmp_path))
    secret = "Секретная информация пользователя"
    item = await service.create(MemoryItemCreate(kind="semantic", content=secret))
    await service.delete(item.id)
    logs = await store.audit_log()
    assert all(secret not in json.dumps(row.detail_json, ensure_ascii=False) for row in logs)
    await database.close()


async def test_turn_idempotency(tmp_path: Path) -> None:
    service, database, store, _ = await make(tmp_path, memory_settings(tmp_path))
    turn_id = uuid.uuid4()
    session = await SessionRepository(database).create()
    kwargs = {
        "turn_id": turn_id,
        "session_id": session.id,
        "user_message_id": uuid.uuid4(),
        "assistant_message_id": uuid.uuid4(),
        "user_content": "Пользователь рассказал о долгосрочном проекте Airi сегодня",
        "assistant_content": "Поняла, сохраню эту информацию в памяти.",
        "response_mode": "voice",
    }
    await service.record_turn(**kwargs)
    await service.record_turn(**kwargs)
    turns = await store.pending_turns(10)
    assert len(turns) == 1
    assert await service.process_turn(turn_id) == {
        "episode": True,
        "facts": 0,
        "extraction": "disabled",
    }
    assert await service.process_turn(turn_id) == {"skipped": True}
    assert len(await service.list(kinds=["episodic"])) == 1
    await database.close()
