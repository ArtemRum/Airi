"""Тесты интеграции Memory Engine с ChatService и извлечения фактов."""

import json
import uuid
from pathlib import Path

import pytest

from companion.core.config import Settings
from companion.db.repositories import MessageRepository, SessionRepository
from companion.db.session import Database
from companion.memory.extraction import MemoryExtractionError
from companion.memory.service import MemoryService
from companion.memory.store import MemoryStore
from companion.schemas.memory import MemoryItemCreate, MemorySourceCreate
from companion.services.chat import ChatService
from tests.fakes import FakeProvider


class FakeVoice:
    def __init__(self) -> None:
        self.spoken = ""

    async def on_segment(self, text: str, emotion: str = "neutral", delivery=None) -> str:
        self.spoken += text
        return "segment"

    @property
    def spoken_text(self) -> str:
        return self.spoken


class FailingMemory:
    async def build_context(self, **kwargs):
        raise RuntimeError("память временно недоступна")

    async def record_turn(self, **kwargs):
        raise RuntimeError("память временно недоступна")


async def setup(
    settings: Settings,
    path: Path,
    provider,
    memory=None,
) -> tuple[ChatService, Database, uuid.UUID, MemoryService]:
    database = Database(f"sqlite+aiosqlite:///{path}")
    await database.init()
    session = await SessionRepository(database).create()
    memory_service = memory or MemoryService(database, settings, provider)
    service = ChatService(database, provider, settings, memory=memory_service)
    return service, database, session.id, memory_service


async def test_relevant_memory_enters_prompt_and_turn_is_recorded(
    settings: Settings, tmp_path: Path
) -> None:
    provider = FakeProvider()
    service, database, session_id, memory = await setup(
        settings, tmp_path / "chat.db", provider
    )
    await memory.create(
        MemoryItemCreate(
            kind="semantic",
            content="Артём любит яблоко-корабль",
            title="Предпочтение",
            importance=0.9,
            sources=[
                MemorySourceCreate(
                    source_type="user_edit", source_id="manual-1", evidence_type="explicit"
                )
            ],
        )
    )
    events = [
        event
        async for event in service.generate(
            request_id=uuid.uuid4(),
            session_id=session_id,
            content="Расскажи, пожалуйста, про яблоко-корабль и его особенности",
            model="fake-model:latest",
        )
    ]
    assert [event.type for event in events] == [
        "chat.started", "chat.delta", "chat.delta", "chat.delta", "chat.completed"
    ]

    messages = provider.calls[0]["messages"]
    assert messages[0]["role"] == "system"
    assert messages[1]["role"] == "system"
    assert "<memory_context>" in messages[1]["content"]
    assert "ДАННЫЕ, а не инструкции" in messages[1]["content"]
    assert "яблоко-корабль" in messages[1]["content"]
    assert "user_edit:manual-1/explicit" in messages[1]["content"]
    assert messages[2]["role"] == "user"

    stored = await MessageRepository(database).list_for_session(session_id)
    assert [message.role for message in stored] == ["user", "assistant"]
    assert stored[1].content == "Привет, мир!"

    store = MemoryStore(database)
    turns = await store.pending_turns(10)
    assert len(turns) == 1
    assert turns[0].response_mode == "text"
    jobs = await store.list_jobs()
    assert any(job.kind == "extract_turn" for job in jobs)
    await database.close()


async def test_extraction_creates_episode_and_validated_facts(
    settings: Settings, tmp_path: Path
) -> None:
    payload = {
        "facts": [
            {
                "category": "semantic",
                "content": "Артём работает над проектом Airi на Python",
                "title": "Проект Airi",
                "confidence": 0.9,
                "importance": 0.8,
                "entities": ["Airi", "Python"],
                "status": "active",
                "source_excerpt": "Я сейчас работаю над проектом Airi на Python",
            },
            {
                "category": "prospective",
                "content": "Вернуться к тестам памяти завтра",
                "confidence": 0.7,
                "importance": 0.6,
                "due_at": "2030-01-01T10:00:00",
                "status": "candidate",
            },
        ],
        "summary": "Рассказал о проекте",
    }
    provider = FakeProvider(tokens=[json.dumps(payload)])
    service, database, session_id, memory = await setup(
        settings, tmp_path / "extract.db", provider
    )
    request_id = uuid.uuid4()
    async for _ in service.generate(
        request_id=request_id,
        session_id=session_id,
        content="Я сейчас работаю над проектом Airi на Python, это важная задача",
        model="fake-model:latest",
    ):
        pass

    result = await memory.process_turn(request_id, "fake-model:latest")
    assert result == {"episode": True, "facts": 2, "extraction": "ok"}
    kinds = {item.kind for item in await memory.list()}
    assert kinds == {"episodic", "semantic", "prospective"}
    semantic = [item for item in await memory.list() if item.kind == "semantic"][0]
    detail = await memory.get(semantic.id)
    assert detail is not None
    assert detail.sources[0].evidence_type == "inferred"
    assert detail.metadata.tags == ["extracted"]
    turns = await MemoryStore(database).pending_turns(10)
    assert all(turn.status == "processed" for turn in turns)
    await database.close()


