"""Тесты LLM-подтверждения нечётких дубликатов в консолидации памяти."""

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from companion.core.config import Settings
from companion.db.session import Database
from companion.memory.dedup import DedupDecision, LlmDeduplicator, similarity
from companion.memory.events import MemoryEventBus
from companion.memory.repository import MemoryRepository
from companion.memory.service import MemoryService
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
            self.responses.pop(0)
            if self.responses
            else '{"same_fact": false, "confidence": 0.0}'
        )
        yield response

    async def aclose(self) -> None:
        pass


def dedup_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'dedup.db'}",
        "system_prompt": "Тест",
        "voice_enabled": False,
        "memory_extraction_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


async def make_service(
    tmp_path: Path, provider: ScriptedProvider, **overrides: Any
) -> tuple[MemoryService, Database]:
    settings = dedup_settings(tmp_path, **overrides)
    database = Database(settings.database_url)
    await database.init()
    bus = MemoryEventBus()
    service = MemoryService(database, settings, provider, bus=bus)
    return service, database


async def create_pair(service: MemoryService) -> tuple[Any, Any]:
    first = await service.create(
        MemoryItemCreate(
            kind="semantic",
            content="Пользователь любит пить зелёный чай",
            confidence=0.9,
            importance=0.8,
            status="active",
        )
    )
    second = await service.create(
        MemoryItemCreate(
            kind="semantic",
            content="Пользователь любит зелёный чай",
            confidence=0.7,
            importance=0.6,
            status="active",
        )
    )
    return first, second


def test_similarity_uses_word_jaccard() -> None:
    assert similarity("Пользователь любит зелёный чай", "Пользователь любит зелёный чай") == 1.0
    assert similarity("Пользователь любит зелёный чай", "Пользователь любит кофе") < 0.5
    assert similarity("", "текст") == 0.0


async def test_llm_confirms_near_duplicate_and_supersedes(tmp_path: Path) -> None:
    provider = ScriptedProvider(['```json\n{"same_fact": true, "confidence": 0.92}\n```'])
    service, database = await make_service(tmp_path, provider)
    first, second = await create_pair(service)

    stats = await service.consolidate()

    assert stats["llm_compared"] == 1
    assert stats["llm_duplicates"] == 1
    assert stats["duplicates"] == 1
    assert len(provider.calls) == 1
    assert provider.calls[0]["model"] == "chat-model:latest"
    assert "недоверенные данные" in provider.calls[0]["messages"][0]["content"]

    keeper = await service.get(first.id)
    duplicate = await service.get(second.id)
    assert keeper is not None and keeper.status == "active"
    assert duplicate is not None and duplicate.status == "superseded"
    relations = await MemoryRepository(database).relations(first.id)
    assert any(relation.relation_type == "supersedes" for relation in relations)
    await database.close()


async def test_llm_rejects_different_facts(tmp_path: Path) -> None:
    provider = ScriptedProvider(['{"same_fact": false, "confidence": 0.95}'])
    service, database = await make_service(tmp_path, provider)
    first, second = await create_pair(service)

    stats = await service.consolidate()

    assert stats["llm_compared"] == 1
    assert stats["llm_duplicates"] == 0
    assert stats["duplicates"] == 0
    assert (await service.get(first.id)).status == "active"  # type: ignore[union-attr]
    assert (await service.get(second.id)).status == "active"  # type: ignore[union-attr]
    await database.close()


async def test_llm_low_confidence_keeps_both(tmp_path: Path) -> None:
    provider = ScriptedProvider(['{"same_fact": true, "confidence": 0.4}'])
    service, database = await make_service(tmp_path, provider)
    first, second = await create_pair(service)

    stats = await service.consolidate()

    assert stats["llm_compared"] == 1
    assert stats["llm_duplicates"] == 0
    assert stats["duplicates"] == 0
    assert (await service.get(first.id)).status == "active"  # type: ignore[union-attr]
    assert (await service.get(second.id)).status == "active"  # type: ignore[union-attr]
    await database.close()


async def test_invalid_llm_answer_does_not_break_consolidation(tmp_path: Path) -> None:
    provider = ScriptedProvider(["это не JSON"])
    service, database = await make_service(tmp_path, provider)
    first, second = await create_pair(service)

    stats = await service.consolidate()

    assert stats["llm_compared"] == 0
    assert stats["llm_duplicates"] == 0
    assert (await service.get(first.id)).status == "active"  # type: ignore[union-attr]
    assert (await service.get(second.id)).status == "active"  # type: ignore[union-attr]
    await database.close()


async def test_llm_dedup_disabled_skips_provider(tmp_path: Path) -> None:
    provider = ScriptedProvider(['{"same_fact": true, "confidence": 0.99}'])
    service, database = await make_service(
        tmp_path, provider, memory_consolidation_llm_dedup_enabled=False
    )
    await create_pair(service)

    stats = await service.consolidate()

    assert provider.calls == []
    assert stats["llm_compared"] == 0
    assert stats["llm_duplicates"] == 0
    await database.close()


async def test_configured_model_and_kind_filter(tmp_path: Path) -> None:
    provider = ScriptedProvider(['{"same_fact": true, "confidence": 0.9}'])
    service, database = await make_service(
        tmp_path, provider, memory_consolidation_llm_dedup_model="custom:7b"
    )
    await create_pair(service)
    await service.create(
        MemoryItemCreate(
            kind="procedural",
            content="Пользователь любит зелёный чай",
            status="active",
        )
    )

    stats = await service.consolidate()

    assert stats["llm_compared"] == 1
    assert provider.calls[0]["model"] == "custom:7b"
    await database.close()


async def test_dissimilar_or_other_kind_pairs_are_not_sent_to_llm(tmp_path: Path) -> None:
    provider = ScriptedProvider(['{"same_fact": true, "confidence": 0.99}'])
    service, database = await make_service(tmp_path, provider)
    await service.create(
        MemoryItemCreate(kind="semantic", content="Пользователь любит зелёный чай")
    )
    await service.create(
        MemoryItemCreate(kind="semantic", content="Пользователь работает программистом")
    )
    await service.create(
        MemoryItemCreate(kind="procedural", content="Пользователь любит зелёный чай")
    )

    stats = await service.consolidate()

    assert provider.calls == []
    assert stats["llm_compared"] == 0
    await database.close()


async def test_deduplicator_validates_decision_schema() -> None:
    provider = ScriptedProvider(['{"same_fact": true, "confidence": 2.0}'])
    deduplicator = LlmDeduplicator(provider)  # type: ignore[arg-type]

    try:
        await deduplicator.compare("Факт A", "Факт B", "model")
    except Exception as exc:
        assert "confidence" in str(exc).lower() or "validation" in type(exc).__name__.lower()
    else:
        raise AssertionError("Ожидалась ошибка валидации")

    decision = DedupDecision(same_fact=True, confidence=0.9)
    assert decision.same_fact is True
