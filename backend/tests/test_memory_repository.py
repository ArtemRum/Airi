"""Тесты репозитория и сервиса памяти: CRUD, фильтры, связи, каскады."""

import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from pydantic import ValidationError

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.db.repositories import SessionRepository
from companion.db.session import Database
from companion.memory.errors import (
    MemoryDuplicateError,
    MemoryNotFoundError,
    MemoryRelationError,
    MemoryTargetNotFoundError,
)
from companion.memory.service import MemoryService
from companion.schemas.memory import (
    MemoryItemCreate,
    MemoryItemUpdate,
    MemoryMetadata,
    MemoryRelationCreate,
    MemorySourceCreate,
)


async def make_service(settings: Settings, path: Path) -> tuple[MemoryService, Database]:
    database = Database(f"sqlite+aiosqlite:///{path}")
    await database.init()
    return MemoryService(database, settings), database


def item_payload(**overrides: object) -> MemoryItemCreate:
    values: dict[str, object] = {
        "kind": "semantic",
        "content": "Пользователь предпочитает короткие ответы",
        "title": "Предпочтение по длине ответов",
        "importance": 0.7,
        "confidence": 0.9,
        "metadata": MemoryMetadata(tags=["preference"], details={"topic": "style"}),
        "sources": [
            MemorySourceCreate(
                source_type="message",
                source_id="message-1",
                source_excerpt="Отвечай коротко",
                evidence_type="explicit",
            )
        ],
    }
    values.update(overrides)
    return MemoryItemCreate.model_validate(values)


async def test_crud_with_sources_and_metadata(settings: Settings, tmp_path: Path) -> None:
    memory, database = await make_service(settings, tmp_path / "crud.db")
    created = await memory.create(item_payload())
    assert created.kind == "semantic"
    assert created.metadata.tags == ["preference"]
    assert created.status == "active"

    detail = await memory.get(created.id)
    assert detail is not None
    assert len(detail.sources) == 1
    assert detail.sources[0].evidence_type == "explicit"
    assert detail.sources[0].source_id == "message-1"

    updated = await memory.update(
        created.id,
        MemoryItemUpdate(content="Пользователь любит краткие ответы", importance=0.9),
    )
    assert updated.content == "Пользователь любит краткие ответы"
    assert updated.importance == 0.9
    after = await memory.get(created.id)
    assert after is not None
    assert [source.source_type for source in after.sources] == ["message", "user_edit"]

    assert await memory.delete(created.id) is True
    assert await memory.get(created.id) is None
    assert await memory.delete(created.id) is False
    with pytest.raises(MemoryNotFoundError):
        await memory.update(created.id, MemoryItemUpdate(status="archived"))
    await database.close()


async def test_duplicate_is_rejected_but_other_session_is_allowed(
    settings: Settings, tmp_path: Path
) -> None:
    memory, database = await make_service(settings, tmp_path / "dedup.db")
    first = await memory.create(item_payload())
    with pytest.raises(MemoryDuplicateError):
        await memory.create(item_payload())
    session = await SessionRepository(database).create()
    second = await memory.create(item_payload(session_id=session.id))
    assert second.id != first.id
    await database.close()


async def test_filters_by_kind_status_importance_query_and_expiration(
    settings: Settings, tmp_path: Path
) -> None:
    memory, database = await make_service(settings, tmp_path / "filters.db")
    session = await SessionRepository(database).create()
    await memory.create(item_payload(kind="episodic", status="candidate", importance=0.2))
    await memory.create(
        item_payload(
            kind="core",
            content="Имя пользователя — Артём",
            importance=0.95,
            session_id=session.id,
        )
    )
    await memory.create(
        item_payload(
            content="Временная заметка про погоду",
            expires_at=utcnow() - timedelta(days=1),
        )
    )

    assert {item.kind for item in await memory.list(kinds=["core"])} == {"core"}
    assert {item.status for item in await memory.list(status="candidate")} == {"candidate"}
    assert {item.importance for item in await memory.list(min_importance=0.9)} == {0.95}
    assert {item.importance for item in await memory.list(max_importance=0.3)} == {0.2}
    assert len(await memory.list(query="Артём")) == 1
    assert len(await memory.list(session_id=session.id)) == 1
    assert len(await memory.list()) == 2
    assert len(await memory.list(include_expired=True)) == 3
    await database.close()


async def test_relations_and_cascade_on_deletion(
    settings: Settings, tmp_path: Path
) -> None:
    memory, database = await make_service(settings, tmp_path / "relations.db")
    first = await memory.create(item_payload(content="Факт один"))
    second = await memory.create(item_payload(content="Факт два", kind="episodic"))

    relation = await memory.add_relation(
        first.id,
        MemoryRelationCreate(target_id=second.id, relation_type="contradicts"),
    )
    assert relation.relation_type == "contradicts"
    assert len(await memory.list_relations(first.id)) == 1
    assert len(await memory.list_relations(second.id)) == 1

    with pytest.raises(MemoryDuplicateError):
        await memory.add_relation(
            first.id,
            MemoryRelationCreate(target_id=second.id, relation_type="contradicts"),
        )
    with pytest.raises(MemoryRelationError):
        await memory.add_relation(
            first.id, MemoryRelationCreate(target_id=first.id)
        )
    with pytest.raises(MemoryTargetNotFoundError):
        await memory.add_relation(
            first.id, MemoryRelationCreate(target_id=uuid.uuid4())
        )

    assert await memory.delete_relation(relation.id) is True
    assert await memory.list_relations(first.id) == []
    assert await memory.delete_relation(relation.id) is False

    relation = await memory.add_relation(
        first.id, MemoryRelationCreate(target_id=second.id, relation_type="about")
    )
    assert await memory.delete(second.id) is True
    assert await memory.list_relations(first.id) == []
    await database.close()


async def test_deleting_session_deletes_derived_memories(
    settings: Settings, tmp_path: Path
) -> None:
    memory, database = await make_service(settings, tmp_path / "cascade.db")
    sessions = SessionRepository(database)
    session = await sessions.create()
    derived = await memory.create(item_payload(session_id=session.id))
    global_item = await memory.create(item_payload(content="Общее наблюдение"))
    assert await sessions.delete(session.id) is True
    assert await memory.get(derived.id) is None
    assert await memory.get(global_item.id) is not None
    await database.close()


def test_schema_rejects_invalid_values() -> None:
    with pytest.raises(ValidationError):
        MemoryItemCreate.model_validate({"content": "x", "kind": "unknown"})
    with pytest.raises(ValidationError):
        MemoryItemCreate.model_validate({"content": "x", "importance": 1.5})
    with pytest.raises(ValidationError):
        MemoryMetadata.model_validate({"tags": ["a" * 100]})
    with pytest.raises(ValidationError):
        MemoryItemUpdate.model_validate({})
