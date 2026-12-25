"""Тесты Airi Setup Wizard: статус, отображение ответов, атомарность и повторный проход."""

import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.db.session import Database
from companion.main import create_app
from companion.setup.service import SetupService
from tests.fakes import FakeProvider


def full_answers(**overrides: Any) -> dict[str, Any]:
    answers: dict[str, Any] = {
        "schema_version": 1,
        "role": {
            "primary": "close_companion",
            "secondary": ["creative_partner"],
            "custom_description": "и немного наставница",
        },
        "personality": {
            "selected": ["warm", "curious", "playful"],
            "priority": ["warm"],
            "free_text": "любопытная, тёплая, с лёгким юмором",
        },
        "communication": {
            "styles": ["detailed", "casual"],
            "question_frequency": "fewer",
            "emoji": "never",
            "structure": "structured",
            "explanations": "more",
            "long_messages": "fine",
        },
        "emotion": {"style": "expressive", "voice_visual_importance": "important"},
        "initiative": {
            "level": "balanced",
            "categories": {
                "conversational": True,
                "contextual": True,
                "memory": False,
                "task": True,
            },
        },
        "memory": {
            "categories": ["important_events", "interests", "tasks"],
            "capture_mode": "auto_confirm_important",
        },
        "capabilities": {
            "desired_ids": ["voice_chat", "animated_avatar", "coding_assistance"],
            "priority_ids": ["voice_chat"],
        },
        "boundaries": {
            "choices": [
                "info_analyze",
                "local_confirm",
                "system_confirm_dangerous",
                "apps_no_external",
                "preapproved_tasks",
            ],
            "autonomy": "plan_suggestions",
            "require_confirmation": True,
        },
        "free_description": "Хочу, чтобы Airi была внимательной и не навязывалась.",
    }
    answers.update(overrides)
    return answers


async def _db_state(url: str) -> dict[str, Any]:
    db = Database(url)
    await db.init()
    async with db.session() as session:
        from sqlalchemy import select

        from companion.db.models import Profile
        from companion.persona.models import (
            PersonaAffectiveState,
            PersonaHistory,
            PersonaIdentity,
            PersonaObservation,
            PersonaSettings,
            PersonaTrait,
        )
        from companion.setup.models import SetupState

        profile = await session.get(Profile, 1)
        identity = await session.get(PersonaIdentity, 1)
        settings = await session.get(PersonaSettings, 1)
        affect = await session.get(PersonaAffectiveState, 1)
        traits = {row.trait: row for row in (await session.scalars(select(PersonaTrait))).all()}
        observations = (await session.scalars(select(PersonaObservation))).all()
        history = (await session.scalars(select(PersonaHistory))).all()
        setup = await session.get(SetupState, 1)
        return {
            "profile": profile,
            "identity": identity,
            "settings": settings,
            "affect": affect,
            "traits": traits,
            "observations": observations,
            "history": history,
            "setup": setup,
        }


def test_status_contains_catalog_and_capability_registry(client: TestClient) -> None:
    response = client.get("/api/v1/setup")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "not_started"
    assert body["schema_version"] == 1
    assert body["has_draft"] is False
    assert body["catalog"]["capabilities"]
    statuses = {item["id"]: item["status"] for item in body["catalog"]["capabilities"]}
    assert statuses["voice_chat"] == "available"
    assert statuses["task_reminders"] == "in_development"
    assert statuses["animated_avatar"] == "unsupported"
    assert statuses["preapproved_task_execution"] == "unsupported"
    assert body["catalog"]["boundary_options"]
    assert body["catalog"]["roles"]


def test_preview_does_not_modify_configuration(client: TestClient) -> None:
    before = client.get("/api/v1/persona").json()
    response = client.post("/api/v1/setup/preview", json={"answers": full_answers()})
    assert response.status_code == 200
    preview = response.json()
    assert preview["intro"]
    assert preview["sections"]["identity"]
    assert any(item["status"] == "unsupported" for item in preview["capabilities"])
    assert preview["limitations"]
    assert client.get("/api/v1/persona").json()["config_version"] == before["config_version"]


