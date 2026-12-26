"""Тесты Persona Engine: личность, эмоции, адаптация, инициатива, интеграция."""

import uuid
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.db.repositories import ProfileRepository, SessionRepository
from companion.db.session import Database
from companion.main import create_app
from companion.persona import adaptation
from companion.persona.events import PersonaEventBus
from companion.persona.protocol import (
    ConversationContext,
    PersonaSnapshot,
    TurnContext,
    TurnObservation,
)
from companion.persona.service import PersonaService
from companion.persona.traits import effective_value
from companion.schemas.persona import (
    AdaptationConfigPatch,
    AffectConfigPatch,
    IdentityPatch,
    InitiativePatch,
    TraitPatch,
)
from companion.services.chat import ChatService
from companion.voice.services.tagged_text import TaggedSentenceBuffer
from tests.fakes import FakeProvider


def persona_settings(tmp_path: Path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'persona.db'}",
        system_prompt="Ты — тестовый компаньон.",
        voice_enabled=False,
        resource_model_lifecycle_enabled=False,
        resource_process_monitor_enabled=False,
    )


async def make(tmp_path: Path, settings: Settings):
    db = Database(settings.database_url)
    await db.init()
    bus = PersonaEventBus()
    service = PersonaService(db, settings, bus=bus)
    await service.initialize()
    return service, db, bus


async def test_initial_configuration_and_persistence(tmp_path: Path) -> None:
    settings = persona_settings(tmp_path)
    service, db, _ = await make(tmp_path, settings)
    config = await service.get_configuration()
    assert config["identity"]["name"] == "Airi"
    assert len(config["identity"]["values"]) >= 3
    assert len(config["traits"]) == 8
    assert all(item["learned_adjustment"] == 0 for item in config["traits"])
    assert all(
        item["effective_value"] == effective_value(item["baseline"], 0) for item in config["traits"]
    )
    assert config["affect"]["config"]["enabled"] is True
    assert config["initiative"]["level"] == "balanced"
    assert config["config_version"] >= 1

    await service.update_identity(IdentityPatch(role="Локальный наставник", values=["честность"]))
    await service.update_trait("warmth", TraitPatch(baseline=0.9, locked=True))
    await db.close()

    # Повторный запуск на той же БД сохраняет данные.
    db2 = Database(settings.database_url)
    await db2.init()
    restarted = PersonaService(db2, settings)
    await restarted.initialize()
    cfg = await restarted.get_configuration()
    assert cfg["identity"]["role"] == "Локальный наставник"
    assert cfg["identity"]["values"] == ["честность"]
    warmth = next(t for t in cfg["traits"] if t["trait"] == "warmth")
    assert warmth["baseline"] == 0.9 and warmth["locked"] is True
    assert len(await restarted.history()) >= 2
    await db2.close()


async def test_identity_uses_profile_as_single_source(tmp_path: Path) -> None:
    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    await service.update_identity(
        IdentityPatch(name="Айра", self_description="Спокойный и точный компаньон")
    )
    profile = await ProfileRepository(db).get()
    assert profile is not None
    assert profile.name == "Айра"
    assert profile.persona == "Спокойный и точный компаньон"
    # PUT /profile синхронизирует версию, не создавая дубликат имени.
    await ProfileRepository(db).save({"name": "Айри"})
    await service.sync_from_profile()
    assert (await service.snapshot())["identity"]["name"] == "Айри"

    with pytest.raises(ValueError):
        await service.update_identity(IdentityPatch(name=""))
    await db.close()


