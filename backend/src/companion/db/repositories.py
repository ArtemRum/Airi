"""Слой доступа к данным. HTTP-обработчики не работают с SQLAlchemy напрямую."""

import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from companion.db.models import DEFAULT_TITLE, Message, Profile, Session, utcnow
from companion.db.session import Database


class SessionRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def list_all(self) -> list[Session]:
        async with self._db.session() as session:
            result = await session.execute(select(Session).order_by(Session.updated_at.desc()))
            return list(result.scalars().all())

    async def get(self, session_id: uuid.UUID) -> Session | None:
        async with self._db.session() as session:
            return await session.get(Session, session_id)

    async def create(self, title: str | None = None) -> Session:
        async with self._db.session() as session:
            obj = Session(title=title or DEFAULT_TITLE)
            session.add(obj)
            await session.flush()
            return obj

    async def delete(self, session_id: uuid.UUID) -> bool:
        async with self._db.session() as session:
            obj = await session.get(Session, session_id)
            if obj is None:
                return False
            await session.execute(delete(Message).where(Message.session_id == session_id))
            await session.delete(obj)
            return True

    async def touch(self, session_id: uuid.UUID) -> None:
        async with self._db.session() as session:
            obj = await session.get(Session, session_id)
            if obj is not None:
                obj.updated_at = utcnow()

    async def set_title_if_default(self, session_id: uuid.UUID, text: str) -> None:
        """Первое сообщение пользователя становится названием разговора."""
        title = " ".join(text.split())[:60]
        if not title:
            return
        async with self._db.session() as session:
            obj = await session.get(Session, session_id)
            if obj is not None and obj.title == DEFAULT_TITLE:
                obj.title = title


class MessageRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def add(
        self,
        session_id: uuid.UUID,
        role: str,
        content: str,
        *,
        status: str = "completed",
        model: str | None = None,
    ) -> Message:
        async with self._db.session() as session:
            obj = Message(
                session_id=session_id,
                role=role,
                content=content,
                status=status,
                model=model,
            )
            session.add(obj)
            await session.flush()
            return obj

    async def list_for_session(self, session_id: uuid.UUID) -> list[Message]:
        async with self._db.session() as session:
            result = await session.execute(
                select(Message)
                .where(Message.session_id == session_id)
                .order_by(Message.created_at.asc())
            )
            return list(result.scalars().all())

    async def recent_for_context(self, session_id: uuid.UUID, limit: int) -> list[Message]:
        """Последние N сообщений в хронологическом порядке."""
        async with self._db.session() as session:
            result = await session.execute(
                select(Message)
                .where(Message.session_id == session_id)
                .order_by(Message.created_at.desc())
                .limit(limit)
            )
            return list(reversed(result.scalars().all()))

    async def complete(self, message_id: uuid.UUID, content: str, model: str) -> None:
        async with self._db.session() as session:
            obj = await session.get(Message, message_id)
            if obj is not None:
                obj.content = content
                obj.status = "completed"
                obj.model = model

    async def fail(self, message_id: uuid.UUID, content: str = "") -> None:
        async with self._db.session() as session:
            obj = await session.get(Message, message_id)
            if obj is not None:
                obj.content = content
                obj.status = "failed"

    async def set_status(
        self,
        message_id: uuid.UUID,
        status: str,
        content: str | None = None,
    ) -> None:
        """Универсальное обновление статуса (нужно для interrupted)."""
        async with self._db.session() as session:
            obj = await session.get(Message, message_id)
            if obj is not None:
                obj.status = status
                if content is not None:
                    obj.content = content

    async def fail_stale_pending(self) -> None:
        """Ответы, оставшиеся pending после аварийного завершения процесса."""
        async with self._db.session() as session:
            await session.execute(
                update(Message).where(Message.status == "pending").values(status="failed")
            )

    async def count_for_session(self, session_id: uuid.UUID) -> int:
        async with self._db.session() as session:
            result = await session.execute(
                select(func.count(Message.id)).where(Message.session_id == session_id)
            )
            return int(result.scalar_one())


class ProfileRepository:
    """Профиль всегда один; строка создаётся при первом обращении."""

    def __init__(self, db: Database) -> None:
        self._db = db

    async def get(self) -> Profile | None:
        async with self._db.session() as session:
            return await session.get(Profile, 1)

    async def save(self, values: dict[str, object]) -> Profile:
        async with self._db.session() as session:
            obj = await self.save_in_session(session, values)
            return obj

    async def save_in_session(
        self, session: AsyncSession, values: dict[str, object]
    ) -> Profile:
        """Запись профиля в рамках внешней транзакции (например, Setup Wizard)."""
        obj = await session.get(Profile, 1)
        if obj is None:
            obj = Profile(id=1)
            session.add(obj)
        for key, value in values.items():
            setattr(obj, key, value)
        obj.updated_at = utcnow()
        await session.flush()
        return obj