def test_apply_whole_configuration_atomically(client: TestClient) -> None:
    profile_before = client.get("/api/v1/profile").json()
    persona_before = client.get("/api/v1/persona").json()
    response = client.post("/api/v1/setup", json={"answers": full_answers()})
    assert response.status_code == 200
    result = response.json()
    assert result["status"] == "completed"
    assert result["idempotent"] is False

    profile = client.get("/api/v1/profile").json()
    assert profile["voice_description"] == profile_before["voice_description"]
    assert profile["onboarding_completed"] is False  # существующий мастер голоса ещё пройдёт
    assert "Близкий компаньон" in profile["persona"]
    assert "подробнее" in profile["preferences"]
    assert "меньше уточняющих вопросов" in profile["preferences"]
    assert "эмодзи" in profile["preferences"]

    persona = client.get("/api/v1/persona").json()
    assert persona["config_version"] == result["config_version"]
    assert "Близкий компаньон" in persona["identity"]["role"]
    assert persona["identity"]["values"] == persona_before["identity"]["values"]
    assert persona["identity"]["principles"] == persona_before["identity"]["principles"]
    assert len(persona["identity"]["boundaries"]) == len(
        persona_before["identity"]["boundaries"]
    ) + 3
    assert persona["affect"]["config"]["transition_limit"] == pytest.approx(0.40)
    assert persona["affect"]["config"]["decay_rate"] == pytest.approx(0.32)
    assert persona["initiative"]["level"] == "balanced"
    assert persona["initiative"]["categories"]["task"] is False
    assert persona["initiative"]["categories"]["memory"] is False

    # baseline изменён, но acquired-адаптация не затронута
    assert persona["traits"][0]["learned_adjustment"] == 0.0
    assert persona["traits"][0]["baseline"] != pytest.approx(
        next(
            item["baseline"]
            for item in persona_before["traits"]
            if item["trait"] == persona["traits"][0]["trait"]
        )
    )
    assert any(entry["entity"] == "setup" for entry in persona["history"])

    status = client.get("/api/v1/setup").json()
    assert status["status"] == "completed"
    assert status["applied"] is not None
    applied = status["applied"]
    assert applied["memory"]["capture_mode"] == "auto_confirm_important"
    assert applied["capabilities"]["desired_ids"] == [
        "voice_chat",
        "animated_avatar",
        "coding_assistance",
    ]
    assert len(client.get("/api/v1/memory").json()) == 0
    preview = client.post("/api/v1/setup/preview", json={"answers": full_answers()}).json()
    assert all(item["grants_permission"] is False for item in preview["capabilities"])


def test_communication_preferences_do_not_change_character_traits(client: TestClient) -> None:
    base = full_answers()
    plain = client.post(
        "/api/v1/setup/preview",
        json={"answers": {**base, "communication": {"styles": []}}},
    ).json()
    personalization = client.post(
        "/api/v1/setup/preview",
        json={"answers": {**base, "communication": full_answers()["communication"]}},
    ).json()
    assert plain["changes"]["traits"] == personalization["changes"]["traits"]
    assert "Любознательность" in personalization["changes"]["traits"]
    assert "Вдумчивость" in personalization["changes"]["traits"]


def test_mapping_is_deterministic_and_does_not_fix_mood(client: TestClient) -> None:
    affect_before = client.get("/api/v1/persona/state").json()["current"]
    first = client.post("/api/v1/setup", json={"answers": full_answers()}).json()
    persona_first = client.get("/api/v1/persona").json()
    affect_after = client.get("/api/v1/persona/state").json()["current"]
    assert affect_after["valence"] == affect_before["valence"]
    assert affect_after["arousal"] == affect_before["arousal"]

    # Идемпотентный повтор того же запроса ничего не меняет.
    second = client.post("/api/v1/setup", json={"answers": full_answers()}).json()
    assert second["idempotent"] is True
    assert second["config_version"] == first["config_version"]
    assert client.get("/api/v1/persona").json()["traits"] == persona_first["traits"]


