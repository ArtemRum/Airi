"""PersonaService: единая точка управления личностью, состоянием и инициативой."""

import logging
import uuid
from typing import Any

from companion.core.config import Settings
from companion.db.repositories import ProfileRepository
from companion.db.session import Database
from companion.persona import adaptation
from companion.persona import affect as affect_mod
from companion.persona import context as context_mod
from companion.persona import expression as expression_mod
from companion.persona import identity as identity_mod
from companion.persona import initiative as initiative_mod
from companion.persona import traits as traits_mod
from companion.persona.events import PersonaEventBus
from companion.persona.models import PersonaProposal
from companion.persona.protocol import (
    ConversationContext,
    PersonaSnapshot,
    PersonaState,
    TurnContext,
    TurnExpression,
    TurnObservation,
)
from companion.persona.repository import PersonaRepository
from companion.schemas.persona import (
    AdaptationConfigPatch,
    AffectConfigPatch,
    IdentityPatch,
    InitiativePatch,
    TraitPatch,
)

logger = logging.getLogger(__name__)


def _proposal_view(row: PersonaProposal) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "kind": row.kind,
        "trait": row.trait,
        "delta": float(row.delta),
        "reason": row.reason,
        "sources": list(row.sources_json or []),
        "confidence": float(row.confidence),
        "status": row.status,
        "created_at": row.created_at,
        "resolved_at": row.resolved_at,
    }


def _history_view(row: Any) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "entity": row.entity,
        "action": row.action,
        "source": row.source,
        "reason": row.reason,
        "created_at": row.created_at,
        "before": dict(row.before_json or {}),
        "after": dict(row.after_json or {}),
    }


