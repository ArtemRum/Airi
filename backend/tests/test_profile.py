"""Тесты профиля Airi и его влияния на контекст LLM."""

import uuid

from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.db.session import Database
from companion.services.profile import DEFAULT_PERSONA, DEFAULT_VOICE_DESCRIPTION, ProfileService
from companion.voice.services.emotion import SYSTEM_EMOTION_INSTRUCTION
from tests.fakes import FakeProvider


async def test_profile_defaults_follow_settings(settings: Settings, tmp_path) -> None:
    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'profile-default.db'}")
    await db.init()
    service = ProfileService(db, settings)

    profile = await service.get()

    assert profile.name == "Airi"
    assert profile.persona == settings.system_prompt
    assert profile.voice_description == DEFAULT_VOICE_DESCRIPTION
    assert profile.onboarding_completed is False
    prompt = await service.system_prompt()
    assert settings.system_prompt in prompt
    assert SYSTEM_EMOTION_INSTRUCTION in prompt
    await db.close()


async def test_profile_is_persisted_and_applied(settings: Settings, tmp_path) -> None:
    db = Database(f"sqlite+aiosqlite:///{tmp_path / 'profile-save.db'}")
    await db.init()
    service = ProfileService(db, settings)
    from companion.schemas.profile import ProfileUpdate

    await service.update(
        ProfileUpdate(
            name="Аэри",
            persona=DEFAULT_PERSONA,
            preferences="Отвечай коротко.",
            voice_description="Тёплый женский голос.",
        )
    )

    reloaded = ProfileService(db, settings)
    profile = await reloaded.get()
    prompt = await reloaded.system_prompt()

    assert profile.name == "Аэри"
    assert profile.onboarding_completed is True
    assert DEFAULT_PERSONA in prompt
    assert "Отвечай коротко." in prompt
    assert SYSTEM_EMOTION_INSTRUCTION in prompt
    await db.close()


def test_profile_reaches_llm_context(client: TestClient, provider: FakeProvider) -> None:
    response = client.put(
        "/api/v1/profile",
        json={
            "name": "Аэри",
            "persona": DEFAULT_PERSONA,
            "preferences": "Всегда отвечай одним предложением.",
            "voice_description": "Тёплый голос.",
        },
    )
    assert response.status_code == 200
    assert client.get("/api/v1/profile").json()["name"] == "Аэри"

    session_id = client.post("/api/v1/sessions").json()["id"]
    with client.websocket_connect("/api/v1/ws") as websocket:
        request_id = str(uuid.uuid4())
        websocket.send_json(
            {
                "type": "chat.send",
                "request_id": request_id,
                "session_id": session_id,
                "content": "Привет",
                "model": "fake-model:latest",
            }
        )
        while websocket.receive_json()["type"] != "chat.completed":
            pass

    system_message = provider.calls[0]["messages"][0]
    assert system_message["role"] == "system"
    assert DEFAULT_PERSONA in system_message["content"]
    assert "Всегда отвечай одним предложением." in system_message["content"]


def test_profile_validation(client: TestClient) -> None:
    assert client.put("/api/v1/profile", json={"name": ""}).status_code == 422
