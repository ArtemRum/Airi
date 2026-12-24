"""Репозиторий состояния Setup Wizard: единственное место SQL к setup_state."""

from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from companion.db.models import utcnow
from companion.db.session import Database
from companion.setup.models import SETUP_SCHEMA_VERSION, SetupState


class SetupRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def get(self) -> SetupState | None:
        async with self._db.session() as session:
            return await session.get(SetupState, 1)

    async def save_draft(self, answers: dict[str, Any], step: int) -> SetupState:
        async with self._db.session() as session:
            obj = await self._ensure(session)
            obj.draft_json = answers
            obj.draft_step = step
            if obj.status in ("not_started", "skipped"):
                obj.status = "in_progress"
            obj.updated_at = utcnow()
            await session.flush()
            return obj

    async def clear_draft(self) -> SetupState:
        async with self._db.session() as session:
            obj = await self._ensure(session)
            obj.draft_json = None
            obj.draft_step = 0
            obj.updated_at = utcnow()
            await session.flush()
            return obj

    async def mark_skipped(self) -> SetupState:
        async with self._db.session() as session:
            obj = await self._ensure(session)
            obj.status = "skipped"
            obj.updated_at = utcnow()
            await session.flush()
            return obj

    async def save_in_session(
        self,
        session: AsyncSession,
        *,
        answers: dict[str, Any],
        preferences: dict[str, Any],
        signature: str,
        applied_at: datetime,
    ) -> SetupState:
        """Атомарная запись в рамках общей транзакции применения настроек."""
        obj = await self._ensure(session)
        obj.schema_version = SETUP_SCHEMA_VERSION
        obj.status = "completed"
        obj.draft_json = None
        obj.draft_step = 0
        obj.applied_json = {
            "answers": answers,
            "memory_preferences": preferences.get("memory", {}),
            "desired_capabilities": preferences.get("desired_capabilities", []),
            "autonomy_preferences": preferences.get("autonomy", {}),
            "free_description": preferences.get("free_description", ""),
        }
        obj.completion_signature = signature
        obj.applied_at = applied_at
        obj.updated_at = applied_at
        await session.flush()
        return obj

    async def _ensure(self, session: AsyncSession) -> SetupState:
        obj = await session.get(SetupState, 1)
        if obj is None:
            obj = SetupState(id=1, schema_version=SETUP_SCHEMA_VERSION, status="not_started")
            session.add(obj)
            await session.flush()
        return obj
