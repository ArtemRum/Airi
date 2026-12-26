"""Тесты индексации: backfill, идемпотентность, ошибки и диагностика."""

import json
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.db.repositories import SessionRepository
from companion.db.session import Database
from companion.memory.embeddings import (
    EmbeddingPermanentError,
    EmbeddingTemporaryError,
)
from companion.memory.jobs import JobRunner
from companion.memory.service import MemoryService, _norm_uuid
from companion.memory.store import MemoryStore
from companion.schemas.memory import MemoryItemCreate, MemoryItemUpdate
from companion.services.chat import ChatService
from tests.fakes import FakeProvider


class SynonymEmbeddings:
    """Один вектор для «борщ/блюдо», другой для всех остальных текстов."""

    model = "fake-embed"
    dimension = 4

    async def embed(self, texts: list[str]) -> list[list[float]]:
        return [
            [1.0, 0.0, 0.0, 0.0]
            if any(word in text.lower() for word in ("борщ", "блюдо"))
            else [0.0, 1.0, 0.0, 0.0]
            for text in texts
        ]


class ControlledEmbeddings:
    model = "fake-embed"
    dimension = 4

    def __init__(self) -> None:
        self.calls: list[list[str]] = []
        self.error: Exception | None = None
        self.vectors: list[list[float]] | None = None

    async def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(texts)
        if self.error is not None:
            raise self.error
        if self.vectors is not None:
            return self.vectors
        return [[1.0, 0.0, 0.0, 0.0] for _ in texts]


class NoneEmbeddings:
    model = "fake-embed"
    dimension = 4

    async def embed(self, texts: list[str]) -> list[list[float]] | None:
        return None


def settings_for(tmp_path: Path, **overrides: object) -> Settings:
    values: dict[str, object] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'indexing.db'}",
        "system_prompt": "Тест",
        "voice_enabled": False,
        "memory_extraction_enabled": False,
        "memory_embedding_model": "fake-embed",
        "memory_embedding_dimension": 4,
    }
    values.update(overrides)
    return Settings(**values)


async def make(tmp_path: Path, settings: Settings, embeddings: Any = None):
    database = Database(settings.database_url)
    await database.init()
    service = MemoryService(database, settings, embeddings=embeddings)
    return service, database, MemoryStore(database)


async def test_backfill_enqueues_only_missing_and_stale(tmp_path: Path) -> None:
    service, database, store = await make(tmp_path, settings_for(tmp_path), ControlledEmbeddings())
    first = await service.create(
        MemoryItemCreate(kind="semantic", content="Первый факт для индексации")
    )
    second = await service.create(
        MemoryItemCreate(kind="semantic", content="Второй факт для индексации")
    )
    await service.index_item(first.id)
    # Имитируем «старые» записи: задач индексации нет, как до подключения модели.
    async with database.session() as session:
        await session.execute(text("DELETE FROM background_jobs WHERE kind = 'embed_item'"))

    initial = await service.backfill_missing_indexes()
    assert initial["queued"] == 1  # только второй без вектора, первый уже актуален
    assert initial["fts_rebuilt"] == 0
    assert len([job for job in await store.list_jobs(limit=100) if job.kind == "embed_item"]) == 1

    repeated = await service.backfill_missing_indexes()
    assert repeated["queued"] == 0  # задача уже есть, вектор первого актуален
    assert len([job for job in await store.list_jobs(limit=100) if job.kind == "embed_item"]) == 1

    await service.update(first.id, MemoryItemUpdate(content="Первый факт изменён полностью"))
    async with database.session() as session:
        await session.execute(text("DELETE FROM background_jobs WHERE kind = 'embed_item'"))
    after_edit = await service.backfill_missing_indexes()
    assert after_edit["queued"] == 2  # у обновлённого вектор устарел, у второго его нет
    assert len(await service.list()) == 2
    assert second.id != first.id
    await database.close()