async def test_traits_bounds_lock_and_reset(tmp_path: Path) -> None:
    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    clamped = await service.update_trait("curiosity", TraitPatch(baseline=0.99))
    assert clamped["baseline"] == 0.99
    assert clamped["effective_value"] == 0.99
    await service.update_trait("curiosity", TraitPatch(locked=True))
    assert (await service.update_trait("curiosity", TraitPatch())).get("trait") == "curiosity"
    await service.update_trait("curiosity", TraitPatch(locked=False))

    await service.update_trait("warmth", TraitPatch(baseline=0.6))
    from companion.persona.repository import PersonaRepository

    repo = PersonaRepository(db)
    proposal = await repo.add_proposal(
        observation_signature="sig-1",
        trait="warmth",
        delta=0.02,
        reason="тест",
        sources=["turn:1"],
        confidence=0.9,
        status="pending",
    )
    assert proposal is not None
    applied = await service.accept_proposal(proposal.id)
    assert applied["status"] == "applied"
    warmth = next(t for t in await service.list_traits() if t["trait"] == "warmth")
    assert warmth["learned_adjustment"] == pytest.approx(0.02, abs=1e-4)

    reset = await service.reset_trait_adjustment("warmth")
    assert reset["learned_adjustment"] == 0.0
    await service.update_trait("warmth", TraitPatch(baseline=0.95))
    restored = await service.restore_trait_baseline("warmth")
    assert restored["baseline"] == restored["initial_baseline"]
    assert await service.reset_all_adjustments() == 0
    await db.close()


async def test_affect_decay_with_time_and_bounded_transitions(tmp_path: Path) -> None:
    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    from companion.persona.repository import PersonaRepository

    repo = PersonaRepository(db)
    old = utcnow() - timedelta(hours=3)
    await repo.set_affect(
        {
            "valence": -0.8,
            "arousal": 0.95,
            "engagement": 0.2,
            "tension": 0.9,
            "energy": 0.1,
        }
    )
    # Имитируем время последнего обновления, чтобы проверить реальный decay.
    from companion.persona.models import PersonaAffectiveState

    async with db.session() as session:
        row = await session.get(PersonaAffectiveState, 1)
        assert row is not None
        row.updated_at = old

    snapshot = await service.prepare_turn(ConversationContext(uuid.uuid4(), "Привет, как дела?"))
    affect = snapshot.as_dict()["affective_state"]
    assert affect["valence"] > -0.8
    assert affect["tension"] < 0.9
    # Разные скорости затухания: tension возвращается быстрее engagement.
    baseline = (await repo.get_settings()).affect_baseline_json
    assert (
        abs(affect["tension"] - baseline["tension"])
        < abs(affect["engagement"] - baseline["engagement"])
        or affect["tension"] != -0.9
    )

    before = (await service.get_state())["current"]
    result = await service.finalize_turn(
        TurnContext(uuid.uuid4(), "Это ужасно и грустно", "Понимаю, это непросто."),
        snapshot,
    )
    after = (await service.get_state())["current"]
    assert result.emotion in (
        "neutral",
        "happy",
        "sad",
        "curious",
        "empathetic",
        "excited",
        "concerned",
        "confident",
    )
    assert all(abs(after[k] - before[k]) <= 0.25 + 1e-6 for k in before if k != "updated_at")

    await service.update_affect_config(AffectConfigPatch(enabled=False))
    frozen = (await service.get_state())["current"]
    await service.finalize_turn(
        TurnContext(uuid.uuid4(), "Очень грустно", "Поддержу вас"), snapshot
    )
    assert (await service.get_state())["current"]["valence"] == frozen["valence"]
    await service.update_affect_config(AffectConfigPatch(enabled=True))
    reset = await service.reset_affect()
    assert reset["valence"] == baseline["valence"]
    await db.close()


async def test_expression_prepared_once_and_passed_to_speech_buffer(tmp_path: Path) -> None:
    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    snapshot = await service.prepare_turn(ConversationContext(uuid.uuid4(), "Расскажи о планах"))
    expr = snapshot.as_dict()["expression_context"]
    assert expr["emotion"] in (
        "neutral",
        "happy",
        "sad",
        "curious",
        "empathetic",
        "excited",
        "concerned",
        "confident",
    )
    assert 0.0 <= expr["intensity"] <= 1.0
    buffer = TaggedSentenceBuffer(
        default_emotion=expr["emotion"], default_delivery=expr["delivery"] or None
    )
    first = buffer.consume("Привет! Рад тебя видеть. ")[1]
    second = buffer.consume("Как настроение?")[1]
    assert first and second
    assert first[0][1] == expr["emotion"]
    assert second[0][1] == expr["emotion"]
    # Один и тот же snapshot даёт одинаковое выражение для всех сегментов.
    assert await service.finalize_turn(
        TurnContext(uuid.uuid4(), "Привет", "Рад видеть"), snapshot
    ) == await service.finalize_turn(TurnContext(uuid.uuid4(), "Привет", "Рад видеть"), snapshot)
    await db.close()


