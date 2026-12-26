"""Репозиторий памяти: единственное место SQL-запросов к таблицам memory_*."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError

from companion.db.models import utcnow
from companion.db.session import Database
from companion.memory.errors import (
    MemoryDuplicateError,
    MemoryNotFoundError,
    MemoryRelationError,
    MemoryTargetNotFoundError,
)
from companion.memory.models import (
    MemoryItem,
    MemoryRelation,
    MemorySource,
)

# Поля, которые разрешено менять через сервис/API.
UPDATABLE_FIELDS = (
    "kind",
    "content",
    "title",
    "summary",
    "importance",
    "confidence",
    "status",
    "occurred_at",
    "expires_at",
    "session_id",
    "metadata_json",
)


class MemoryRepository:
    def __init__(self, db: Database) -> None:
        self._db = db

    async def create(
        self,
        values: dict[str, Any],
        sources: Sequence[dict[str, Any]],
        dedup_key: str | None,
    ) -> MemoryItem:
        item_id = uuid.uuid4()
        try:
            async with self._db.session() as session:
                obj = MemoryItem(id=item_id, dedup_key=dedup_key, **values)
                session.add(obj)
                await session.flush()
                for source in sources:
                    session.add(MemorySource(memory_item_id=item_id, **source))
        except IntegrityError as exc:
            raise MemoryDuplicateError("Такое воспоминание уже сохранено.") from exc
        # Повторное чтение гарантирует консистентное состояние после commit.
        created = await self.get(item_id)
        assert created is not None
        return created

    async def get(self, item_id: uuid.UUID) -> MemoryItem | None:
        async with self._db.session() as session:
            return await session.get(MemoryItem, item_id)

    async def list(
        self,
        *,
        kinds: Sequence[str] | None = None,
        status: str | None = None,
        session_id: uuid.UUID | None = None,
        min_importance: float | None = None,
        max_importance: float | None = None,
        query: str | None = None,
        include_expired: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MemoryItem]:
        async with self._db.session() as session:
            stmt = select(MemoryItem)
            if kinds:
                stmt = stmt.where(MemoryItem.kind.in_(list(kinds)))
            if status is not None:
                stmt = stmt.where(MemoryItem.status == status)
            if session_id is not None:
                stmt = stmt.where(MemoryItem.session_id == session_id)
            if min_importance is not None:
                stmt = stmt.where(MemoryItem.importance >= min_importance)
            if max_importance is not None:
                stmt = stmt.where(MemoryItem.importance <= max_importance)
            if not include_expired:
                now = utcnow()
                stmt = stmt.where(
                    or_(
                        MemoryItem.expires_at.is_(None),
                        MemoryItem.expires_at > now,
                    )
                )
            if query and query.strip():
                pattern = f"%{query.strip()}%"
                stmt = stmt.where(
                    or_(
                        MemoryItem.content.like(pattern),
                        MemoryItem.title.like(pattern),
                        MemoryItem.summary.like(pattern),
                    )
                )
            stmt = (
                stmt.order_by(MemoryItem.updated_at.desc(), MemoryItem.created_at.desc())
                .limit(limit)
                .offset(offset)
            )
            result = await session.execute(stmt)
            return list(result.scalars().all())

    async def candidates(
        self, session_id: uuid.UUID | None, limit: int | None = None
    ) -> list[MemoryItem]:
        """Активные неистёкшие кандидаты для поиска, включая прошлые сессии.

        ``session_id`` сохранён в сигнатуре для совместимости вызовов. Память
        локальная и однопользовательская: факты, извлечённые в предыдущем разговоре,
        должны быть доступны в новом. Без ``limit`` возвращаются все активные записи,
        чтобы старые важные факты не выпадали из поиска; ранжирование
        (FTS5 + embeddings + RRF) решает, какие из них попадут в prompt.
        """
        async with self._db.session() as session:
            now = utcnow()
            stmt = select(MemoryItem).where(MemoryItem.status == "active")
            stmt = stmt.where(
                or_(
                    MemoryItem.expires_at.is_(None),
                    MemoryItem.expires_at > now,
                )
            ).order_by(MemoryItem.updated_at.desc())
            if limit is not None:
                stmt = stmt.limit(limit)
            result = await session.execute(stmt)
            return list(result.scalars().all())

    async def active_by_ids(self, item_ids: set[str]) -> list[MemoryItem]:
        """Найденные поиском записи и вся Core Memory, независимо от давности."""
        ids = [uuid.UUID(item_id) for item_id in item_ids]
        async with self._db.session() as session:
            stmt = select(MemoryItem).where(
                MemoryItem.status == "active",
                or_(MemoryItem.expires_at.is_(None), MemoryItem.expires_at > utcnow()),
                or_(MemoryItem.id.in_(ids), MemoryItem.kind == "core"),
            )
            return list((await session.scalars(stmt)).all())

    async def update(
        self,
        item_id: uuid.UUID,
        values: dict[str, Any],
        source: dict[str, Any] | None = None,
    ) -> MemoryItem:
        """Изменение записи и источник правки фиксируются в одной транзакции."""
        async with self._db.session() as session:
            obj = await session.get(MemoryItem, item_id)
            if obj is None:
                raise MemoryNotFoundError("Воспоминание не найдено.")
            for key, value in values.items():
                if key not in UPDATABLE_FIELDS:
                    continue
                if key == "metadata_json":
                    obj.metadata_json = dict(value)
                else:
                    setattr(obj, key, value)
            obj.updated_at = utcnow()
            if source is not None:
                session.add(MemorySource(memory_item_id=item_id, **source))
            item_id = obj.id
        updated = await self.get(item_id)
        assert updated is not None
        return updated

    async def delete(self, item_id: uuid.UUID) -> bool:
        async with self._db.session() as session:
            obj = await session.get(MemoryItem, item_id)
            if obj is None:
                return False
            await session.delete(obj)
            return True

    async def sources(self, item_id: uuid.UUID) -> list[MemorySource]:
        async with self._db.session() as session:
            result = await session.execute(
                select(MemorySource)
                .where(MemorySource.memory_item_id == item_id)
                .order_by(MemorySource.created_at)
            )
            return list(result.scalars().all())

    async def copy_sources(self, source_item_id: uuid.UUID, target_item_id: uuid.UUID) -> int:
        """Переносит уникальные источники между записями (для консолидации дублей)."""
        if source_item_id == target_item_id:
            return 0
        async with self._db.session() as session:
            source_rows = list(
                (
                    await session.scalars(
                        select(MemorySource).where(MemorySource.memory_item_id == source_item_id)
                    )
                ).all()
            )
            target_rows = list(
                (
                    await session.scalars(
                        select(MemorySource).where(MemorySource.memory_item_id == target_item_id)
                    )
                ).all()
            )
            existing = {
                (row.source_type, row.source_id, row.evidence_type) for row in target_rows
            }
            added = 0
            for row in source_rows:
                key = (row.source_type, row.source_id, row.evidence_type)
                if key in existing:
                    continue
                session.add(
                    MemorySource(
                        memory_item_id=target_item_id,
                        source_type=row.source_type,
                        source_id=row.source_id,
                        source_excerpt=row.source_excerpt,
                        evidence_type=row.evidence_type,
                    )
                )
                existing.add(key)
                added += 1
            return added

    async def add_relation(
        self,
        item_id: uuid.UUID,
        target_id: uuid.UUID,
        relation_type: str,
        confidence: float,
    ) -> MemoryRelation:
        if item_id == target_id:
            raise MemoryRelationError("Нельзя связать воспоминание с самим собой.")
        async with self._db.session() as session:
            if await session.get(MemoryItem, item_id) is None:
                raise MemoryNotFoundError("Воспоминание не найдено.")
            if await session.get(MemoryItem, target_id) is None:
                raise MemoryTargetNotFoundError("Связанное воспоминание не найдено.")
            exists = await session.scalar(
                select(func.count(MemoryRelation.id)).where(
                    MemoryRelation.source_item_id == item_id,
                    MemoryRelation.target_item_id == target_id,
                    MemoryRelation.relation_type == relation_type,
                )
            )
            if exists:
                raise MemoryDuplicateError("Такая связь уже существует.")
            relation = MemoryRelation(
                source_item_id=item_id,
                target_item_id=target_id,
                relation_type=relation_type,
                confidence=confidence,
            )
            session.add(relation)
            await session.flush()
            relation_id = relation.id
        result = await self.get_relation(relation_id)
        assert result is not None
        return result

    async def get_relation(self, relation_id: uuid.UUID) -> MemoryRelation | None:
        async with self._db.session() as session:
            return await session.get(MemoryRelation, relation_id)

    async def relations(self, item_id: uuid.UUID) -> list[MemoryRelation]:
        async with self._db.session() as session:
            result = await session.execute(
                select(MemoryRelation)
                .where(
                    or_(
                        MemoryRelation.source_item_id == item_id,
                        MemoryRelation.target_item_id == item_id,
                    )
                )
                .order_by(MemoryRelation.created_at)
            )
            return list(result.scalars().all())

    async def delete_relation(self, relation_id: uuid.UUID) -> bool:
        async with self._db.session() as session:
            obj = await session.get(MemoryRelation, relation_id)
            if obj is None:
                return False
            await session.delete(obj)
            return True

    async def touch_accessed(self, item_ids: Sequence[uuid.UUID]) -> None:
        if not item_ids:
            return
        async with self._db.session() as session:
            now = utcnow()
            rows = await session.scalars(
                select(MemoryItem).where(MemoryItem.id.in_(list(item_ids)))
            )
            for item in rows:
                item.last_accessed_at = now

    async def count(self, *, status: str | None = None) -> int:
        async with self._db.session() as session:
            stmt = select(func.count(MemoryItem.id))
            if status is not None:
                stmt = stmt.where(MemoryItem.status == status)
            return int(await session.scalar(stmt) or 0)

