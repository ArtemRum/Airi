"""Регрессии, найденные при ревизии кода."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from companion.db.repositories import SessionRepository
from companion.db.session import Database
from companion.memory.embeddings import OllamaEmbeddingProvider
from companion.memory.service import MemoryService
from companion.schemas.memory import MemoryItemCreate
from companion.voice.services.tagged_text import TaggedSentenceBuffer
from tests.fakes import FakeProvider


def test_foreign_origin_and_host_are_rejected(client: TestClient) -> None:
    evil = {"origin": "https://evil.example"}
    assert client.post("/api/v1/sessions", headers=evil).status_code == 403
    assert client.get("/api/v1/memory/export", headers={"host": "evil.example"}).status_code == 403
    with pytest.raises(WebSocketDisconnect):
        with client.websocket_connect("/api/v1/ws", headers=evil):
            pass


def test_unclosed_bracket_is_not_lost() -> None:
    buffer = TaggedSentenceBuffer()
    first, _ = buffer.consume("arr[i")
    second, _ = buffer.consume(" + 1")
    assert first + second == "arr[i + 1"


def test_split_tag_is_still_hidden() -> None:
    buffer = TaggedSentenceBuffer()
    first, _ = buffer.consume("Да. [expr")
    second, _ = buffer.consume("ession:happy] Ура.")
    assert first + second == "Да.  Ура."


async def test_forget_does_not_hide_unrelated_memories(settings) -> None:
    database = Database(settings.database_url)
    await database.init()
    service = MemoryService(
        database, settings, FakeProvider(), embeddings=OllamaEmbeddingProvider(settings)
    )
    session_id = (await SessionRepository(database).create()).id
    for text in ("Пользователь живёт в Казани", "Пользователь любит кофе"):
        await service.create(
            MemoryItemCreate(kind="semantic", content=text, session_id=session_id)
        )
    await service._supersede_matching("Пользователь больше не любит кофе", "forget")
    statuses = {item.content: item.status for item in await service.list()}
    assert statuses["Пользователь живёт в Казани"] == "active"
    assert statuses["Пользователь любит кофе"] == "superseded"
    await database.close()