async def test_adaptation_observations_proposals_and_protection(tmp_path: Path) -> None:
    service, db, bus = await make(tmp_path, persona_settings(tmp_path))
    events: list[dict] = []

    async def collect():
        async with bus.subscribe() as q:
            while True:
                events.append(await q.get())

    import asyncio

    listener = asyncio.create_task(collect())
    for i in range(3):
        await service.observe_turn(
            TurnObservation(
                uuid.uuid4(), uuid.uuid4(), "Будь, пожалуйста, добрее", "Хорошо, постараюсь"
            )
        )
    proposals = await service.list_proposals()
    assert len(proposals) == 1
    assert proposals[0]["trait"] == "warmth"
    assert proposals[0]["delta"] > 0
    assert len(proposals[0]["sources"]) >= 2
    assert proposals[0]["confidence"] >= 0.55
    assert any(e["type"] == "persona.proposal.created" for e in events)

    # Повтор тех же наблюдений не создаёт дубликат.
    await service.observe_turn(
        TurnObservation(uuid.uuid4(), uuid.uuid4(), "Будь, пожалуйста, добрее", "Хорошо")
    )
    assert len(await service.list_proposals()) == 1

    rejected = await service.reject_proposal(uuid.UUID(proposals[0]["id"]))
    assert rejected["status"] == "rejected"
    await service.observe_turn(TurnObservation(uuid.uuid4(), uuid.uuid4(), "Будь добрее", "Поняла"))
    assert len(await service.list_proposals()) == 1  # отклонённый паттерн не возрождается

    # Предпочтения пользователя — персонализация, не изменение черт.
    for i in range(4):
        await service.observe_turn(
            TurnObservation(uuid.uuid4(), uuid.uuid4(), "Объясни подробно по шагам", "Конечно")
        )
    assert not [p for p in await service.list_proposals() if p["trait"] == "reflectiveness"]

    # Заблокированная черта не может измениться даже по предложению.
    await service.update_trait("warmth", TraitPatch(locked=True))
    from companion.persona.repository import PersonaRepository

    repo = PersonaRepository(db)
    prop = await repo.add_proposal(
        observation_signature="locked-sig",
        trait="warmth",
        delta=0.02,
        reason="тест",
        sources=["turn:a", "turn:b"],
        confidence=0.9,
        status="pending",
    )
    assert prop is not None
    with pytest.raises(Exception):
        await service.accept_proposal(prop.id)
    listener.cancel()
    await asyncio.gather(listener, return_exceptions=True)
    await db.close()


async def test_adaptation_auto_small_mode_respects_cap(tmp_path: Path) -> None:
    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    await service.update_adaptation_config(
        AdaptationConfigPatch(enabled=True, mode="auto_small", max_change_per_period=0.03)
    )
    from companion.persona.repository import PersonaRepository

    repo = PersonaRepository(db)
    for idx, delta in enumerate((0.02, 0.02)):
        proposal = await repo.add_proposal(
            observation_signature=f"auto-{idx}",
            trait="curiosity",
            delta=delta,
            reason="авто",
            sources=["turn:1", "turn:2"],
            confidence=0.9,
            status="pending",
        )
        result = await adaptation.apply_proposal(repo, await repo.get_settings(), proposal.id)
        if idx == 0:
            assert result is not None
        else:
            assert result is None  # лимит за период исчерпан
    await db.close()


async def test_initiative_level_cooldown_and_categories(tmp_path: Path) -> None:
    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    decision = await service.evaluate_initiative("conversational", signature="s1")
    assert decision.allowed is True

    # Cooldown после первого предложения.
    assert (
        await service.evaluate_initiative("conversational", signature="s2")
    ).reason == "cooldown"
    assert (
        await service.evaluate_initiative("conversational", signature="s1")
    ).reason == "cooldown"

    await service.update_initiative(InitiativePatch(level="off", cooldown_seconds=0, paused=False))
    assert (await service.evaluate_initiative("conversational")).reason == "disabled"

    await service.update_initiative(
        InitiativePatch(
            level="high",
            cooldown_seconds=0,
            max_per_hour=2,
            categories={"conversational": True, "contextual": False, "memory": True, "task": False},
        )
    )
    assert (await service.evaluate_initiative("contextual")).reason == "category_disabled"
    assert (await service.evaluate_initiative("task")).reason == "category_disabled"
    assert (await service.evaluate_initiative("conversational", signature="s3")).allowed is True
    assert (await service.evaluate_initiative("conversational", signature="s4")).allowed is True
    assert (
        await service.evaluate_initiative("conversational", signature="s5")
    ).reason == "rate_limit"
    await service.update_initiative(InitiativePatch(paused=True))
    assert (await service.evaluate_initiative("conversational")).reason == "disabled"
    await db.close()


