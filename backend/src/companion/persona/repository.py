"""Репозиторий Persona Engine: единственное место SQL к таблицам persona_*."""

import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from companion.db.models import utcnow
from companion.db.session import Database
from companion.persona.models import (
    PersonaAffectiveState,
    PersonaHistory,
    PersonaIdentity,
    PersonaInitiativeEvent,
    PersonaObservation,
    PersonaProposal,
    PersonaSettings,
    PersonaStateEvent,
    PersonaTrait,
)
from companion.persona.policies import (
    CONFIG_VERSION,
    DEFAULT_AFFECT_BASELINE,
    DEFAULT_BASELINES,
    DEFAULT_DECAY_RATE,
    DEFAULT_IDENTITY_BOUNDARIES,
    DEFAULT_IDENTITY_PRINCIPLES,
    DEFAULT_IDENTITY_QUIRKS,
    DEFAULT_IDENTITY_ROLE,
    DEFAULT_IDENTITY_VALUES,
    DEFAULT_INITIATIVE_CATEGORIES,
    DEFAULT_MAX_PER_HOUR,
    DEFAULT_MIN_DELTA,
    DEFAULT_TRANSITION_LIMIT,
    HISTORY_LIMIT,
)


class PersonaRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def ensure_initialized(self) -> None:
        """Безопасное initial seeding: существующие данные не перезаписываются."""
        async with self._db.session() as session:
            if await session.get(PersonaIdentity, 1) is None:
                session.add(
                    PersonaIdentity(
                        id=1,
                        role=DEFAULT_IDENTITY_ROLE,
                        values_json=list(DEFAULT_IDENTITY_VALUES),
                        principles_json=list(DEFAULT_IDENTITY_PRINCIPLES),
                        boundaries_json=list(DEFAULT_IDENTITY_BOUNDARIES),
                        quirks_json=list(DEFAULT_IDENTITY_QUIRKS),
                        self_concept="",
                    )
                )
            if await session.get(PersonaSettings, 1) is None:
                session.add(
                    PersonaSettings(
                        id=1,
                        config_version=CONFIG_VERSION,
                        affect_enabled=True,
                        affect_decay_rate=DEFAULT_DECAY_RATE,
                        affect_transition_limit=DEFAULT_TRANSITION_LIMIT,
                        affect_min_delta=DEFAULT_MIN_DELTA,
                        affect_baseline_json=dict(DEFAULT_AFFECT_BASELINE),
                        adaptation_enabled=True,
                        adaptation_mode="manual",
                        initiative_level="balanced",
                        initiative_cooldown_seconds=600,
                        initiative_max_per_hour=DEFAULT_MAX_PER_HOUR,
                        initiative_paused=False,
                        initiative_categories_json=dict(DEFAULT_INITIATIVE_CATEGORIES),
                    )
                )
            if await session.get(PersonaAffectiveState, 1) is None:
                session.add(PersonaAffectiveState(id=1, **dict(DEFAULT_AFFECT_BASELINE)))
            for name, baseline in DEFAULT_BASELINES.items():
                if await session.get(PersonaTrait, name) is None:
                    session.add(
                        PersonaTrait(
                            trait=name,
                            baseline=baseline,
                            initial_baseline=baseline,
                            learned_adjustment=0.0,
                            locked=False,
                        )
                    )

    # --- Singleton rows ----------------------------------------------------

    async def get_settings(self) -> PersonaSettings:
        async with self._db.session() as session:
            obj = await session.get(PersonaSettings, 1)
            assert obj is not None, "PersonaSettings не инициализирована"
            return obj

    async def update_settings(self, values: dict[str, Any]) -> PersonaSettings:
        async with self._db.session() as session:
            obj = await session.get(PersonaSettings, 1)
            assert obj is not None
            for key, value in values.items():
                setattr(obj, key, value)
            obj.config_version += 1
            obj.updated_at = utcnow()
        return await self.get_settings()

    async def get_identity(self) -> PersonaIdentity:
        async with self._db.session() as session:
            obj = await session.get(PersonaIdentity, 1)
            assert obj is not None, "PersonaIdentity не инициализирована"
            return obj

    async def update_identity(self, values: dict[str, Any]) -> PersonaIdentity:
        async with self._db.session() as session:
            obj = await session.get(PersonaIdentity, 1)
            assert obj is not None
            for key, value in values.items():
                setattr(obj, key, value)
            obj.updated_at = utcnow()
        return await self.get_identity()

    # --- Traits -------------------------------------------------------------

    async def list_traits(self) -> list[PersonaTrait]:
        async with self._db.session() as session:
            rows = await session.scalars(select(PersonaTrait).order_by(PersonaTrait.trait))
            return list(rows.all())

    async def get_trait(self, trait: str) -> PersonaTrait | None:
        async with self._db.session() as session:
            return await session.get(PersonaTrait, trait)

    async def update_trait(self, trait: str, values: dict[str, Any]) -> PersonaTrait | None:
        async with self._db.session() as session:
            obj = await session.get(PersonaTrait, trait)
            if obj is None:
                return None
            for key, value in values.items():
                setattr(obj, key, value)
            obj.updated_at = utcnow()
        return await self.get_trait(trait)

    # --- Affective state ----------------------------------------------------

    async def get_affect(self) -> PersonaAffectiveState:
        async with self._db.session() as session:
            obj = await session.get(PersonaAffectiveState, 1)
            assert obj is not None, "PersonaAffectiveState не инициализирована"
            return obj

    async def set_affect(self, values: dict[str, float]) -> PersonaAffectiveState:
        async with self._db.session() as session:
            obj = await session.get(PersonaAffectiveState, 1)
            assert obj is not None
            for key, value in values.items():
                setattr(obj, key, value)
            obj.updated_at = utcnow()
        return await self.get_affect()

    async def add_state_event(
        self,
        deltas: dict[str, float],
        *,
        source: str,
        reason: str,
        confidence: float,
    ) -> None:
        async with self._db.session() as session:
            session.add(
                PersonaStateEvent(
                    deltas_json=deltas,
                    source=source,
                    reason=reason,
                    confidence=confidence,
                )
            )

    # --- Observations & proposals -------------------------------------------

    async def add_observation(
        self,
        *,
        signature: str,
        kind: str,
        source: str,
        payload: dict[str, Any],
        confidence: float,
    ) -> bool:
        """Возвращает False, если такое наблюдение уже учитывалось."""
        async with self._db.session() as session:
            exists = await session.scalar(
                select(PersonaObservation.id).where(PersonaObservation.signature == signature)
            )
            if exists is not None:
                return False
            session.add(
                PersonaObservation(
                    signature=signature,
                    kind=kind,
                    source=source,
                    payload_json=payload,
                    confidence=confidence,
                )
            )
        return True

    async def list_observations(
        self, *, kind: str | None = None, since: datetime | None = None, limit: int = 200
    ) -> list[PersonaObservation]:
        async with self._db.session() as session:
            stmt = select(PersonaObservation)
            if kind is not None:
                stmt = stmt.where(PersonaObservation.kind == kind)
            if since is not None:
                stmt = stmt.where(PersonaObservation.created_at >= since)
            rows = await session.scalars(stmt.order_by(PersonaObservation.created_at).limit(limit))
            return list(rows.all())

    async def add_proposal(
        self,
        *,
        observation_signature: str,
        trait: str,
        delta: float,
        reason: str,
        sources: list[str],
        confidence: float,
        status: str,
    ) -> PersonaProposal | None:
        async with self._db.session() as session:
            exists = await session.scalar(
                select(PersonaProposal.id).where(
                    PersonaProposal.observation_signature == observation_signature
                )
            )
            if exists is not None:
                return None
            obj = PersonaProposal(
                observation_signature=observation_signature,
                trait=trait,
                delta=delta,
                reason=reason,
                sources_json=sources,
                confidence=confidence,
                status=status,
            )
            session.add(obj)
            await session.flush()
            proposal_id = obj.id
        return await self.get_proposal(proposal_id)

    async def get_proposal(self, proposal_id: uuid.UUID) -> PersonaProposal | None:
        async with self._db.session() as session:
            return await session.get(PersonaProposal, proposal_id)

    async def list_proposals(
        self, *, status: str | None = None, limit: int = 100
    ) -> list[PersonaProposal]:
        async with self._db.session() as session:
            stmt = select(PersonaProposal)
            if status is not None:
                stmt = stmt.where(PersonaProposal.status == status)
            rows = await session.scalars(
                stmt.order_by(PersonaProposal.created_at.desc()).limit(limit)
            )
            return list(rows.all())

    async def resolve_proposal(
        self, proposal_id: uuid.UUID, status: str, *, note: str = ""
    ) -> PersonaProposal | None:
        async with self._db.session() as session:
            obj = await session.get(PersonaProposal, proposal_id)
            if obj is None or obj.status != "pending":
                return None
            obj.status = status
            obj.decision_note = note
            obj.resolved_at = utcnow()
        return await self.get_proposal(proposal_id)

    # --- History & initiative -----------------------------------------------

    async def add_history(
        self,
        *,
        entity: str,
        action: str,
        source: str = "user",
        reason: str = "",
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
    ) -> None:
        async with self._db.session() as session:
            session.add(
                PersonaHistory(
                    entity=entity,
                    action=action,
                    source=source,
                    reason=reason,
                    before_json=before or {},
                    after_json=after or {},
                )
            )
            # Ограничиваем объём истории технических изменений.
            total = await session.scalar(select(func.count(PersonaHistory.id)))
            if total and total > HISTORY_LIMIT:
                old_ids = await session.scalars(
                    select(PersonaHistory.id)
                    .order_by(PersonaHistory.created_at)
                    .limit(total - HISTORY_LIMIT)
                )
                for row_id in old_ids.all():
                    old = await session.get(PersonaHistory, row_id)
                    if old is not None:
                        await session.delete(old)

    async def list_history(self, limit: int = 100) -> list[PersonaHistory]:
        async with self._db.session() as session:
            rows = await session.scalars(
                select(PersonaHistory).order_by(PersonaHistory.created_at.desc()).limit(limit)
            )
            return list(rows.all())

    async def applied_adjustment_within(self, days: int) -> float:
        since = utcnow() - timedelta(days=days)
        async with self._db.session() as session:
            rows = await session.scalars(
                select(PersonaHistory).where(
                    PersonaHistory.entity == "adaptation",
                    PersonaHistory.action == "applied",
                    PersonaHistory.created_at >= since,
                )
            )
            return sum(abs(float(row.after_json.get("delta", 0.0))) for row in rows.all())

    async def add_initiative_event(self, *, category: str, status: str, signature: str) -> None:
        async with self._db.session() as session:
            session.add(
                PersonaInitiativeEvent(category=category, status=status, signature=signature)
            )

    async def recent_initiative_events(
        self, *, since: datetime, category: str | None = None
    ) -> list[PersonaInitiativeEvent]:
        async with self._db.session() as session:
            stmt = select(PersonaInitiativeEvent).where(
                PersonaInitiativeEvent.created_at >= since,
                PersonaInitiativeEvent.status == "offered",
            )
            if category is not None:
                stmt = stmt.where(PersonaInitiativeEvent.category == category)
            rows = await session.scalars(stmt.order_by(PersonaInitiativeEvent.created_at.desc()))
            return list(rows.all())

    async def has_initiative_signature(self, signature: str) -> bool:
        async with self._db.session() as session:
            exists = await session.scalar(
                select(PersonaInitiativeEvent.id).where(
                    PersonaInitiativeEvent.signature == signature
                )
            )
            return exists is not None

    async def apply_setup(
        self,
        session: AsyncSession,
        *,
        identity_values: dict[str, Any],
        trait_baselines: dict[str, float],
        settings_values: dict[str, Any],
        observations: list[dict[str, Any]],
        reason: str,
    ) -> int:
        """Атомарно применяет базовую конфигурацию Setup Wizard в одной транзакции.

        Обновляет только role/boundaries Identity, baseline черт и параметры
        аффекта/инициативы. `learned_adjustment`, `initial_baseline`, `locked`,
        две текущие оси аффекта, ценности и принципы не затрагиваются.
        """
        identity = await session.get(PersonaIdentity, 1)
        settings = await session.get(PersonaSettings, 1)
        assert identity is not None and settings is not None, "Persona не инициализирована"

        before: dict[str, Any] = {
            "identity": {
                "role": identity.role,
                "boundaries": list(identity.boundaries_json or []),
            },
            "trait_baselines": {
                row.trait: float(row.baseline)
                for row in (await session.scalars(select(PersonaTrait))).all()
            },
            "affect_config": {
                "decay_rate": float(settings.affect_decay_rate),
                "transition_limit": float(settings.affect_transition_limit),
            },
            "initiative": {
                "level": settings.initiative_level,
                "cooldown_seconds": settings.initiative_cooldown_seconds,
                "max_per_hour": settings.initiative_max_per_hour,
                "paused": bool(settings.initiative_paused),
                "categories": dict(settings.initiative_categories_json or {}),
            },
        }

        for key in ("role", "boundaries_json"):
            if key in identity_values:
                setattr(identity, key, identity_values[key])
        identity.updated_at = utcnow()

        for trait, baseline in trait_baselines.items():
            row = await session.get(PersonaTrait, trait)
            if row is not None:
                row.baseline = baseline
                row.updated_at = utcnow()

        for key, value in settings_values.items():
            setattr(settings, key, value)
        settings.config_version += 1
        settings.updated_at = utcnow()

        existing_signatures = set(
            (
                await session.scalars(
                    select(PersonaObservation.signature).where(
                        PersonaObservation.source == "setup_wizard:v1"
                    )
                )
            ).all()
        )
        for obs in observations:
            if obs["signature"] in existing_signatures:
                continue
            session.add(
                PersonaObservation(
                    signature=obs["signature"],
                    kind=obs["kind"],
                    source=obs["source"],
                    payload_json=obs["payload"],
                    confidence=obs["confidence"],
                )
            )
            existing_signatures.add(obs["signature"])

        session.add(
            PersonaHistory(
                entity="setup",
                action="applied",
                source="setup_wizard",
                reason=reason,
                before_json=before,
                after_json={
                    "identity": {
                        "role": identity.role,
                        "boundaries": list(identity.boundaries_json or []),
                    },
                    "trait_baselines": trait_baselines,
                    "settings": settings_values,
                    "config_version": settings.config_version,
                },
            )
        )
        await session.flush()
        total = await session.scalar(select(func.count(PersonaHistory.id)))
        if total and total > HISTORY_LIMIT:
            old_ids = (
                await session.scalars(
                    select(PersonaHistory.id)
                    .order_by(PersonaHistory.created_at)
                    .limit(total - HISTORY_LIMIT)
                )
            ).all()
            for row_id in old_ids:
                old = await session.get(PersonaHistory, row_id)
                if old is not None:
                    await session.delete(old)
        return int(settings.config_version)
