"""SetupService: статус, черновик, предпросмотр и атомарное применение опроса."""

import hashlib
import json
import logging
from datetime import UTC, datetime
from typing import Any

from companion.db.repositories import ProfileRepository
from companion.db.session import Database
from companion.persona.events import PersonaEventBus
from companion.persona.repository import PersonaRepository
from companion.persona.service import PersonaService
from companion.services.profile import DEFAULT_NAME, DEFAULT_VOICE_DESCRIPTION
from companion.setup.catalog import catalog_view
from companion.setup.mapping import SetupPlan, build_plan
from companion.setup.models import SETUP_SCHEMA_VERSION
from companion.setup.repository import SetupRepository
from companion.setup.schemas import (
    SetupAnswers,
    SetupApplyResponse,
    SetupPreviewResponse,
    SetupStatusResponse,
)

logger = logging.getLogger(__name__)


def _signature(answers: SetupAnswers) -> str:
    payload = json.dumps(answers.model_dump(mode="json"), sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()[:64]


def _suggest_answers(current: dict[str, Any], applied: dict[str, Any] | None) -> SetupAnswers:
    """Начальные значения для повторного прохождения на основе текущих настроек."""
    if applied and isinstance(applied.get("answers"), dict):
        try:
            return SetupAnswers.model_validate(applied["answers"])
        except Exception:
            logger.warning("Не удалось прочитать сохранённые ответы опроса", exc_info=True)

    identity = current.get("identity") or {}
    role = str(identity.get("role") or "")
    role_primary: str | None = None
    if "компаньон" in role.lower():
        role_primary = "close_companion"
    elif "помощник" in role.lower():
        role_primary = "smart_assistant"
    elif "творчеств" in role.lower():
        role_primary = "creative_partner"

    preferences = str(current.get("profile", {}).get("preferences") or "").lower()
    styles: list[str] = []
    if "подробнее" in preferences:
        styles.append("detailed")
    if "короче" in preferences:
        styles.append("brief")
    if "непринуждённо" in preferences:
        styles.append("casual")
    if "прямо" in preferences:
        styles.append("direct")
    if "мягкий" in preferences:
        styles.append("gentle")
    if "юмор" in preferences:
        styles.append("humorous")

    transition = float(current.get("affect", {}).get("config", {}).get("transition_limit", 0.25))
    emotion_style = (
        "restrained" if transition <= 0.18 else "expressive" if transition >= 0.35 else "natural"
    )
    initiative_level = (current.get("initiative") or {}).get("level")
    if initiative_level not in ("low", "balanced", "high"):
        initiative_level = None

    return SetupAnswers(
        role={"primary": role_primary} if role_primary else {},
        communication={"styles": styles},
        emotion={"style": emotion_style},
        initiative={"level": initiative_level} if initiative_level else {},
    )


class SetupService:
    def __init__(
        self,
        db: Database,
        persona_service: PersonaService,
        *,
        bus: PersonaEventBus | None = None,
    ) -> None:
        self._db = db
        self._persona = persona_service
        self._bus = bus or persona_service.bus
        self._setup_repo = SetupRepository(db)
        self._profiles = ProfileRepository(db)
        self._persona_repo = PersonaRepository(db)

    async def _current(self) -> dict[str, Any]:
        await self._persona.initialize()
        config = await self._persona.get_configuration()
        return {
            "identity": config.get("identity") or {},
            "traits": {row["trait"]: row for row in config.get("traits") or []},
            "affect": config.get("affect") or {},
            "initiative": config.get("initiative") or {},
            "profile": config.get("profile") or {},
            "config_version": int(config.get("config_version") or 1),
        }

    async def status(self) -> SetupStatusResponse:
        row = await self._setup_repo.get()
        current = await self._current()
        applied_raw = row.applied_json if row is not None else None
        answers = applied_raw.get("answers") if isinstance(applied_raw, dict) else None
        return SetupStatusResponse(
            status=row.status if row is not None else "not_started",  # type: ignore[arg-type]
            schema_version=SETUP_SCHEMA_VERSION,
            has_draft=bool(row and row.draft_json),
            draft_step=int(row.draft_step) if row is not None else 0,
            draft=SetupAnswers.model_validate(row.draft_json) if row and row.draft_json else None,
            applied=SetupAnswers.model_validate(answers) if answers else None,
            applied_at=row.applied_at if row is not None else None,
            updated_at=row.updated_at if row is not None else None,
            catalog=catalog_view(),
            suggested_answers=_suggest_answers(current, applied_raw),
        )

    async def save_draft(self, answers: SetupAnswers, step: int) -> SetupStatusResponse:
        await self._setup_repo.save_draft(answers.model_dump(mode="json"), step)
        return await self.status()

    async def clear_draft(self) -> SetupStatusResponse:
        await self._setup_repo.clear_draft()
        return await self.status()

    async def skip(self) -> SetupStatusResponse:
        await self._setup_repo.mark_skipped()
        return await self.status()

    def _preview_from_plan(self, plan: SetupPlan) -> SetupPreviewResponse:
        return SetupPreviewResponse(
            schema_version=SETUP_SCHEMA_VERSION,
            intro=plan.intro,
            sections=plan.sections,
            changes=plan.changes,
            capabilities=plan.desired_capabilities,
            limitations=plan.limitations,
            warnings=plan.warnings,
        )

    async def preview(self, answers: SetupAnswers) -> SetupPreviewResponse:
        current = await self._current()
        return self._preview_from_plan(build_plan(answers, current))

    async def apply(self, answers: SetupAnswers) -> SetupApplyResponse:
        await self._persona.initialize()
        signature = _signature(answers)
        row = await self._setup_repo.get()
        if row is not None and row.status == "completed" and row.completion_signature == signature:
            current = await self._current()
            return SetupApplyResponse(
                status="completed",
                schema_version=SETUP_SCHEMA_VERSION,
                applied_at=row.applied_at or datetime.now(UTC).replace(tzinfo=None),
                config_version=current["config_version"],
                idempotent=True,
                preview=self._preview_from_plan(build_plan(answers, current)),
            )

        current = await self._current()
        plan = build_plan(answers, current)
        applied_at = datetime.now(UTC).replace(tzinfo=None)
        profile_values = dict(plan.profile_values)
        # Если профиля ещё нет, создаём его с безопасными значениями по умолчанию,
        # чтобы первое применение не стёрло описание голоса и имя.
        if await self._profiles.get() is None:
            profile_values.setdefault("name", DEFAULT_NAME)
            profile_values.setdefault("voice_description", DEFAULT_VOICE_DESCRIPTION)
            profile_values.setdefault("onboarding_completed", False)

        # Одна транзакция SQLite на все таблицы: profile, persona_*, setup_state.
        async with self._db.session() as session:
            if profile_values:
                await self._profiles.save_in_session(session, profile_values)
            identity_values: dict[str, Any] = {}
            if "role" in plan.identity_values:
                identity_values["role"] = plan.identity_values["role"]
            if "boundaries" in plan.identity_values:
                identity_values["boundaries_json"] = plan.identity_values["boundaries"]
            config_version = await self._persona_repo.apply_setup(
                session,
                identity_values=identity_values,
                trait_baselines=plan.trait_baselines,
                settings_values=plan.settings_values,
                observations=plan.personalization_observations,
                reason="Применение настроек Airi Setup Wizard",
            )
            await self._setup_repo.save_in_session(
                session,
                answers=answers.model_dump(mode="json"),
                preferences={
                    "memory": plan.memory_preferences,
                    "desired_capabilities": plan.desired_capabilities,
                    "autonomy": plan.autonomy_preferences,
                    "free_description": plan.changes.get("free_description", ""),
                },
                signature=signature,
                applied_at=applied_at,
            )

        self._bus.publish("persona.state.updated", {"source": "setup_wizard"})
        self._bus.publish("persona.initiative.updated", {"source": "setup_wizard"})
        return SetupApplyResponse(
            status="completed",
            schema_version=SETUP_SCHEMA_VERSION,
            applied_at=applied_at,
            config_version=config_version,
            idempotent=False,
            preview=self._preview_from_plan(plan),
        )