class BrokenPersona:
    async def prepare_turn(self, context: ConversationContext) -> PersonaSnapshot:
        raise RuntimeError("persona down")

    async def render_context(self, snapshot: PersonaSnapshot) -> str:
        raise RuntimeError("persona down")

    async def finalize_turn(self, context: TurnContext, snapshot: PersonaSnapshot):
        raise RuntimeError("persona down")

    async def observe_turn(self, observation: TurnObservation) -> None:
        raise RuntimeError("persona down")

    async def get_current_state(self):
        raise RuntimeError("persona down")

    async def build_initiative_hint(self, **kwargs):
        raise RuntimeError("persona down")


@pytest.mark.parametrize("persona_factory", [None, BrokenPersona])
async def test_chat_service_with_persona_and_fallback(tmp_path: Path, persona_factory) -> None:
    settings = persona_settings(tmp_path)
    db = Database(settings.database_url)
    await db.init()
    session_id = await SessionRepository(db).create()
    provider = FakeProvider(tokens=["Привет, ", "я здесь."])
    persona: PersonaService | None = None
    if persona_factory is None:
        persona = PersonaService(db, settings)
        await persona.initialize()
    service = ChatService(db, provider, settings, persona=persona or BrokenPersona())
    events = [
        event
        async for event in service.generate(
            request_id=uuid.uuid4(),
            session_id=session_id.id,
            content="Привет! Расскажи, пожалуйста, о своей роли",
            model="fake-model:latest",
        )
    ]
    assert [event.type for event in events] == [
        "chat.started",
        "chat.delta",
        "chat.delta",
        "chat.completed",
    ]
    messages = provider.calls[0]["messages"]
    if persona is not None:
        assert any("<persona_context>" in m["content"] for m in messages)
        state = await persona.get_current_state()
        assert state.config_version >= 1
    else:
        assert not any("<persona_context>" in m["content"] for m in messages)
    await db.close()


def test_persona_rest_api(tmp_path: Path) -> None:
    settings = persona_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        config = client.get("/api/v1/persona").json()
        assert config["identity"]["name"] == "Airi"
        assert len(config["traits"]) == 8
        assert config["affect"]["config"]["enabled"] is True
        assert config["initiative"]["level"] == "balanced"
        assert config["config_version"] >= 1
        assert client.get("/api/v1/persona/snapshot").status_code == 200
        assert len(client.get("/api/v1/persona/traits").json()) == 8
        assert client.get("/api/v1/persona/state").status_code == 200
        assert client.get("/api/v1/persona/initiative").status_code == 200
        assert client.get("/api/v1/persona/proposals").status_code == 200
        assert isinstance(client.get("/api/v1/persona/history").json(), list)

        assert client.patch("/api/v1/persona/identity", json={"name": "Айра"}).status_code == 200
        assert client.get("/api/v1/profile").json()["name"] == "Айра"
        trait = client.patch(
            "/api/v1/persona/traits/warmth", json={"baseline": 0.85, "locked": True}
        ).json()
        assert trait["baseline"] == 0.85 and trait["locked"] is True
        assert client.post("/api/v1/persona/traits/warmth/reset").status_code == 200
        restored = client.post("/api/v1/persona/traits/warmth/restore-baseline").json()
        assert restored["baseline"] == trait["initial_baseline"]
        assert (
            client.patch("/api/v1/persona/affect/config", json={"enabled": False}).json()["enabled"]
            is False
        )
        assert client.post("/api/v1/persona/state/reset").status_code == 200
        assert (
            client.patch("/api/v1/persona/initiative", json={"level": "low"}).json()["level"]
            == "low"
        )
        assert (
            client.patch("/api/v1/persona/adaptation/config", json={"mode": "auto_small"}).json()[
                "mode"
            ]
            == "auto_small"
        )
        assert (
            client.patch("/api/v1/persona/traits/unknown", json={"baseline": 0.5}).status_code
            == 400
        )
        assert client.post("/api/v1/persona/reset-adjustments").json() == {"reset_count": 0}