async def test_backfill_restores_fts_without_deleting_items(tmp_path: Path) -> None:
    service, database, store = await make(tmp_path, settings_for(tmp_path))
    first = await service.create(MemoryItemCreate(kind="semantic", content="Текст для FTS индекса"))
    await service.create(MemoryItemCreate(kind="episodic", content="Второй эпизод для FTS"))
    await store.fts_delete(first.id)
    assert len(await store.fts_item_ids()) == 1

    result = await service.backfill_missing_indexes()
    assert result["fts_rebuilt"] == 1
    assert len(await store.fts_item_ids()) == 2
    assert len(await service.list()) == 2
    await database.close()


async def test_embed_job_key_changes_with_text_only(tmp_path: Path) -> None:
    service, database, store = await make(tmp_path, settings_for(tmp_path), ControlledEmbeddings())
    item = await service.create(
        MemoryItemCreate(kind="semantic", content="Исходное содержимое факта")
    )
    jobs = [job for job in await store.list_jobs(limit=100) if job.kind == "embed_item"]
    assert len(jobs) == 1
    await store.complete_job(jobs[0].id, {"indexed": True, "skipped": False, "reason": None})

    await service.update(item.id, MemoryItemUpdate(importance=0.9))
    same_key = [job for job in await store.list_jobs(limit=100) if job.kind == "embed_item"]
    assert len(same_key) == 1  # завершённая задача с тем же хэшем не дублируется

    await service.update(item.id, MemoryItemUpdate(content="Совершенно другой текст факта"))
    new_key = [job for job in await store.list_jobs(limit=100) if job.kind == "embed_item"]
    assert len(new_key) == 2  # изменился текст — появилась новая задача
    await database.close()


async def test_index_item_result_and_error_classification(tmp_path: Path) -> None:
    embeddings = ControlledEmbeddings()
    service, database, store = await make(tmp_path, settings_for(tmp_path), embeddings)
    item = await service.create(
        MemoryItemCreate(kind="semantic", content="Проверка ошибок индексации")
    )

    embeddings.error = EmbeddingTemporaryError("Ollama timeout")
    with pytest.raises(EmbeddingTemporaryError):
        await service.index_item(item.id)
    embeddings.error = EmbeddingPermanentError("model not found")
    with pytest.raises(EmbeddingPermanentError):
        await service.index_item(item.id)
    embeddings.error = None
    embeddings.vectors = [[1.0, 0.0]]
    with pytest.raises(EmbeddingPermanentError):
        await service.index_item(item.id)

    embeddings.vectors = None
    indexed = await service.index_item(item.id)
    assert indexed["indexed"] is True
    assert indexed["verified"] is True
    assert indexed["reason"] is None
    saved = await store.get_embedding(item.id, embeddings.model)
    assert saved is not None and saved.dimension == 4

    embeddings.model = ""  # провайдер выключен
    disabled_settings = settings_for(tmp_path, memory_embedding_model="")
    disabled, disabled_db, _ = await make(tmp_path / "disabled", disabled_settings, embeddings)
    await database.close()

    other = await disabled.create(MemoryItemCreate(kind="semantic", content="Модель отключена"))
    assert await disabled.index_item(other.id) == {
        "indexed": False,
        "skipped": True,
        "reason": "embeddings_disabled",
    }

    none_service, none_db, _ = await make(
        tmp_path / "none", settings_for(tmp_path), NoneEmbeddings()
    )
    none_item = await none_service.create(
        MemoryItemCreate(kind="semantic", content="Пустой ответ провайдера")
    )
    with pytest.raises(EmbeddingTemporaryError):
        await none_service.index_item(none_item.id)
    await none_db.close()
    await disabled_db.close()


async def test_job_runner_uses_retry_for_temporary_and_fail_for_permanent(tmp_path: Path) -> None:
    settings = settings_for(tmp_path, memory_embedding_retry_delay=60.0)
    service, database, store = await make(tmp_path, settings, ControlledEmbeddings())

    async def temporary(_payload: dict[str, Any]) -> dict[str, Any]:
        raise EmbeddingTemporaryError("нет связи с Ollama")

    async def permanent(_payload: dict[str, Any]) -> dict[str, Any]:
        raise EmbeddingPermanentError("модель не найдена")

    runner = JobRunner(store, settings, {"embed_item": temporary})
    job = await store.enqueue("embed_item", {"item_id": str(uuid.uuid4())}, key="temp")
    claimed = await store.claim_jobs(1, lease_seconds=120)
    await runner.process_job(claimed[0])
    after_temporary = await store.get_job(job.id)
    assert after_temporary is not None
    assert after_temporary.status == "queued"
    assert "EmbeddingTemporaryError" in (after_temporary.last_error or "")
    assert after_temporary.run_after > utcnow() + timedelta(seconds=30)

    runner = JobRunner(store, settings, {"embed_item": permanent})
    job = await store.enqueue("embed_item", {"item_id": str(uuid.uuid4())}, key="perm")
    claimed = await store.claim_jobs(1, lease_seconds=120)
    await runner.process_job(claimed[0])
    after_permanent = await store.get_job(job.id)
    assert after_permanent is not None
    assert after_permanent.status == "failed"
    assert "EmbeddingPermanentError" in (after_permanent.last_error or "")
    await database.close()