def test_validation_rejects_unknown_options_and_schema_version(client: TestClient) -> None:
    bad_role = full_answers()
    bad_role["role"]["primary"] = "dictator"
    assert client.post("/api/v1/setup", json={"answers": bad_role}).status_code == 422

    bad_capability = full_answers()
    bad_capability["capabilities"]["desired_ids"] = ["execute_arbitrary_commands"]
    assert client.post("/api/v1/setup/preview", json={"answers": bad_capability}).status_code == 422

    bad_version = full_answers(schema_version=99)
    assert client.post("/api/v1/setup", json={"answers": bad_version}).status_code == 422

    extra = full_answers()
    extra["grant_root"] = True
    assert client.post("/api/v1/setup", json={"answers": extra}).status_code == 422


def test_partial_role_or_emotion_does_not_reset_trait_baselines(client: TestClient) -> None:
    assert client.post("/api/v1/setup", json={"answers": full_answers()}).status_code == 200
    before = {
        item["trait"]: item["baseline"]
        for item in client.get("/api/v1/persona").json()["traits"]
    }
    # Частичный ответ только на роль/эмоции не должен пересчитывать характер
    # от DEFAULT_BASELINES и затирать ручную настройку.
    assert (
        client.post(
            "/api/v1/setup",
            json={"answers": {"schema_version": 1, "role": {"primary": "smart_assistant"}}},
        ).status_code
        == 200
    )
    after_role = {
        item["trait"]: item["baseline"]
        for item in client.get("/api/v1/persona").json()["traits"]
    }
    assert after_role == before

    assert (
        client.post(
            "/api/v1/setup",
            json={"answers": {"schema_version": 1, "emotion": {"style": "restrained"}}},
        ).status_code
        == 200
    )
    after_emotion = {
        item["trait"]: item["baseline"]
        for item in client.get("/api/v1/persona").json()["traits"]
    }
    assert after_emotion == before


def test_setup_free_text_is_stored_as_wish_not_in_system_persona(client: TestClient) -> None:
    response = client.post("/api/v1/setup", json={"answers": full_answers()})
    assert response.status_code == 200
    preview = response.json()["preview"]
    wish = full_answers()["personality"]["free_text"]
    assert wish in preview["sections"]["character_wishes"][0]
    assert wish not in client.get("/api/v1/profile").json()["persona"]
    assert wish not in client.get("/api/v1/persona").json()["identity"]["self_description"]
    # Свободное пожелание всё ещё влияет на характер детерминированными сигналами.
    playfulness = next(
        item
        for item in client.get("/api/v1/persona").json()["traits"]
        if item["trait"] == "playfulness"
    )
    assert playfulness["baseline"] > 0.5


def test_partial_survey_preserves_existing_configuration(client: TestClient) -> None:
    client.post("/api/v1/setup", json={"answers": full_answers()})
    before = client.get("/api/v1/persona").json()
    partial = {"schema_version": 1, "communication": {"styles": ["brief"]}}
    response = client.post("/api/v1/setup", json={"answers": partial})
    assert response.status_code == 200
    after = client.get("/api/v1/persona").json()
    assert after["identity"] == before["identity"]
    assert after["traits"] == before["traits"]
    assert after["initiative"] == before["initiative"]
    assert after["affect"]["config"] == before["affect"]["config"]
    assert "короче" in client.get("/api/v1/profile").json()["preferences"]


def test_draft_skip_and_recovery_after_restart(
    settings: Settings, provider: FakeProvider
) -> None:
    with TestClient(create_app(settings, provider=provider)) as client:
        draft = full_answers(role={"primary": "smart_assistant"})
        response = client.patch("/api/v1/setup/draft", json={"answers": draft, "step": 2})
        assert response.status_code == 200
        assert response.json()["has_draft"] is True
        assert response.json()["draft_step"] == 2
        assert response.json()["status"] == "in_progress"

        # Пропуск сохраняет рабочие настройки и черновик для продолжения позже.
        skipped = client.post("/api/v1/setup/skip").json()
        assert skipped["status"] == "skipped"
        assert skipped["has_draft"] is True
        assert client.get("/api/v1/profile").json()["onboarding_completed"] is False

    # После перезапуска черновик и статус восстанавливаются из SQLite.
    with TestClient(create_app(settings, provider=provider)) as client:
        status = client.get("/api/v1/setup").json()
        assert status["status"] == "skipped"
        assert status["draft_step"] == 2
        assert status["draft"]["role"]["primary"] == "smart_assistant"
        assert client.delete("/api/v1/setup/draft").json()["has_draft"] is False