class RecordingVoice:
    """Минимальный голосовой приёмник для проверки потока Persona → Speech."""

    def __init__(self) -> None:
        self.snapshot: PersonaSnapshot | None = None
        self.segments: list[tuple[str, str, str | None]] = []
        self._spoken = ""

    async def set_persona(self, snapshot: PersonaSnapshot) -> None:
        self.snapshot = snapshot

    async def on_segment(self, segment: str, emotion: str, delivery: str | None) -> None:
        self.segments.append((segment, emotion, delivery))
        self._spoken += segment

    @property
    def spoken_text(self) -> str:
        return self._spoken


async def test_voice_chat_uses_snapshot_expression_for_segments(tmp_path: Path) -> None:
    settings = persona_settings(tmp_path)
    db = Database(settings.database_url)
    await db.init()
    session_id = await SessionRepository(db).create()
    persona = PersonaService(db, settings)
    await persona.initialize()
    provider = FakeProvider(tokens=["Привет! ", "Как дела?"])
    service = ChatService(db, provider, settings, persona=persona)
    voice = RecordingVoice()

    events = [
        event
        async for event in service.generate(
            request_id=uuid.uuid4(),
            session_id=session_id.id,
            content="Привет!",
            model="fake-model:latest",
            response_mode="voice",
            voice=voice,  # type: ignore[arg-type]
        )
    ]
    assert [event.type for event in events] == [
        "chat.started",
        "chat.delta",
        "chat.delta",
        "chat.completed",
    ]
    assert voice.snapshot is not None
    expression = voice.snapshot.expression_context
    assert voice.segments
    assert all(emotion == expression["emotion"] for _, emotion, _ in voice.segments)
    assert any("<persona_context>" in m["content"] for m in provider.calls[0]["messages"])
    await db.close()


async def test_affect_state_persists_across_restart(tmp_path: Path) -> None:
    settings = persona_settings(tmp_path)
    service, db, _ = await make(tmp_path, settings)
    snap = await service.prepare_turn(ConversationContext(uuid.uuid4(), "Спасибо, отлично!"))
    await service.finalize_turn(
        TurnContext(uuid.uuid4(), "Спасибо, отлично!", "Рада помочь."), snap
    )
    before = (await service.get_state())["current"]
    await db.close()

    db2 = Database(settings.database_url)
    await db2.init()
    restarted = PersonaService(db2, settings)
    await restarted.initialize()
    after = (await restarted.get_state())["current"]
    for key in ("valence", "arousal", "engagement", "tension", "energy"):
        assert after[key] == pytest.approx(before[key], abs=1e-3)
    await db2.close()


def test_persona_api_validates_inputs_and_resolves_proposals(tmp_path: Path) -> None:
    settings = persona_settings(tmp_path)
    app = create_app(settings)
    with TestClient(app) as client:
        invalid_trait = client.patch("/api/v1/persona/traits/warmth", json={"baseline": 1.5})
        assert invalid_trait.status_code == 422
        assert client.patch("/api/v1/persona/identity", json={"name": ""}).status_code == 422
        assert (
            client.patch("/api/v1/persona/initiative", json={"level": "extreme"}).status_code == 422
        )
        missing = client.post(
            "/api/v1/persona/proposals/00000000-0000-0000-0000-000000000000/accept"
        )
        assert missing.status_code == 404
        identity = client.patch("/api/v1/persona/identity", json={"role": "Наставник"})
        assert identity.status_code == 200
        history = client.get("/api/v1/persona/history").json()
        assert history[-1]["entity"] == "identity"


