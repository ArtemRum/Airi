"""Тесты разговоров и сохранения истории."""

import asyncio
import uuid
from pathlib import Path

from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.db.repositories import MessageRepository, SessionRepository
from companion.db.session import Database
from companion.main import create_app


def test_create_list_and_delete_session(client: TestClient) -> None:
    created = client.post("/api/v1/sessions", json={"title": "Тест"})
    assert created.status_code == 201
    session = created.json()
    assert session["title"] == "Тест"
    assert uuid.UUID(session["id"])

    listed = client.get("/api/v1/sessions")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()] == [session["id"]]

    messages = client.get(f"/api/v1/sessions/{session['id']}/messages")
    assert messages.status_code == 200
    assert messages.json() == []

    deleted = client.delete(f"/api/v1/sessions/{session['id']}")
    assert deleted.status_code == 204
    assert client.get("/api/v1/sessions").json() == []
    assert client.delete(f"/api/v1/sessions/{session['id']}").status_code == 404


def test_session_is_created_with_default_title(client: TestClient) -> None:
    response = client.post("/api/v1/sessions")
    assert response.status_code == 201
    assert response.json()["title"] == "Новый разговор"


def test_history_survives_restart(settings: Settings, tmp_path: Path) -> None:
    """База на диске переживает пересоздание приложения."""
    db_path = tmp_path / "persistent.db"
    settings.database_url = f"sqlite+aiosqlite:///{db_path}"

    with TestClient(create_app(settings)) as first:
        session = first.post("/api/v1/sessions").json()
        database = Database(settings.database_url)
        asyncio.run(MessageRepository(database).add(uuid.UUID(session["id"]), "user", "Привет!"))
        asyncio.run(database.close())

    with TestClient(create_app(settings)) as second:
        sessions = second.get("/api/v1/sessions").json()
        assert [item["id"] for item in sessions] == [session["id"]]
        messages = second.get(f"/api/v1/sessions/{session['id']}/messages").json()
        assert [item["content"] for item in messages] == ["Привет!"]


def test_deleting_session_removes_its_messages(tmp_path: Path) -> None:
    database = Database(f"sqlite+aiosqlite:///{tmp_path / 'cascade.db'}")
    asyncio.run(database.init())

    async def scenario() -> None:
        sessions = SessionRepository(database)
        messages = MessageRepository(database)
        session = await sessions.create()
        await messages.add(session.id, "user", "привет")
        await messages.add(session.id, "assistant", "здравствуй")
        assert await messages.count_for_session(session.id) == 2
        assert await sessions.delete(session.id) is True
        assert await messages.count_for_session(session.id) == 0

    asyncio.run(scenario())
    asyncio.run(database.close())