def test_rerun_preserves_learned_adjustments_history_voice_and_memory(
    settings: Settings, provider: FakeProvider
) -> None:
    with TestClient(create_app(settings, provider=provider)) as client:
        assert client.post("/api/v1/setup", json={"answers": full_answers()}).status_code == 200
        client.put(
            "/api/v1/profile",
            json={
                "name": "Айра",
                "persona": "Ручная правда профиля",
                "preferences": "Мои предпочтения",
                "voice_description": "Мой сохранённый голос",
                "onboarding_completed": True,
            },
        )
        client.post(
            "/api/v1/memory",
            json={"kind": "semantic", "content": "Пользователь любит чай с мятой"},
        )
        # Симулируем накопленную адаптацию и её аудит.
        service: SetupService = client.app.state.setup_service
        async def add_learned() -> None:
            await service._persona_repo.update_trait(
                "warmth", {"learned_adjustment": 0.12}
            )
            await service._persona_repo.add_history(
                entity="adaptation",
                action="applied",
                source="proposal",
                reason="Тестовая адаптация",
                after={"delta": 0.12, "trait": "warmth"},
            )

        import asyncio

        asyncio.run(add_learned())
        before = client.get("/api/v1/persona").json()
        history_count = len(before["history"])

        rerun = full_answers()
        rerun["role"]["primary"] = "smart_assistant"
        rerun["personality"]["selected"] = ["calm", "thoughtful"]
        assert client.post("/api/v1/setup", json={"answers": rerun}).status_code == 200

        after = client.get("/api/v1/persona").json()
        warmth = next(item for item in after["traits"] if item["trait"] == "warmth")
        assert warmth["learned_adjustment"] == pytest.approx(0.12)
        assert len(after["history"]) >= history_count
        assert any(item["entity"] == "adaptation" for item in after["history"])
        assert "Умный помощник" in after["identity"]["role"]
        assert client.get("/api/v1/profile").json()["voice_description"] == "Мой сохранённый голос"
        assert len(client.get("/api/v1/memory").json()) == 1


def test_transaction_is_rolled_back_on_error(
    settings: Settings, provider: FakeProvider, monkeypatch: pytest.MonkeyPatch
) -> None:
    with TestClient(create_app(settings, provider=provider)) as client:
        before_persona = client.get("/api/v1/persona").json()
        before_profile = client.get("/api/v1/profile").json()

        async def fail(*_args: Any, **_kwargs: Any) -> None:
            raise RuntimeError("Сбой записи")

        service: SetupService = client.app.state.setup_service
        monkeypatch.setattr(service._setup_repo, "save_in_session", fail)
        with pytest.raises(RuntimeError, match="Сбой записи"):
            client.post("/api/v1/setup", json={"answers": full_answers()})

        assert client.get("/api/v1/persona").json() == before_persona
        profile_after = client.get("/api/v1/profile").json()
        assert profile_after["name"] == before_profile["name"]
        assert profile_after["persona"] == before_profile["persona"]
        assert profile_after["voice_description"] == before_profile["voice_description"]
        assert client.get("/api/v1/setup").json()["status"] == "not_started"


def test_applied_configuration_reaches_next_chat_turn(
    client: TestClient, provider: FakeProvider
) -> None:
    session = client.post("/api/v1/sessions", json={}).json()
    assert client.post("/api/v1/setup", json={"answers": full_answers()}).status_code == 200
    request_id = str(uuid.uuid4())
    with client.websocket_connect("/api/v1/ws") as websocket:
        websocket.send_json(
            {
                "type": "chat.send",
                "request_id": request_id,
                "session_id": session["id"],
                "content": "Привет! Расскажи, что ты умеешь.",
                "model": "fake-model:latest",
            }
        )
        while True:
            event = websocket.receive_json()
            if event["type"] == "chat.completed":
                break
    messages = provider.calls[-1]["messages"]
    system_text = "\n".join(item["content"] for item in messages if item["role"] == "system")
    assert "<persona_context>" in system_text
    assert "Близкий компаньон" in system_text
    assert "манера общения" in system_text.lower() or "подробнее" in system_text
    assert "Предпочтения общения пользователя" in system_text
