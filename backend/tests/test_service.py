"""Тесты ChatService: блокировки, отмена и частичный ответ."""

import uuid
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from companion.core.config import Settings
from companion.db.repositories import MessageRepository, SessionRepository
from companion.db.session import Database
from companion.services.chat import ChatService, SessionBusyError
from tests.fakes import FakeProvider


async def setup_service(
    settings: Settings,
    path: Path,
    provider,
) -> tuple[ChatService, Database, uuid.UUID]:
    database = Database(f"sqlite+aiosqlite:///{path}")
    await database.init()
    session = await SessionRepository(database).create()
    service = ChatService(database, provider, settings)
    return service, database, session.id


async def test_second_request_in_same_session_is_rejected(
    settings: Settings,
    tmp_path: Path,
) -> None:
    service, database, session_id = await setup_service(
        settings, tmp_path / "busy.db", FakeProvider()
    )
    first = service.generate(
        request_id=uuid.uuid4(),
        session_id=session_id,
        content="первый",
        model="fake-model:latest",
    )
    await anext(first)

    second = service.generate(
        request_id=uuid.uuid4(),
        session_id=session_id,
        content="второй",
        model="fake-model:latest",
    )
    with pytest.raises(SessionBusyError):
        await anext(second)

    await first.aclose()
    messages = await MessageRepository(database).list_for_session(session_id)
    assert len(messages) == 2
    assert [message.status for message in messages] == ["completed", "failed"]
    await database.close()


async def test_cancellation_marks_assistant_failed(settings: Settings, tmp_path: Path) -> None:
    service, database, session_id = await setup_service(
        settings, tmp_path / "cancel.db", FakeProvider(tokens=["часть", " ответа"])
    )
    generation = service.generate(
        request_id=uuid.uuid4(),
        session_id=session_id,
        content="отмена",
        model="fake-model:latest",
    )
    await anext(generation)  # chat.started
    await anext(generation)  # chat.delta
    await generation.aclose()  # клиент отключился

    messages = await MessageRepository(database).list_for_session(session_id)
    assert [message.role for message in messages] == ["user", "assistant"]
    assert [message.status for message in messages] == ["completed", "failed"]
    assert messages[1].content == "часть"
    await database.close()


async def test_partial_content_is_kept_on_error(settings: Settings, tmp_path: Path) -> None:
    class BrokenProvider:
        async def list_models(self):
            return []

        async def health_check(self):
            return True

        async def aclose(self):
            pass

        async def stream_chat(self, messages, model) -> AsyncIterator[str]:
            yield "уже получено"
            raise RuntimeError("поток оборвался")

    service, database, session_id = await setup_service(
        settings, tmp_path / "partial.db", BrokenProvider()
    )
    generation = service.generate(
        request_id=uuid.uuid4(),
        session_id=session_id,
        content="тест",
        model="fake-model:latest",
    )
    events = []
    with pytest.raises(RuntimeError):
        async for event in generation:
            events.append(event)

    assert [event.type for event in events] == ["chat.started", "chat.delta"]
    messages = await MessageRepository(database).list_for_session(session_id)
    assert messages[1].status == "failed"
    assert messages[1].content == "уже получено"
    await database.close()