async def test_diagnostics_reports_real_counters(tmp_path: Path) -> None:
    service, database, store = await make(tmp_path, settings_for(tmp_path), ControlledEmbeddings())
    active = await service.create(
        MemoryItemCreate(kind="semantic", content="Активная запись для диагностики")
    )
    archived = await service.create(
        MemoryItemCreate(kind="semantic", content="Архивная запись для диагностики")
    )
    stale = await service.create(
        MemoryItemCreate(kind="semantic", content="Запись с устаревшим вектором")
    )
    await service.index_item(active.id)
    await store.save_embedding(archived.id, "fake-embed", 4, [1.0, 0.0, 0.0, 0.0], "old-hash")
    await store.save_embedding(stale.id, "fake-embed", 4, [1.0, 0.0, 0.0, 0.0], "old-hash")
    await service.archive(archived.id)

    diagnostics = await service.search_diagnostics()
    assert diagnostics["items_total"] == 3
    assert diagnostics["items_active"] == 2
    assert diagnostics["items_archived"] == 1
    assert diagnostics["items_searchable"] == 2
    assert diagnostics["items_excluded_from_search"] == 1
    assert diagnostics["items_with_embedding"] == 1
    assert diagnostics["items_without_embedding"] == 0
    assert diagnostics["items_with_stale_embedding"] == 2
    assert diagnostics["vectors"] == 3
    assert diagnostics["fts_rows"] == 3
    assert diagnostics["items_without_fts"] == 0
    assert diagnostics["fts_available"] is True
    assert diagnostics["fts_probe"] is True
    for key in ("queued", "running", "completed", "failed"):
        assert key in diagnostics["jobs"]
    for key in (
        "embed_jobs_queued",
        "embed_jobs_running",
        "embed_jobs_completed",
        "embed_jobs_failed",
        "embed_jobs_indexed",
        "embed_jobs_skipped",
    ):
        assert key in diagnostics
    await database.close()


async def test_disabled_model_keeps_fts_search(tmp_path: Path) -> None:
    settings = settings_for(tmp_path, memory_embedding_model="")
    embeddings = ControlledEmbeddings()
    embeddings.model = ""
    service, database, store = await make(tmp_path, settings, embeddings)
    item = await service.create(
        MemoryItemCreate(kind="semantic", content="Уникальный маркер FTSTest без модели")
    )
    assert str(item.id) in await store.fts_search('"FTSTest"', 10)
    async with database.session() as session:
        count = await session.execute(text("SELECT count(*) FROM memory_embeddings"))
        assert count.scalar_one() == 0
    diagnostics = await service.search_diagnostics()
    assert diagnostics["embedding_enabled"] is False
    assert diagnostics["items_without_embedding"] == 1
    assert diagnostics["fts_rows"] == 1
    assert await service.index_item(item.id) == {
        "indexed": False,
        "skipped": True,
        "reason": "embeddings_disabled",
    }
    ranked = await service.search("FTSTest", None)
    assert any(found.id == item.id for found in ranked)
    await database.close()


async def test_dense_search_finds_reformulated_query(tmp_path: Path) -> None:
    settings = settings_for(tmp_path)
    service, database, store = await make(tmp_path, settings, SynonymEmbeddings())
    item = await service.create(
        MemoryItemCreate(
            kind="semantic",
            content="Аня по выходным готовит борщ и запекает яблоки",
        )
    )
    await service.index_item(item.id)

    # В тексте нет слов «домашнее», «блюдо» или «готовят» — FTS ничего не найдёт.
    assert await store.fts_search('"блюдо"', 10) == []
    ranked = await service.search("какое домашнее блюдо готовят по выходным", None)
    assert any(found.id == item.id for found in ranked)
    await database.close()