class PersonaService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        bus: PersonaEventBus | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._repository = PersonaRepository(db)
        self._profiles = ProfileRepository(db)
        self._bus = bus or PersonaEventBus()
        self._initialized = False

    @property
    def bus(self) -> PersonaEventBus:
        return self._bus

    async def initialize(self) -> None:
        if not self._initialized:
            await self._repository.ensure_initialized()
            self._initialized = True

    async def _ready(self) -> None:
        if not self._initialized:
            await self.initialize()

    # --- Снимок и конфигурация ----------------------------------------------

    async def _assemble_snapshot(
        self, *, decay_if_needed: bool = False, user_message: str = ""
    ) -> PersonaSnapshot:
        await self._ready()
        settings = await self._repository.get_settings()
        identity = await identity_mod.load_identity(self._repository, self._profiles)
        traits = await self._repository.list_traits()
        state = await self._repository.get_affect()
        affect = affect_mod.affect_dict(state)
        if decay_if_needed and settings.affect_enabled:
            baseline = settings.affect_baseline_json or {}
            decayed = affect_mod.decay(
                affect,
                baseline,
                affect_mod.elapsed_seconds(state.updated_at),
                float(settings.affect_decay_rate),
            )
            if any(
                abs(decayed[k] - affect[k]) >= float(settings.affect_min_delta) * 0.1
                for k in affect_mod.AFFECT_KEYS
            ):
                state = await self._repository.set_affect(decayed)
                affect = affect_mod.affect_dict(state)
        profile = await self._profiles.get()
        preferences = profile.preferences if profile else ""
        expression = expression_mod.build_expression(
            affect,
            {
                traits_mod.trait_view(row)["trait"]: traits_mod.trait_view(row)["effective_value"]
                for row in traits
            },
            user_message=user_message,
        )
        return context_mod.build_snapshot(
            identity=identity,
            traits=traits,
            affect=affect,
            settings=settings,
            expression=expression,
            interaction_preferences=preferences,
        )

    async def snapshot(self) -> dict[str, Any]:
        return (await self._assemble_snapshot()).as_dict()

    async def render_context(self, snapshot: PersonaSnapshot) -> str:
        return context_mod.render_persona_block(snapshot)

    async def get_configuration(self) -> dict[str, Any]:
        await self._ready()
        snap = await self._assemble_snapshot()
        settings = await self._repository.get_settings()
        state = await self._repository.get_affect()
        proposals = await self._repository.list_proposals(limit=100)
        history = await self._repository.list_history(limit=100)
        profile = await self._profiles.get()
        return {
            "identity": snap.identity,
            "traits": [traits_mod.trait_view(row) for row in await self._repository.list_traits()],
            "affect": {
                "current": affect_mod.affect_dict(state),
                "config": {
                    "enabled": bool(settings.affect_enabled),
                    "decay_rate": float(settings.affect_decay_rate),
                    "transition_limit": float(settings.affect_transition_limit),
                    "min_delta": float(settings.affect_min_delta),
                    "baseline": dict(settings.affect_baseline_json or {}),
                },
            },
            "initiative": {
                "level": settings.initiative_level,
                "cooldown_seconds": settings.initiative_cooldown_seconds,
                "max_per_hour": settings.initiative_max_per_hour,
                "paused": bool(settings.initiative_paused),
                "categories": dict(settings.initiative_categories_json or {}),
            },
            "adaptation": {
                "enabled": bool(settings.adaptation_enabled),
                "mode": settings.adaptation_mode,
                "max_change_per_period": float(settings.adaptation_max_change_per_period),
                "period_days": settings.adaptation_period_days,
            },
            "proposals": [_proposal_view(row) for row in proposals],
            "history": [_history_view(row) for row in history],
            "snapshot": snap.as_dict(),
            "config_version": settings.config_version,
            "identity_warnings": context_mod.identity_context_warnings(snap.identity),
            "context_limits": {
                "identity_budget_chars": context_mod.IDENTITY_CONTEXT_BUDGET_CHARS,
                "identity_item_chars": context_mod.IDENTITY_ITEM_MAX_CHARS,
                "identity_text_chars": context_mod.IDENTITY_TEXT_MAX_CHARS,
            },
            "profile": {
                "preferences": profile.preferences if profile else "",
                "voice_description": profile.voice_description if profile else "",
                "onboarding_completed": bool(profile.onboarding_completed) if profile else False,
            },
        }

    async def get_state(self) -> dict[str, Any]:
        config = await self.get_configuration()
        return {"current": config["affect"]["current"], "config": config["affect"]["config"]}

    # --- Протокол PersonaEngine ---------------------------------------------

    async def prepare_turn(self, context: ConversationContext) -> PersonaSnapshot:
        return await self._assemble_snapshot(
            decay_if_needed=True, user_message=context.user_message
        )

    async def finalize_turn(
        self, context: TurnContext, snapshot: PersonaSnapshot
    ) -> TurnExpression:
        """Один раз завершает ход: обновляет состояние, но не меняет выражение хода."""
        await self._ready()
        settings = await self._repository.get_settings()
        if not settings.affect_enabled:
            return TurnExpression(**snapshot.expression_context)
        try:
            state = await self._repository.get_affect()
            current = affect_mod.affect_dict(state)
            deltas, confidence = affect_mod.classify_turn(
                context.user_message, context.assistant_text
            )
            updated, applied = affect_mod.bounded_update(
                current, deltas, settings, confidence=confidence
            )
            if any(
                abs(applied[key]) >= float(settings.affect_min_delta)
                for key in affect_mod.AFFECT_KEYS
            ):
                await self._repository.set_affect(updated)
                await self._repository.add_state_event(
                    applied,
                    source=f"turn:{context.session_id}",
                    reason="Изменение по завершённому ходу",
                    confidence=confidence,
                )
                self._bus.publish("persona.state.updated", {"affective_state": updated})
        except Exception:
            logger.warning("Не удалось обновить эмоциональное состояние", exc_info=True)
        return TurnExpression(**snapshot.expression_context)

    async def observe_turn(self, observation: TurnObservation) -> None:
        """Фоновое наблюдение: дедупликация, поиск закономерностей, предложения."""
        await self._ready()
        try:
            raw = adaptation.extract_observations(observation)
            await adaptation.record_observations(self._repository, raw)
            settings = await self._repository.get_settings()
            proposals = await adaptation.detect_proposals(self._repository, settings)
            for proposal in proposals:
                self._bus.publish(
                    "persona.proposal.created",
                    {"id": str(proposal["id"]), "trait": proposal["trait"]},
                )
        except Exception:
            logger.warning("Не удалось обработать наблюдение Persona Engine", exc_info=True)

    async def build_initiative_hint(
        self,
        *,
        snapshot: PersonaSnapshot,
        session_id: uuid.UUID,
        user_message: str,
        memory_items: list[dict[str, Any]] | None = None,
    ) -> str:
        """Оценивает инициативу для текущего хода; возвращает hint для LLM или пустую строку."""
        await self._ready()
        settings = await self._repository.get_settings()
        plan = await initiative_mod.plan_initiative(
            self._repository,
            settings,
            session_id=session_id,
            user_message=user_message,
            memory_items=memory_items or [],
            effective_traits=snapshot.personality.get("effective_traits", {}),
        )
        if not plan.decision.allowed:
            return ""
        self._bus.publish(
            "persona.initiative.updated", {"category": plan.decision.category, "status": "offered"}
        )
        return plan.hint

    async def get_current_state(self) -> PersonaState:
        config = await self.get_configuration()
        return PersonaState(
            identity=config["identity"],
            traits=config["traits"],
            affect=config["affect"]["current"],
            initiative=config["initiative"],
            config_version=config["config_version"],
        )

    async def evaluate_initiative(
        self, category: str, *, signature: str = "", active_conversation: bool = True
    ) -> initiative_mod.InitiativeDecision:
        await self._ready()
        settings = await self._repository.get_settings()
        decision = await initiative_mod.evaluate_initiative(
            self._repository,
            settings,
            category,
            signature=signature,
            active_conversation=active_conversation,
        )
        if decision.allowed:
            self._bus.publish("persona.initiative.updated", {"category": category})
        return decision

    # --- Управление Identity и чертами --------------------------------------

    async def update_identity(self, payload: IdentityPatch) -> dict[str, Any]:
        await self._ready()
        before = await identity_mod.load_identity(self._repository, self._profiles)
        values = payload.model_dump(exclude_unset=True)
        try:
            after = await identity_mod.save_identity_fields(
                self._repository, self._profiles, values
            )
        except ValueError as exc:
            from companion.memory.errors import MemoryValidationError

            raise MemoryValidationError(str(exc)) from exc
        await self._repository.add_history(
            entity="identity",
            action="updated",
            source="user",
            reason="Редактирование идентичности пользователем",
            before=before,
            after=after,
        )
        await self._repository.update_settings({})
        self._bus.publish("persona.state.updated", {"identity": after})
        return after

    async def sync_from_profile(self) -> None:
        """Профиль обновлён через PUT /profile: инвалидируем версию снимка."""
        if not self._initialized:
            return
        await self._repository.update_settings({})
        self._bus.publish("persona.state.updated", {})

    async def list_traits(self) -> list[dict[str, Any]]:
        await self._ready()
        return [traits_mod.trait_view(row) for row in await self._repository.list_traits()]

    async def update_trait(self, trait: str, payload: TraitPatch) -> dict[str, Any]:
        await self._ready()
        row = await self._repository.get_trait(trait)
        if row is None:
            from companion.memory.errors import MemoryNotFoundError

            raise MemoryNotFoundError("Черта не найдена.")
        before = traits_mod.trait_view(row)
        values = payload.model_dump(exclude_unset=True)
        if "baseline" in values and values["baseline"] is not None:
            values["baseline"] = traits_mod.clamp(values["baseline"])
        updated = await self._repository.update_trait(trait, values)
        assert updated is not None
        after = traits_mod.trait_view(updated)
        await self._repository.add_history(
            entity="trait",
            action="updated",
            source="user",
            reason="Изменение базового значения или блокировки адаптации",
            before=before,
            after=after,
        )
        await self._repository.update_settings({})
        self._bus.publish("persona.traits.updated", {"trait": trait})
        return after

    async def reset_trait_adjustment(self, trait: str) -> dict[str, Any]:
        return await self._reset_trait(trait)

    async def _reset_trait(self, trait: str) -> dict[str, Any]:
        await self._ready()
        row = await self._repository.get_trait(trait)
        if row is None:
            from companion.memory.errors import MemoryNotFoundError

            raise MemoryNotFoundError("Черта не найдена.")
        before = traits_mod.trait_view(row)
        updated = await self._repository.update_trait(trait, {"learned_adjustment": 0.0})
        assert updated is not None
        after = traits_mod.trait_view(updated)
        await self._repository.add_history(
            entity="trait",
            action="reset_adjustment",
            source="user",
            reason="Сброс приобретённого изменения",
            before=before,
            after=after,
        )
        await self._repository.update_settings({})
        self._bus.publish("persona.traits.updated", {"trait": trait})
        return after

    async def restore_trait_baseline(self, trait: str) -> dict[str, Any]:
        await self._ready()
        row = await self._repository.get_trait(trait)
        if row is None:
            from companion.memory.errors import MemoryNotFoundError

            raise MemoryNotFoundError("Черта не найдена.")
        before = traits_mod.trait_view(row)
        updated = await self._repository.update_trait(
            trait,
            {"baseline": row.initial_baseline, "learned_adjustment": 0.0},
        )
        assert updated is not None
        after = traits_mod.trait_view(updated)
        await self._repository.add_history(
            entity="trait",
            action="restore_baseline",
            source="user",
            reason="Возврат к исходному значению",
            before=before,
            after=after,
        )
        await self._repository.update_settings({})
        self._bus.publish("persona.traits.updated", {"trait": trait})
        return after

    async def reset_all_adjustments(self) -> int:
        await self._ready()
        count = 0
        for row in await self._repository.list_traits():
            if abs(row.learned_adjustment) > 1e-6:
                await self._repository.update_trait(row.trait, {"learned_adjustment": 0.0})
                count += 1
        if count:
            await self._repository.add_history(
                entity="traits",
                action="reset_adjustments",
                source="user",
                reason="Сброс всех приобретённых изменений",
                after={"count": count},
            )
            await self._repository.update_settings({})
            self._bus.publish("persona.traits.updated", {"reset_count": count})
        return count

    # --- Emotional system & Initiative --------------------------------------

    async def update_affect_config(self, payload: AffectConfigPatch) -> dict[str, Any]:
        await self._ready()
        before = (await self.get_state())["config"]
        values = payload.model_dump(exclude_unset=True)
        if "baseline" in values and values["baseline"] is not None:
            values["affect_baseline_json"] = values.pop("baseline").as_dict()
        key_map = {
            "enabled": "affect_enabled",
            "decay_rate": "affect_decay_rate",
            "transition_limit": "affect_transition_limit",
            "min_delta": "affect_min_delta",
        }
        mapped = {key_map.get(key, key): value for key, value in values.items()}
        await self._repository.update_settings(mapped)
        after = (await self.get_state())["config"]
        await self._repository.add_history(
            entity="affect_config",
            action="updated",
            source="user",
            reason="Настройка эмоциональной системы",
            before=before,
            after=after,
        )
        self._bus.publish("persona.state.updated", {"config": after})
        return after

    async def reset_affect(self) -> dict[str, Any]:
        await self._ready()
        settings = await self._repository.get_settings()
        baseline = dict(settings.affect_baseline_json or {})
        updated = await self._repository.set_affect(baseline)
        self._bus.publish(
            "persona.state.updated", {"affective_state": affect_mod.affect_dict(updated)}
        )
        return affect_mod.affect_dict(updated)

    async def get_initiative(self) -> dict[str, Any]:
        config = await self.get_configuration()
        return config["initiative"]

    async def update_initiative(self, payload: InitiativePatch) -> dict[str, Any]:
        await self._ready()
        before = await self.get_initiative()
        values = payload.model_dump(exclude_unset=True)
        mapped: dict[str, Any] = {}
        for key, value in values.items():
            if value is None:
                continue
            if key == "categories":
                mapped["initiative_categories_json"] = (
                    value if isinstance(value, dict) else value.model_dump()
                )
            else:
                mapped[f"initiative_{key}"] = value
        await self._repository.update_settings(mapped)
        after = await self.get_initiative()
        await self._repository.add_history(
            entity="initiative",
            action="updated",
            source="user",
            reason="Настройка инициативности",
            before=before,
            after=after,
        )
        self._bus.publish("persona.initiative.updated", after)
        return after

    async def update_adaptation_config(self, payload: AdaptationConfigPatch) -> dict[str, Any]:
        await self._ready()
        before = (await self.get_configuration())["adaptation"]
        values = payload.model_dump(exclude_unset=True)
        mapped = {f"adaptation_{key}": value for key, value in values.items() if value is not None}
        await self._repository.update_settings(mapped)
        after = (await self.get_configuration())["adaptation"]
        await self._repository.add_history(
            entity="adaptation_config",
            action="updated",
            source="user",
            reason="Настройка адаптации личности",
            before=before,
            after=after,
        )
        self._bus.publish("persona.state.updated", {"adaptation": after})
        return after

    # --- Предложения и история ----------------------------------------------

    async def list_proposals(self) -> list[dict[str, Any]]:
        await self._ready()
        return [_proposal_view(row) for row in await self._repository.list_proposals()]

    async def accept_proposal(self, proposal_id: uuid.UUID) -> dict[str, Any]:
        await self._ready()
        settings = await self._repository.get_settings()
        changed = await adaptation.apply_proposal(self._repository, settings, proposal_id)
        if changed is None:
            from companion.memory.errors import MemoryNotFoundError

            raise MemoryNotFoundError("Предложение недоступно или заблокировано.")
        proposal = await self._repository.get_proposal(proposal_id)
        assert proposal is not None
        await self._repository.update_settings({})
        self._bus.publish(
            "persona.proposal.resolved",
            {"id": str(proposal.id), "status": proposal.status, "trait": proposal.trait},
        )
        self._bus.publish("persona.traits.updated", {"trait": proposal.trait})
        return _proposal_view(proposal)

    async def reject_proposal(self, proposal_id: uuid.UUID) -> dict[str, Any]:
        await self._ready()
        proposal = await self._repository.resolve_proposal(
            proposal_id, "rejected", note="Отклонено пользователем"
        )
        if proposal is None:
            from companion.memory.errors import MemoryNotFoundError

            raise MemoryNotFoundError("Предложение не найдено или уже обработано.")
        await self._repository.add_history(
            entity="proposal",
            action="rejected",
            source="user",
            reason=proposal.reason,
            after={"id": str(proposal.id), "trait": proposal.trait},
        )
        self._bus.publish(
            "persona.proposal.resolved",
            {"id": str(proposal.id), "status": proposal.status, "trait": proposal.trait},
        )
        return _proposal_view(proposal)

    async def history(self) -> list[dict[str, Any]]:
        await self._ready()
        return [_history_view(row) for row in await self._repository.list_history()]