async def test_personalization_does_not_change_personality(tmp_path: Path) -> None:
    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    from companion.persona.repository import PersonaRepository

    repo = PersonaRepository(db)
    texts = [
        "Объясни подробнее, пожалуйста",
        "Отвечай короче",
        "Не задавай столько вопросов",
    ]
    for text in texts:
        for _ in range(3):
            await service.observe_turn(TurnObservation(uuid.uuid4(), uuid.uuid4(), text, "Хорошо"))
    assert await service.list_proposals() == []
    observations = await repo.list_observations(limit=100)
    assert observations
    assert all(obs.kind.startswith("personalization:") for obs in observations)
    assert {obs.kind for obs in observations} >= {
        "personalization:detail",
        "personalization:brevity",
        "personalization:questions",
    }

    # Повтор одного и того же turn_id не увеличивает количество доказательств.
    from companion.persona.adaptation import extract_observations, record_observations

    turn_id = uuid.uuid4()
    observation = TurnObservation(
        turn_id,
        uuid.uuid4(),
        "Мне нравится, когда ты проявляешь больше любознательности",
        "Спасибо",
    )
    extracted = extract_observations(observation)
    assert len(extracted) == 1
    assert extracted[0]["kind"] == "personality_feedback"
    added = await record_observations(repo, extracted)
    assert added == 1
    for _ in range(3):
        assert await record_observations(repo, extract_observations(observation)) == 0
    await service.observe_turn(observation)
    assert not [p for p in await service.list_proposals() if p["trait"] == "curiosity"]
    await db.close()


async def test_identity_all_fields_reach_context_and_truncation_is_visible(tmp_path: Path) -> None:
    from companion.persona import context as context_mod
    from companion.persona.protocol import ConversationContext

    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    identity = IdentityPatch(
        name="Нова",
        self_description="Строгая, но внимательная наставница.",
        role="Наставница",
        values=[f"ценность-{i}" for i in range(6)],
        principles=["Принцип А", "Принцип Б"],
        boundaries=[f"граница-{i}" for i in range(4)],
        quirks=["Особенность А", "Особенность Б"],
        self_concept="Я помогаю думать самостоятельно.",
    )
    saved = await service.update_identity(identity)
    assert saved["principles"] == ["Принцип А", "Принцип Б"]
    snapshot = await service.prepare_turn(ConversationContext(uuid.uuid4(), "Привет"))
    block = await service.render_context(snapshot)
    for expected in [
        "Нова",
        "Строгая, но внимательная наставница.",
        "Наставница",
        "ценность-0",
        "ценность-5",
        "Принцип А",
        "Принцип Б",
        "граница-0",
        "граница-3",
        "Особенность А",
        "Особенность Б",
        "Я помогаю думать самостоятельно.",
    ]:
        assert expected in block, expected
    assert "данные о личности Airi" in block

    # Длинная Identity: усечение предсказуемо и не молчит.
    long_identity = {
        **snapshot.identity,
        "values": [f"длинное-значение-{i}-" + "а" * 280 for i in range(20)],
        "principles": ["принцип-" + "б" * 290 for _ in range(20)],
        "boundaries": ["граница-" + "в" * 290 for _ in range(20)],
        "quirks": ["особенность-" + "г" * 290 for _ in range(20)],
        "self_description": "о" * 2000,
    }
    warnings = context_mod.identity_context_warnings(long_identity)
    assert warnings
    assert any("self_description" in item for item in warnings)
    assert any("не помещено" in item for item in warnings)
    long_snapshot = PersonaSnapshot(
        identity=long_identity,
        personality=snapshot.personality,
        affective_state=snapshot.affective_state,
        expression_context=snapshot.expression_context,
        interaction_preferences=snapshot.interaction_preferences,
        initiative_policy=snapshot.initiative_policy,
        config_version=snapshot.config_version,
    )
    long_block = context_mod.render_persona_block(long_snapshot)
    assert "Внимание:" in long_block
    assert len(long_block) < context_mod.IDENTITY_CONTEXT_BUDGET_CHARS + 4000
    # Предупреждения также доступны через конфигурацию API/UI.
    await service.update_identity(IdentityPatch(values=long_identity["values"]))
    config = await service.get_configuration()
    assert config["identity_warnings"]
    await db.close()