async def test_old_active_memory_is_searchable_beyond_100_recent(tmp_path: Path) -> None:
    settings = settings_for(tmp_path, memory_embedding_model="", memory_embedding_enabled=False)
    database = Database(settings.database_url)
    await database.init()
    memory = MemoryService(database, settings, embeddings=None)
    old = await memory.create(
        MemoryItemCreate(
            kind="semantic",
            content="Уникальный старый факт про маяк на острове",
            title="Старый маяк",
        )
    )
    for index in range(105):
        await memory.create(
            MemoryItemCreate(
                kind="semantic",
                content=f"Обычная запись номер {index} на другую тему",
                title=f"Запись {index}",
            )
        )
    found = await memory.search("где находится маяк на острове", None, limit=5)
    assert any(item.id == old.id for item in found)
    await database.close()


async def test_irrelevant_query_does_not_return_random_memories(tmp_path: Path) -> None:
    settings = settings_for(tmp_path, memory_embedding_enabled=True)
    embeddings = SynonymEmbeddings()
    database = Database(settings.database_url)
    await database.init()
    memory = MemoryService(database, settings, embeddings=embeddings)
    item = await memory.create(
        MemoryItemCreate(kind="semantic", content="Пользователь обожает борщ по выходным")
    )
    indexed = await memory.index_item(item.id)
    assert indexed["indexed"] is True

    noise = await memory.search("совершенно другая случайная тема", None, limit=10)
    assert noise == []
    relevant = await memory.search("какое любимое блюдо?", None, limit=10)
    assert any(found.id == item.id for found in relevant)
    await database.close()


async def test_extracted_fact_is_indexed_and_reused_in_other_session(tmp_path: Path) -> None:
    payload = {
        "facts": [
            {
                "category": "semantic",
                "content": "Артём обожает борщ по выходным",
                "title": "Предпочтение",
                "confidence": 0.9,
                "importance": 0.9,
                "entities": ["Артём"],
                "status": "active",
                "source_excerpt": "Я обожаю борщ по выходным",
            }
        ],
        "summary": "Рассказал о еде",
    }
    settings = settings_for(tmp_path, memory_extraction_enabled=True)
    embeddings = SynonymEmbeddings()
    database = Database(settings.database_url)
    await database.init()
    session_one = await SessionRepository(database).create()
    provider = FakeProvider(tokens=[json.dumps(payload)])
    memory = MemoryService(database, settings, provider, embeddings=embeddings)
    chat = ChatService(database, provider, settings, memory=memory)
    request_id = uuid.uuid4()
    async for _ in chat.generate(
        request_id=request_id,
        session_id=session_one.id,
        content="Я обожаю борщ по выходным, это моё любимое домашнее блюдо",
        model="fake-model:latest",
    ):
        pass
    assert await memory.process_turn(request_id, "fake-model:latest") == {
        "episode": True,
        "facts": 1,
        "extraction": "ok",
    }

    store = MemoryStore(database)
    runner = JobRunner(
        store, settings, {"embed_item": lambda p: memory.index_item(uuid.UUID(p["item_id"]))}
    )
    for job in await store.list_jobs(limit=100):
        if job.kind == "embed_item":
            claimed = await store.claim_jobs(10, lease_seconds=120)
            for item in claimed:
                await runner.process_job(item)

    facts = await memory.list(kinds=["semantic"])
    assert len(facts) == 1
    assert (await store.get_embedding(facts[0].id, embeddings.model)) is not None
    assert _norm_uuid(facts[0].id) in {
        _norm_uuid(item_id) for item_id in await store.fts_item_ids()
    }

    session_two = await SessionRepository(database).create()
    context = await memory.build_context(
        query="какое домашнее блюдо любит Артём", session_id=session_two.id
    )
    assert any(item.id == facts[0].id for item in context.items)
    assert "<memory_context>" in context.prompt_block
    await database.close()