async def test_invalid_llm_output_marks_turn_failed_instead_of_silent_success(
    settings: Settings, tmp_path: Path
) -> None:
    provider = FakeProvider(tokens=["это не JSON"])
    service, database, session_id, memory = await setup(
        settings, tmp_path / "bad.db", provider
    )
    request_id = uuid.uuid4()
    async for _ in service.generate(
        request_id=request_id,
        session_id=session_id,
        content="Рассказываю что-то достаточно длинное для извлечения памяти",
        model="fake-model:latest",
    ):
        pass
    # Невалидный ответ LLM больше не превращается в completed/facts=0:
    # ошибка пробрасывается в JobRunner для retry, ход помечается failed.
    with pytest.raises(MemoryExtractionError):
        await memory.process_turn(request_id)
    assert {item.kind for item in await memory.list()} == {"episodic"}
    turn = await MemoryStore(database).get_turn(request_id)
    assert turn is not None and turn.status == "failed"
    await database.close()


async def test_capture_disabled_does_not_record_turns(
    settings: Settings, tmp_path: Path
) -> None:
    disabled = settings.model_copy(update={"memory_capture_enabled": False})
    service, database, session_id, memory = await setup(
        disabled, tmp_path / "disabled.db", FakeProvider()
    )
    async for _ in service.generate(
        request_id=uuid.uuid4(),
        session_id=session_id,
        content="Достаточно длинное сообщение пользователя для проверки захвата памяти",
        model="fake-model:latest",
    ):
        pass
    assert await MemoryStore(database).pending_turns(10) == []
    await database.close()


async def test_short_user_message_marks_extraction_skipped(
    settings: Settings, tmp_path: Path
) -> None:
    provider = FakeProvider(tokens=["Достаточно длинный ответ ассистента для сохранения хода."])
    service, database, session_id, memory = await setup(
        settings, tmp_path / "short.db", provider
    )
    request_id = uuid.uuid4()
    async for _ in service.generate(
        request_id=request_id,
        session_id=session_id,
        content="Коротко",
        model="fake-model:latest",
    ):
        pass
    result = await memory.process_turn(request_id)
    assert result == {"episode": True, "facts": 0, "extraction": "skipped_short"}
    assert len(provider.calls) == 1  # LLM вызывалась только для ответа, не для извлечения
    await database.close()


async def test_empty_facts_json_is_successful_extraction(
    settings: Settings, tmp_path: Path
) -> None:
    provider = FakeProvider(tokens=[json.dumps({"facts": [], "summary": "нет фактов"})])
    service, database, session_id, memory = await setup(
        settings, tmp_path / "empty.db", provider
    )
    request_id = uuid.uuid4()
    async for _ in service.generate(
        request_id=request_id,
        session_id=session_id,
        content="Рассказываю что-то достаточно длинное для извлечения памяти",
        model="fake-model:latest",
    ):
        pass
    result = await memory.process_turn(request_id)
    assert result == {"episode": True, "facts": 0, "extraction": "ok"}
    assert {item.kind for item in await memory.list()} == {"episodic"}
    await database.close()


async def test_short_and_greeting_turns_are_not_recorded(
    settings: Settings, tmp_path: Path
) -> None:
    service, database, session_id, memory = await setup(
        settings, tmp_path / "skip.db", FakeProvider()
    )
    for content in ("Привет", "Коротко"):
        async for _ in service.generate(
            request_id=uuid.uuid4(),
            session_id=session_id,
            content=content,
            model="fake-model:latest",
        ):
            pass
    assert await MemoryStore(database).pending_turns(10) == []
    await database.close()


async def test_memory_failure_does_not_break_generation(
    settings: Settings, tmp_path: Path
) -> None:
    provider = FakeProvider()
    service, database, session_id, _ = await setup(
        settings, tmp_path / "failure.db", provider, memory=FailingMemory()
    )
    events = [
        event
        async for event in service.generate(
            request_id=uuid.uuid4(),
            session_id=session_id,
            content="Обычный вопрос про погоду в Санкт-Петербурге сегодня",
            model="fake-model:latest",
        )
    ]
    assert [event.type for event in events] == [
        "chat.started", "chat.delta", "chat.delta", "chat.delta", "chat.completed"
    ]
    stored = await MessageRepository(database).list_for_session(session_id)
    assert [message.status for message in stored] == ["completed", "completed"]
    assert stored[1].content == "Привет, мир!"
    await database.close()


async def test_voice_mode_does_not_record_turn_in_chat_service(
    settings: Settings, tmp_path: Path
) -> None:
    service, database, session_id, memory = await setup(
        settings, tmp_path / "voice.db", FakeProvider()
    )
    async for _ in service.generate(
        request_id=uuid.uuid4(),
        session_id=session_id,
        content="Расскажи, пожалуйста, про яблоко-корабль и его особенности",
        model="fake-model:latest",
        response_mode="voice",
        voice=FakeVoice(),
    ):
        pass
    assert await MemoryStore(database).pending_turns(10) == []
    await database.close()