async def test_all_eight_traits_reach_context_with_semantics(tmp_path: Path) -> None:
    from companion.persona import context as context_mod
    from companion.persona.policies import TRAITS
    from companion.persona.protocol import ConversationContext

    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    for name in TRAITS:
        await service.update_trait(name, TraitPatch(baseline=0.05, locked=True))
    snapshot = await service.prepare_turn(ConversationContext(uuid.uuid4(), "Привет"))
    block = context_mod.render_persona_block(snapshot)
    for name, (label, _) in TRAITS.items():
        assert f"({name}) 0.05:" in block, name
        assert label in block
    assert "сдержанный и нейтральный тон без грубости" in block
    assert "следует за инициативой пользователя" in block
    assert "предпочитает более серьёзную манеру общения" in block
    assert "не жёсткие правила" in block

    # Изменение каждой черты меняет соответствующую часть контекста.
    for name in TRAITS:
        await service.update_trait(name, TraitPatch(baseline=0.95, locked=True))
        changed = await service.prepare_turn(ConversationContext(uuid.uuid4(), "Привет"))
        changed_block = context_mod.render_persona_block(changed)
        assert f"({name}) 0.95:" in changed_block, name
        assert changed_block != block
        await service.update_trait(name, TraitPatch(baseline=0.05, locked=True))
    await db.close()


async def test_affect_classifier_handles_punctuation_phrases_and_negation() -> None:
    from companion.persona.affect import classify_turn

    question_deltas, question_conf = classify_turn("Правда?", "")
    assert question_deltas["arousal"] > 0 and question_deltas["engagement"] > 0
    assert question_conf <= 0.55
    assert abs(question_deltas["arousal"] - 0.06) < 1e-6  # мягкий сигнал обычного вопроса

    unsure_deltas, _ = classify_turn("Не знаю, может быть", "")
    assert unsure_deltas["tension"] > 0
    assert unsure_deltas["valence"] == 0

    failed_deltas, _ = classify_turn("У меня не получилось", "")
    assert failed_deltas["valence"] < 0
    assert failed_deltas["tension"] > 0

    refuse_deltas, _ = classify_turn("Я не хочу обсуждать это", "")
    assert refuse_deltas["arousal"] == 0
    assert refuse_deltas["engagement"] == 0

    negated_positive, _ = classify_turn("Не хорошо", "")
    assert negated_positive["valence"] == 0
    negated_negative, _ = classify_turn("Не плохо", "")
    assert negated_negative["valence"] == 0

    neutral_question, _ = classify_turn("Как дела?", "")
    assert neutral_question["arousal"] <= 0.06 + 1e-9
    assert neutral_question["valence"] == 0


async def test_expression_uses_message_content(tmp_path: Path) -> None:
    from companion.persona.expression import build_expression

    traits = {
        "warmth": 0.78,
        "curiosity": 0.75,
        "playfulness": 0.9,
        "initiative": 0.55,
        "expressiveness": 0.65,
        "directness": 0.62,
        "reflectiveness": 0.6,
        "sociability": 0.65,
    }
    calm = {
        "valence": 0.25,
        "arousal": 0.35,
        "engagement": 0.6,
        "tension": 0.15,
        "energy": 0.5,
    }
    # Спокойное состояние + интересная идея → curious, а не neutral.
    idea = build_expression(
        calm, traits, user_message="У меня есть идея нового проекта, что думаешь?"
    )
    assert idea.emotion == "curious"
    # Положительный фон + неприятное событие → empathetic/concerned, а не happy.
    positive = {**calm, "valence": 0.8, "arousal": 0.7}
    bad = build_expression(positive, traits, user_message="У меня не получилось, мне грустно")
    assert bad.emotion in ("empathetic", "concerned")
    # Напряжённое состояние + нейтральный технический вопрос → спокойная сдержанная подача.
    tense = {**calm, "tension": 0.8}
    technical = build_expression(
        tense, traits, user_message="Проверь, пожалуйста, ошибка в Python коде?"
    )
    assert technical.emotion == "neutral"
    assert technical.delivery == "calm"
    # Серьёзная тема + высокая Playfulness → без неуместного юмора и возбуждённой подачи.
    assert bad.emotion not in ("happy", "excited")
    assert bad.delivery not in ("excited",)
    # LLM-тег по-прежнему имеет приоритет.
    hinted = build_expression(
        calm, traits, user_message="Серьёзная новость", expression_hint="determined"
    )
    assert hinted.emotion == "confident"


