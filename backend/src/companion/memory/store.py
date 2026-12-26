"""Дополнительное хранилище Memory System: ходы, FTS5, embeddings, аудит, задачи.

Работает в той же SQLite и через тот же ``Database.session()``, что и основной
репозиторий воспоминаний.
"""

import json
import uuid
from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, or_, select, text
from sqlalchemy.exc import IntegrityError

from companion.db.models import utcnow
from companion.db.session import Database
from companion.memory.models import (
    BackgroundJob,
    MemoryAudit,
    MemoryConsolidationRun,
    MemoryDiaryEntry,
    MemoryEmbedding,
    MemoryEntity,
    MemoryItem,
    MemoryItemEntity,
    MemorySuggestion,
    MemoryTurn,
)


class MemoryStore:
    def __init__(self, db: Database, *, max_attempts: int = 3) -> None:
        self._db = db
        self._max_attempts = max(1, int(max_attempts))

    # --- Завершённые ходы --------------------------------------------------

    async def purge_derived(self) -> None:
        """Удаляет копии разговоров и очередь, из которых память могла бы восстановиться."""
        async with self._db.session() as session:
            for model in (
                MemoryItemEntity,
                MemoryEntity,
                MemorySuggestion,
                MemoryTurn,
                BackgroundJob,
                MemoryConsolidationRun,
            ):
                await session.execute(delete(model))

    async def record_turn(self, values: dict[str, Any]) -> MemoryTurn:
        """Идемпотентно: id хода = request_id, повтор не создаёт копию."""
        try:
            async with self._db.session() as session:
                turn = MemoryTurn(**values)
                session.add(turn)
                await session.flush()
                turn_id = turn.id
        except IntegrityError as exc:
            existing = await self.get_turn(values["id"])
            if existing is not None:
                return existing
            raise exc
        result = await self.get_turn(turn_id)
        assert result is not None
        return result

    async def get_turn(self, turn_id: uuid.UUID) -> MemoryTurn | None:
        async with self._db.session() as session:
            return await session.get(MemoryTurn, turn_id)

    async def pending_turns(self, limit: int) -> list[MemoryTurn]:
        async with self._db.session() as session:
            result = await session.execute(
                select(MemoryTurn)
                .where(MemoryTurn.status == "recorded")
                .order_by(MemoryTurn.created_at)
                .limit(limit)
            )
            return list(result.scalars().all())

    async def mark_turn(self, turn_id: uuid.UUID, status: str) -> None:
        async with self._db.session() as session:
            turn = await session.get(MemoryTurn, turn_id)
            if turn is not None:
                turn.status = status
                turn.processed_at = utcnow()

    async def last_activity(self) -> datetime | None:
        async with self._db.session() as session:
            return await session.scalar(select(func.max(MemoryTurn.created_at)))

    async def all_turns(self, limit: int = 2000) -> list[MemoryTurn]:
        """Все завершённые ходы для дневника, от старых к новым."""
        async with self._db.session() as session:
            result = await session.execute(
                select(MemoryTurn).order_by(MemoryTurn.created_at.desc()).limit(limit)
            )
            return list(reversed(list(result.scalars().all())))

    # --- Дневник -----------------------------------------------------------

    async def get_diary_entry(self, entry_date: str) -> MemoryDiaryEntry | None:
        async with self._db.session() as session:
            return await session.scalar(
                select(MemoryDiaryEntry).where(MemoryDiaryEntry.entry_date == entry_date)
            )

    async def list_diary_entries(self, limit: int = 50) -> list[MemoryDiaryEntry]:
        async with self._db.session() as session:
            result = await session.execute(
                select(MemoryDiaryEntry)
                .order_by(MemoryDiaryEntry.entry_date.desc())
                .limit(limit)
            )
            return list(result.scalars().all())

    async def upsert_diary_entry(
        self,
        *,
        entry_date: str,
        content: str,
        source_hash: str,
        source_count: int,
        model: str | None,
    ) -> MemoryDiaryEntry:
        async with self._db.session() as session:
            entry = await session.scalar(
                select(MemoryDiaryEntry).where(MemoryDiaryEntry.entry_date == entry_date)
            )
            if entry is None:
                entry = MemoryDiaryEntry(
                    entry_date=entry_date,
                    content=content,
                    source_hash=source_hash,
                    source_count=source_count,
                    model=model,
                )
                session.add(entry)
            else:
                entry.content = content
                entry.source_hash = source_hash
                entry.source_count = source_count
                entry.model = model
                entry.updated_at = utcnow()
            await session.flush()
            entry_id = entry.id
        saved = None
        async with self._db.session() as session:
            saved = await session.get(MemoryDiaryEntry, entry_id)
        assert saved is not None
        return saved

    async def clear_diary(self) -> int:
        async with self._db.session() as session:
            rows = list((await session.scalars(select(MemoryDiaryEntry))).all())
            for row in rows:
                await session.delete(row)
            return len(rows)

    # --- Очередь фоновых задач --------------------------------------------

    async def enqueue(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        key: str | None = None,
        run_after: datetime | None = None,
        include_terminal: bool = False,
    ) -> BackgroundJob:
        """Постановка задачи. ``include_terminal`` включает completed/failed в дедупликацию.

        Используется только для идемпотентной индексации: ключ содержит text_hash,
        поэтому актуальная уже выполненная задача не создаёт дубликат, а изменение
        текста порождает новый ключ. Для остальных видов задач семантика не меняется.
        """
        body = dict(payload)
        if key is not None:
            body["key"] = key
        async with self._db.session() as session:
            if key is not None:
                statuses = (
                    ["queued", "running", "completed", "failed"]
                    if include_terminal
                    else ["queued", "running"]
                )
                existing = await session.scalar(
                    select(BackgroundJob).where(
                        BackgroundJob.kind == kind,
                        BackgroundJob.status.in_(statuses),
                        func.json_extract(BackgroundJob.payload_json, "$.key") == key,
                    )
                )
                if existing is not None:
                    return existing
            job = BackgroundJob(
                kind=kind,
                payload_json=body,
                run_after=run_after or utcnow(),
                max_attempts=self._max_attempts,
            )
            session.add(job)
            await session.flush()
            job_id = job.id
        result = await self.get_job(job_id)
        assert result is not None
        return result

    async def get_job(self, job_id: uuid.UUID) -> BackgroundJob | None:
        async with self._db.session() as session:
            return await session.get(BackgroundJob, job_id)

    async def has_job(self, kind: str, key: str, *, include_terminal: bool = False) -> bool:
        statuses = (
            ["queued", "running", "completed", "failed"]
            if include_terminal
            else ["queued", "running"]
        )
        async with self._db.session() as session:
            count = await session.scalar(
                select(func.count(BackgroundJob.id)).where(
                    BackgroundJob.kind == kind,
                    BackgroundJob.status.in_(statuses),
                    func.json_extract(BackgroundJob.payload_json, "$.key") == key,
                )
            )
        return int(count or 0) > 0

    async def claim_jobs(
        self,
        limit: int,
        lease_seconds: int,
        *,
        kinds: Sequence[str] | None = None,
    ) -> list[BackgroundJob]:
        """Забирает новые и просроченные задачи, восстанавливая после перезапуска."""
        if kinds is not None and not kinds:
            return []
        now = utcnow()

        lease_until = now + timedelta(seconds=lease_seconds)
        job_ids: list[uuid.UUID] = []
        async with self._db.session() as session:
            stmt = (
                select(BackgroundJob)
                .where(
                    or_(
                        BackgroundJob.status == "queued",
                        BackgroundJob.status == "running",
                    )
                )
                .where(BackgroundJob.run_after <= now)
            )
            if kinds is not None:
                stmt = stmt.where(BackgroundJob.kind.in_(tuple(kinds)))
            rows = await session.scalars(
                stmt.order_by(BackgroundJob.created_at).limit(limit)
            )
            for job in rows:
                if (
                    job.status == "running"
                    and job.lease_until is not None
                    and job.lease_until > now
                ):
                    continue
                job.status = "running"
                job.attempts += 1
                job.lease_until = lease_until
                job_ids.append(job.id)
        jobs = []
        for job_id in job_ids:
            job = await self.get_job(job_id)
            if job is not None:
                jobs.append(job)
        return jobs

    async def runnable_kinds(self) -> list[str]:
        """Типы задач, готовых к выполнению (включая просроченный lease)."""
        now = utcnow()
        async with self._db.session() as session:
            result = await session.execute(
                select(BackgroundJob.kind)
                .distinct()
                .where(
                    or_(
                        BackgroundJob.status == "queued",
                        BackgroundJob.status == "running",
                    )
                )
                .where(BackgroundJob.run_after <= now)
                .where(
                    or_(
                        BackgroundJob.status == "queued",
                        BackgroundJob.lease_until.is_(None),
                        BackgroundJob.lease_until <= now,
                    )
                )
            )
            return sorted(str(kind) for kind in result.scalars().all())

    async def next_job_kind(self, *, kinds: Sequence[str] | None = None) -> str | None:
        """Тип следующей задачи, которую заберёт claim_jobs, без захвата lease."""
        if kinds is not None and not kinds:
            return None
        now = utcnow()
        async with self._db.session() as session:
            stmt = (
                select(BackgroundJob.kind)
                .where(
                    or_(
                        BackgroundJob.status == "queued",
                        BackgroundJob.status == "running",
                    )
                )
                .where(BackgroundJob.run_after <= now)
                .where(
                    or_(
                        BackgroundJob.status == "queued",
                        BackgroundJob.lease_until.is_(None),
                        BackgroundJob.lease_until <= now,
                    )
                )
            )
            if kinds is not None:
                stmt = stmt.where(BackgroundJob.kind.in_(tuple(kinds)))
            value = await session.scalar(stmt.order_by(BackgroundJob.created_at).limit(1))
            return str(value) if value is not None else None

    async def release_job(self, job_id: uuid.UUID) -> None:
        """Возвращает прерванную задачу в очередь без расхода попытки."""
        async with self._db.session() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None or job.status != "running":
                return
            job.status = "queued"
            job.attempts = max(0, job.attempts - 1)
            job.lease_until = None
            job.run_after = utcnow()
            job.updated_at = utcnow()

    async def complete_job(self, job_id: uuid.UUID, result: dict[str, Any]) -> None:
        async with self._db.session() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is not None:
                job.status = "completed"
                job.lease_until = None
                job.result_json = result
                job.updated_at = utcnow()

    async def fail_job(
        self, job_id: uuid.UUID, error: str, *, retry: bool, retry_delay: float = 0.0
    ) -> None:
        async with self._db.session() as session:
            job = await session.get(BackgroundJob, job_id)
            if job is None:
                return
            job.last_error = error[:2000]
            job.lease_until = None
            if retry and job.attempts < job.max_attempts:
                job.status = "queued"
                job.run_after = utcnow() + timedelta(seconds=max(0.0, retry_delay))
            else:
                job.status = "failed"

    async def list_jobs(self, *, status: str | None = None, limit: int = 50) -> list[BackgroundJob]:
        async with self._db.session() as session:
            stmt = select(BackgroundJob)
            if status is not None:
                stmt = stmt.where(BackgroundJob.status == status)
            stmt = stmt.order_by(BackgroundJob.created_at.desc()).limit(limit)
            result = await session.execute(stmt)
            return list(result.scalars().all())

    async def job_stats(self, *, kind: str | None = None) -> dict[str, int]:
        """Счётчики по состояниям. Нулевые значения возвращаются явно."""
        stats = {"queued": 0, "running": 0, "completed": 0, "failed": 0}
        async with self._db.session() as session:
            stmt = select(BackgroundJob.status, func.count(BackgroundJob.id))
            if kind is not None:
                stmt = stmt.where(BackgroundJob.kind == kind)
            rows = await session.execute(stmt.group_by(BackgroundJob.status))
            for status, count in rows.all():
                stats[str(status)] = int(count)
        return stats

    async def embed_job_outcomes(self) -> dict[str, int]:
        """Разделяет завершённые embed_item на реально проиндексированные и пропуски."""
        outcomes = {"indexed": 0, "skipped": 0}
        async with self._db.session() as session:
            rows = await session.scalars(
                select(BackgroundJob.result_json).where(
                    BackgroundJob.kind == "embed_item",
                    BackgroundJob.status == "completed",
                )
            )
            for raw in rows.all():
                result = raw if isinstance(raw, dict) else None
                if result is None and isinstance(raw, str):
                    try:
                        result = json.loads(raw)
                    except (TypeError, ValueError):
                        result = None
                if not isinstance(result, dict):
                    continue
                if result.get("indexed") is True:
                    outcomes["indexed"] += 1
                elif result.get("skipped") is True:
                    outcomes["skipped"] += 1
        return outcomes

    # --- FTS5 --------------------------------------------------------------

    async def fts_upsert(
        self,
        item_id: uuid.UUID,
        title: str,
        content: str,
        summary: str,
        tags: list[str],
    ) -> None:
        async with self._db.session() as session:
            await session.execute(
                text("DELETE FROM memory_fts WHERE item_id = :i"), {"i": str(item_id)}
            )
            await session.execute(
                text(
                    "INSERT INTO memory_fts (item_id, title, content, summary, tags) "
                    "VALUES (:i, :t, :c, :s, :g)"
                ),
                {
                    "i": str(item_id),
                    "t": title or "",
                    "c": content or "",
                    "s": summary or "",
                    "g": " ".join(tags),
                },
            )

    async def fts_delete(self, item_id: uuid.UUID) -> None:
        async with self._db.session() as session:
            await session.execute(
                text("DELETE FROM memory_fts WHERE item_id = :i"), {"i": str(item_id)}
            )

    async def fts_search(self, query: str, limit: int) -> list[str]:
        """Возвращает item_id в порядке убывания BM25."""
        async with self._db.session() as session:
            result = await session.execute(
                text(
                    "SELECT item_id FROM memory_fts "
                    "WHERE memory_fts MATCH :q ORDER BY rank LIMIT :n"
                ),
                {"q": query, "n": limit},
            )
            return [str(row[0]) for row in result.all()]

    async def fts_rebuild(self) -> int:
        async with self._db.session() as session:
            await session.execute(text("DELETE FROM memory_fts"))
            items = (await session.scalars(select(MemoryItem))).all()
            for item in items:
                tags = (item.metadata_json or {}).get("tags", [])
                await session.execute(
                    text(
                        "INSERT INTO memory_fts (item_id, title, content, summary, tags) "
                        "VALUES (:i, :t, :c, :s, :g)"
                    ),
                    {
                        "i": str(item.id),
                        "t": item.title or "",
                        "c": item.content or "",
                        "s": item.summary or "",
                        "g": " ".join(tags),
                    },
                )
            return len(items)

    async def fts_item_ids(self) -> set[str]:
        async with self._db.session() as session:
            rows = await session.execute(text("SELECT item_id FROM memory_fts"))
            return {str(row[0]) for row in rows.all()}

    async def fts_available(self) -> bool:
        """Реально проверяет наличие FTS5-таблицы и возможность запроса к ней."""
        async with self._db.session() as session:
            row = await session.execute(
                text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type = 'table' AND name = 'memory_fts' AND sql LIKE '%fts5%'"
                )
            )
            if row.first() is None:
                return False
            try:
                await session.execute(text("SELECT count(*) FROM memory_fts"))
            except Exception:
                return False
        return True

    # --- Embeddings --------------------------------------------------------

    async def save_embedding(
        self,
        item_id: uuid.UUID,
        model: str,
        dimension: int,
        vector: list[float],
        text_hash: str,
    ) -> None:
        async with self._db.session() as session:
            existing = await session.scalar(
                select(MemoryEmbedding).where(
                    MemoryEmbedding.memory_item_id == item_id,
                    MemoryEmbedding.model == model,
                )
            )
            if existing is None:
                existing = MemoryEmbedding(memory_item_id=item_id, model=model, dimension=dimension)
                session.add(existing)
            existing.dimension = dimension
            existing.vector = json.dumps(vector)
            existing.text_hash = text_hash
            existing.created_at = utcnow()

    async def embeddings(self, model: str) -> list[MemoryEmbedding]:
        async with self._db.session() as session:
            result = await session.execute(
                select(MemoryEmbedding).where(MemoryEmbedding.model == model)
            )
            return list(result.scalars().all())

    async def get_embedding(self, item_id: uuid.UUID, model: str) -> MemoryEmbedding | None:
        async with self._db.session() as session:
            return await session.scalar(
                select(MemoryEmbedding).where(
                    MemoryEmbedding.memory_item_id == item_id,
                    MemoryEmbedding.model == model,
                )
            )

    async def delete_embeddings(self, item_id: uuid.UUID) -> None:
        async with self._db.session() as session:
            rows = await session.scalars(
                select(MemoryEmbedding).where(MemoryEmbedding.memory_item_id == item_id)
            )
            for row in rows:
                await session.delete(row)

    # --- Аудит -------------------------------------------------------------

    async def audit(
        self,
        action: str,
        *,
        item_id: uuid.UUID | None = None,
        actor: str = "system",
        source: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        async with self._db.session() as session:
            session.add(
                MemoryAudit(
                    item_id=item_id,
                    action=action,
                    actor=actor,
                    source=source,
                    detail_json=detail or {},
                )
            )

    async def audit_log(
        self, item_id: uuid.UUID | None = None, limit: int = 100
    ) -> list[MemoryAudit]:
        async with self._db.session() as session:
            stmt = select(MemoryAudit)
            if item_id is not None:
                stmt = stmt.where(MemoryAudit.item_id == item_id)
            result = await session.execute(
                stmt.order_by(MemoryAudit.created_at.desc()).limit(limit)
            )
            return list(result.scalars().all())

    # --- Сущности ----------------------------------------------------------

    async def ensure_entity(self, name: str, entity_type: str) -> uuid.UUID:
        normalized = " ".join(name.strip().lower().split())[:200]
        async with self._db.session() as session:
            entity = await session.scalar(
                select(MemoryEntity).where(MemoryEntity.name == normalized)
            )
            if entity is None:
                entity = MemoryEntity(name=normalized, entity_type=entity_type)
                session.add(entity)
                await session.flush()
            return entity.id

    async def link_entity(
        self, item_id: uuid.UUID, entity_id: uuid.UUID, confidence: float
    ) -> None:
        async with self._db.session() as session:
            link = await session.get(MemoryItemEntity, (item_id, entity_id))
            if link is None:
                session.add(
                    MemoryItemEntity(
                        memory_item_id=item_id, entity_id=entity_id, confidence=confidence
                    )
                )

    # --- Предложения Core Memory ------------------------------------------

    async def add_suggestion(
        self, target: str, payload: dict[str, Any], item_id: uuid.UUID | None = None
    ) -> uuid.UUID:
        async with self._db.session() as session:
            suggestion = MemorySuggestion(target=target, payload_json=payload, item_id=item_id)
            session.add(suggestion)
            await session.flush()
            return suggestion.id

    async def suggestions(self, status: str = "pending", limit: int = 50) -> list[MemorySuggestion]:
        async with self._db.session() as session:
            result = await session.execute(
                select(MemorySuggestion)
                .where(MemorySuggestion.status == status)
                .order_by(MemorySuggestion.created_at)
                .limit(limit)
            )
            return list(result.scalars().all())

    async def resolve_suggestion(self, suggestion_id: uuid.UUID, status: str) -> None:
        async with self._db.session() as session:
            suggestion = await session.get(MemorySuggestion, suggestion_id)
            if suggestion is not None:
                suggestion.status = status
                suggestion.resolved_at = utcnow()

    # --- Циклы консолидации ------------------------------------------------

    async def start_run(self, signature: str) -> MemoryConsolidationRun | None:
        """Возвращает None, если такой вход уже обработан (идемпотентность)."""
        async with self._db.session() as session:
            existing = await session.scalar(
                select(MemoryConsolidationRun).where(
                    MemoryConsolidationRun.input_signature == signature
                )
            )
            if existing is not None:
                return None
            run = MemoryConsolidationRun(input_signature=signature, status="running")
            session.add(run)
            await session.flush()
            run_id = run.id
        async with self._db.session() as session:
            return await session.get(MemoryConsolidationRun, run_id)

    async def finish_run(
        self, run_id: uuid.UUID, stats: dict[str, Any], *, error: str | None = None
    ) -> None:
        async with self._db.session() as session:
            run = await session.get(MemoryConsolidationRun, run_id)
            if run is not None:
                run.status = "failed" if error else "completed"
                run.stats_json = stats
                run.error = error
                run.finished_at = utcnow()

    async def runs(self, limit: int = 20) -> list[MemoryConsolidationRun]:
        async with self._db.session() as session:
            result = await session.execute(
                select(MemoryConsolidationRun)
                .order_by(MemoryConsolidationRun.started_at.desc())
                .limit(limit)
            )
            return list(result.scalars().all())