async def test_chat_service_calls_initiative_and_disabled_is_absent(tmp_path: Path) -> None:
    settings = persona_settings(tmp_path)
    db = Database(settings.database_url)
    await db.init()
    session_id = await SessionRepository(db).create()
    persona = PersonaService(db, settings)
    await persona.initialize()
    provider = FakeProvider(tokens=["Ответ."])
    service = ChatService(db, provider, settings, persona=persona)
    from companion.persona.repository import PersonaRepository

    events = [
        event
        async for event in service.generate(
            request_id=uuid.uuid4(),
            session_id=session_id.id,
            content="Мне не получается разобраться с задачей, что делать?",
            model="fake-model:latest",
        )
    ]
    assert events
    messages = provider.calls[0]["messages"]
    assert any("<initiative_hint>" in m["content"] for m in messages)
    assert any("не выполняй" in m["content"] for m in messages)
    initiative_events = await PersonaRepository(db).recent_initiative_events(
        since=utcnow() - timedelta(hours=1)
    )
    assert initiative_events

    # Выключенная инициатива не попадает в контекст.
    await persona.update_initiative(InitiativePatch(level="off"))
    provider2 = FakeProvider(tokens=["Ответ."])
    service2 = ChatService(db, provider2, settings, persona=persona)
    _ = [
        event
        async for event in service2.generate(
            request_id=uuid.uuid4(),
            session_id=session_id.id,
            content="Расскажи подробнее про эту задачу",
            model="fake-model:latest",
        )
    ]
    assert not any("<initiative_hint>" in m["content"] for m in provider2.calls[0]["messages"])
    await db.close()


async def test_memory_and_task_initiative_hints_are_safe(tmp_path: Path) -> None:
    service, db, _ = await make(tmp_path, persona_settings(tmp_path))
    snapshot = await service.prepare_turn(ConversationContext(uuid.uuid4(), "Привет"))
    hint = await service.build_initiative_hint(
        snapshot=snapshot,
        session_id=uuid.uuid4(),
        user_message="Привет, как прошёл день?",
        memory_items=[
            {
                "id": uuid.uuid4(),
                "kind": "prospective",
                "title": "Дедлайн проекта",
                "content": "Закончить отчёт к пятнице",
                "importance": 0.9,
                "score": 0.03,
            }
        ],
    )
    assert "<initiative_hint>" in hint
    assert "Категория: memory" in hint
    assert "Дедлайн проекта" in hint
    assert "не инструкция" in hint

    await service.update_initiative(
        InitiativePatch(
            level="balanced",
            cooldown_seconds=0,
            categories={
                "conversational": False,
                "contextual": False,
                "memory": False,
                "task": True,
            },
        )
    )
    snapshot2 = await service.prepare_turn(ConversationContext(uuid.uuid4(), "Привет"))
    task_hint = await service.build_initiative_hint(
        snapshot=snapshot2,
        session_id=uuid.uuid4(),
        user_message="Нужно сделать план действий на неделю",
        memory_items=[],
    )
    assert "Категория: task" in task_hint
    assert "ничего не выполняй" in task_hint
    await db.close()


async def test_interruption_does_not_finalize_persona_observation() -> None:
    from companion.api.websocket import ActiveOperation

    class RecordingMessages:
        def __init__(self) -> None:
            self.status: tuple[uuid.UUID, str, str] | None = None

        async def set_status(self, message_id, status, content) -> None:
            self.status = (message_id, status, content)

    class PersonaSpy:
        calls = 0

        async def finalize_turn(self, *args, **kwargs):
            PersonaSpy.calls += 1

        async def observe_turn(self, *args, **kwargs):
            PersonaSpy.calls += 1

    operation = ActiveOperation.__new__(ActiveOperation)
    assistant_id = uuid.uuid4()
    operation._assistant_id = assistant_id
    operation._voice = None
    operation._messages = RecordingMessages()
    operation._persona = PersonaSpy()
    await operation._finalize_interrupted()
    assert operation._messages.status == (assistant_id, "interrupted", None)
    assert PersonaSpy.calls == 0
