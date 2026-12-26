"""Сервисный слой Memory Engine: извлечение, сохранение, поиск, консолидация."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import time
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.db.session import Database
from companion.llm.protocol import LLMProvider
from companion.memory.consolidation import Consolidator
from companion.memory.context import MemoryContext, render_memory_block
from companion.memory.dedup import make_dedup_key
from companion.memory.dedup import normalize as _normalize
from companion.memory.dedup import tokens as _tokens
from companion.memory.diary import DiaryUpdater
from companion.memory.embeddings import (
    EmbeddingError,
    EmbeddingPermanentError,
    EmbeddingProvider,
    EmbeddingTemporaryError,
)
from companion.memory.errors import MemoryDuplicateError, MemoryNotFoundError
from companion.memory.events import MemoryEventBus
from companion.memory.extraction import ExtractedFact, FactExtractor
from companion.memory.repository import MemoryRepository
from companion.memory.retrieval import HybridRetriever, MemoryRetriever
from companion.memory.store import MemoryStore
from companion.schemas.memory import (
    MemoryContextItem,
    MemoryItemCreate,
    MemoryItemDetail,
    MemoryItemRead,
    MemoryItemUpdate,
    MemoryMetadata,
    MemoryRelationCreate,
    MemoryRelationRead,
    MemorySourceCreate,
    MemorySourceRead,
)

logger = logging.getLogger(__name__)

SKIP_PHRASES = frozenset(
    {
        "привет",
        "приветик",
        "здравствуй",
        "здравствуйте",
        "добрый день",
        "добрый вечер",
        "доброе утро",
        "ок",
        "окей",
        "да",
        "нет",
        "хорошо",
        "понятно",
        "спасибо",
        "спасибо тебе",
        "hi",
        "hello",
        "thanks",
        "ok",
    }
)


def _norm_uuid(value: object) -> str:
    """FTS хранит UUID со дефисами, таблицы — 32 hex-символами."""
    return str(value).replace("-", "")


_SUPERSEDE_MIN_OVERLAP = 0.6
_GENERIC_TERMS = frozenset(
    "пользователь пользователя пользователю это что как для больше меньше уже "
    "теперь забудь user the and".split()
)


class MemoryService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        provider: LLMProvider | None = None,
        *,
        embeddings: EmbeddingProvider | None = None,
        bus: MemoryEventBus | None = None,
        retriever: MemoryRetriever | None = None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._repository = MemoryRepository(db)
        self._store = MemoryStore(db, max_attempts=settings.memory_job_max_attempts)
        self._bus = bus or MemoryEventBus()
        self._embeddings = embeddings
        self._extractor = (
            FactExtractor(provider, timeout=settings.memory_extraction_timeout)
            if provider is not None
            else None
        )
        self._retriever = retriever or HybridRetriever(
            self._repository, self._store, settings, embeddings
        )
        self._consolidator = Consolidator(
            self._repository,
            self._store,
            self._bus,
            provider=provider,
            settings=settings,
        )
        self._diary = DiaryUpdater(
            self._store, provider, settings, bus=self._bus
        )

    # --- CRUD -------------------------------------------------------------

    def _working_expiry(self) -> datetime | None:
        hours = self._settings.memory_working_ttl_hours
        if hours <= 0:
            return None
        return utcnow() + timedelta(hours=hours)

    async def create(self, payload: MemoryItemCreate, *, actor: str = "user") -> MemoryItemRead:
        values = payload.model_dump(exclude={"metadata", "sources"})
        if payload.kind == "working" and payload.expires_at is None:
            expires_at = self._working_expiry()
            if expires_at is not None:
                values["expires_at"] = expires_at
        values["metadata_json"] = payload.metadata.model_dump()
        sources = [source.model_dump() for source in payload.sources]
        dedup_key = make_dedup_key(payload.kind, payload.content, payload.session_id)
        obj = await self._repository.create(values, sources, dedup_key)
        await self._after_write(obj.id, "create", actor)
        return MemoryItemRead.model_validate(obj)

    async def get(self, item_id: uuid.UUID) -> MemoryItemDetail | None:
        obj = await self._repository.get(item_id)
        if obj is None:
            return None
        base = MemoryItemRead.model_validate(obj)
        return MemoryItemDetail.model_validate(
            {
                **base.model_dump(),
                "sources": [
                    MemorySourceRead.model_validate(source)
                    for source in await self._repository.sources(item_id)
                ],
                "relations": [
                    MemoryRelationRead.model_validate(relation)
                    for relation in await self._repository.relations(item_id)
                ],
            }
        )

    async def list(
        self,
        *,
        kinds: list[str] | None = None,
        status: str | None = None,
        session_id: uuid.UUID | None = None,
        min_importance: float | None = None,
        max_importance: float | None = None,
        query: str | None = None,
        include_expired: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> list[MemoryItemRead]:
        rows = await self._repository.list(
            kinds=kinds,
            status=status,
            session_id=session_id,
            min_importance=min_importance,
            max_importance=max_importance,
            query=query,
            include_expired=include_expired,
            limit=limit,
            offset=offset,
        )
        return [MemoryItemRead.model_validate(row) for row in rows]

    async def update(
        self, item_id: uuid.UUID, payload: MemoryItemUpdate, *, actor: str = "user"
    ) -> MemoryItemRead:
        current = await self._repository.get(item_id)
        if current is None:
            raise MemoryNotFoundError("Воспоминание не найдено.")
        raw = payload.model_dump(exclude_unset=True)
        values: dict[str, object] = {}
        for key, value in raw.items():
            if key == "metadata" and value is not None:
                values["metadata_json"] = MemoryMetadata.model_validate(value).model_dump()
            else:
                values[key] = value
        updated = await self._repository.update(
            item_id,
            values,
            source={
                "source_type": "user_edit",
                "source_excerpt": "Изменены поля: " + ", ".join(sorted(values))[:1900],
                "evidence_type": "explicit",
            },
        )
        await self._after_write(item_id, "update", actor, {"fields": sorted(values)})
        return MemoryItemRead.model_validate(updated)

    async def set_status(
        self, item_id: uuid.UUID, status: str, actor: str = "system"
    ) -> MemoryItemRead:
        updated = await self._repository.update(item_id, {"status": status})
        await self._after_write(item_id, "status_changed", actor, {"status": status})
        return MemoryItemRead.model_validate(updated)

    async def delete(self, item_id: uuid.UUID) -> bool:
        if not await self._repository.delete(item_id):
            return False
        await self._store.fts_delete(item_id)
        await self._store.delete_embeddings(item_id)
        # В аудит не пишем удалённое содержимое — только технический tombstone.
        await self._store.audit("delete", item_id=item_id, detail={"purged": True})
        self._bus.publish("memory.item.deleted", {"id": str(item_id)})
        return True

    async def archive(self, item_id: uuid.UUID) -> MemoryItemRead:
        item = await self.set_status(item_id, "archived")
        self._bus.publish("memory.item.archived", {"id": str(item_id)})
        return item

    async def restore(self, item_id: uuid.UUID) -> MemoryItemRead:
        item = await self.set_status(item_id, "active")
        self._bus.publish("memory.item.updated", {"id": str(item_id), "status": "active"})
        return item

    async def _after_write(
        self, item_id: uuid.UUID, action: str, actor: str, detail: dict[str, Any] | None = None
    ) -> None:
        item = await self._repository.get(item_id)
        if item is None:
            return
        await self._store.fts_upsert(
            item_id,
            item.title or "",
            item.content,
            item.summary or "",
            (item.metadata_json or {}).get("tags", []),
        )
        await self._store.audit(action, item_id=item_id, actor=actor, detail=detail or {})
        text_hash = self._text_hash(item)
        await self._store.enqueue(
            "embed_item",
            {"item_id": str(item_id)},
            key=f"embed:{item_id}:{text_hash}",
            include_terminal=True,
        )
        self._bus.publish(
            "memory.item.created" if action == "create" else "memory.item.updated",
            {"id": str(item_id), "kind": item.kind},
        )

    # --- Связи ------------------------------------------------------------

    async def add_relation(
        self, item_id: uuid.UUID, payload: MemoryRelationCreate
    ) -> MemoryRelationRead:
        obj = await self._repository.add_relation(
            item_id, payload.target_id, payload.relation_type, payload.confidence
        )
        await self._store.audit(
            "relation_created",
            item_id=item_id,
            detail={"target": str(payload.target_id), "type": payload.relation_type},
        )
        return MemoryRelationRead.model_validate(obj)

    async def list_relations(self, item_id: uuid.UUID) -> list[MemoryRelationRead]:
        if await self._repository.get(item_id) is None:
            raise MemoryNotFoundError("Воспоминание не найдено.")
        return [
            MemoryRelationRead.model_validate(relation)
            for relation in await self._repository.relations(item_id)
        ]

    async def delete_relation(self, relation_id: uuid.UUID) -> bool:
        return await self._repository.delete_relation(relation_id)

    # --- Контекст и поиск --------------------------------------------------

    async def build_context(
        self,
        *,
        query: str,
        session_id: uuid.UUID,
        token_budget: int | None = None,
        max_items: int | None = None,
    ) -> MemoryContext:
        budget = token_budget or self._settings.memory_context_token_budget
        if not self._settings.memory_context_enabled:
            return MemoryContext([], "", 0, budget)
        limit = max_items or self._settings.memory_context_max_items
        items = await self._retriever.retrieve(query=query, session_id=session_id, limit=limit)
        if not items:
            return MemoryContext([], "", 0, budget)
        block, tokens = render_memory_block(
            items,
            token_budget=budget,
            item_chars=self._settings.memory_context_item_chars,
        )
        if not block:
            return MemoryContext([], "", 0, budget)
        try:
            await self._repository.touch_accessed([item.id for item in items])
        except Exception:
            logger.warning("Не удалось обновить last_accessed_at памяти", exc_info=True)
        return MemoryContext(items, block, tokens, budget)

    async def search(
        self, query: str, session_id: uuid.UUID | None, limit: int = 20
    ) -> list[MemoryContextItem]:
        capped = min(
            max(1, limit),
            max(1, self._settings.memory_search_max_results),
        )
        return await self._retriever.retrieve(
            query=query, session_id=session_id, limit=capped
        )

    # --- Завершённые ходы и извлечение ------------------------------------

    async def record_turn(
        self,
        *,
        turn_id: uuid.UUID,
        session_id: uuid.UUID,
        user_message_id: uuid.UUID,
        assistant_message_id: uuid.UUID,
        user_content: str,
        assistant_content: str,
        response_mode: str = "text",
        model: str | None = None,
    ) -> None:
        """Быстрая запись хода + постановка извлечения в фоновую очередь."""
        if not self._settings.memory_enabled or not self._settings.memory_capture_enabled:
            return
        user, assistant = user_content.strip(), assistant_content.strip()
        if not user or not assistant:
            return
        if len(user) + len(assistant) < self._settings.memory_capture_min_chars:
            return
        if _normalize(user) in SKIP_PHRASES:
            return
        await self._store.record_turn(
            {
                "id": turn_id,
                "session_id": session_id,
                "user_message_id": user_message_id,
                "assistant_message_id": assistant_message_id,
                "user_content": user[:8000],
                "assistant_content": assistant[:8000],
                "response_mode": response_mode,
                "status": "recorded",
            }
        )
        await self._store.enqueue(
            "extract_turn",
            {"turn_id": str(turn_id), "model": model or ""},
            key=f"turn:{turn_id}",
        )

    async def process_turn(self, turn_id: uuid.UUID, model: str | None = None) -> dict[str, Any]:
        turn = await self._store.get_turn(turn_id)
        if turn is None or turn.status == "processed":
            return {"skipped": True}
        try:
            created = await self._create_episode(turn)
            extracted = 0
            extraction_status = "disabled"
            explicit_action = (
                FactExtractor.detect_explicit(turn.user_content)
                if self._extractor is not None
                else None
            )
            if self._extractor is not None and self._settings.memory_extraction_enabled:
                if len(turn.user_content) < self._settings.memory_extraction_min_chars:
                    extraction_status = "skipped_short"
                else:
                    payload = await self._extractor.extract(
                        user_content=turn.user_content,
                        assistant_content=turn.assistant_content,
                        model=model or self._settings.memory_extraction_model,
                        explicit_action=explicit_action,
                    )
                    extraction_status = "ok"
                    for fact in payload.facts[: self._settings.memory_extraction_max_items]:
                        if await self._apply_fact(fact, turn, explicit_action):
                            extracted += 1
            await self._store.mark_turn(turn_id, "processed")
            return {
                "episode": created is not None,
                "facts": extracted,
                "extraction": extraction_status,
            }
        except Exception as exc:
            await self._store.mark_turn(turn_id, "failed")
            logger.warning("Не удалось обработать ход %s: %s", turn_id, exc)
            raise

    async def _create_episode(self, turn: Any) -> MemoryItemRead | None:
        text = f"Пользователь: {turn.user_content}\nAiri: {turn.assistant_content}"
        max_chars = self._settings.memory_capture_max_chars
        if len(text) > max_chars:
            text = text[: max_chars - 1] + "…"
        payload = MemoryItemCreate(
            kind="episodic",
            content=text,
            title=_normalize(turn.user_content)[:120] or None,
            summary=f"Ход в разговоре ({turn.response_mode}).",
            importance=self._settings.memory_capture_importance,
            confidence=self._settings.memory_capture_confidence,
            status="active",
            occurred_at=turn.created_at,
            session_id=turn.session_id,
            metadata=MemoryMetadata(details={"request_id": str(turn.id)}),
            sources=[
                MemorySourceCreate(
                    source_type="message",
                    source_id=str(turn.user_message_id),
                    source_excerpt=turn.user_content[:1000],
                    evidence_type="observed",
                ),
                MemorySourceCreate(
                    source_type="message",
                    source_id=str(turn.assistant_message_id),
                    source_excerpt=turn.assistant_content[:1000],
                    evidence_type="observed",
                ),
            ],
        )
        try:
            return await self.create(payload, actor="system")
        except MemoryDuplicateError:
            return None

    async def _apply_fact(
        self, fact: ExtractedFact, turn: Any, explicit_action: str | None
    ) -> bool:
        if fact.category == "core_suggestion":
            await self._store.add_suggestion(
                "core",
                {
                    "content": fact.content,
                    "title": fact.title,
                    "source_turn_id": str(turn.id),
                    "reason": "Извлечено из разговора, требует подтверждения.",
                },
            )
            return True
        if explicit_action == "forget" or explicit_action == "correct":
            await self._supersede_matching(fact.content, explicit_action)
        if explicit_action == "forget":
            return False  # не сохраняем заново то, что просили забыть
        confidence = 1.0 if explicit_action == "remember" else fact.confidence
        status = "active" if explicit_action == "remember" else fact.status
        details: dict[str, str] = {"extracted_from": str(turn.id)}
        expires_at: datetime | None = None
        if fact.category == "prospective":
            details["task_state"] = "pending"
            details["reason"] = (fact.source_excerpt or "")[:500]
            if fact.due_at:
                try:
                    expires_at = datetime.fromisoformat(fact.due_at.replace("Z", "+00:00"))
                    if expires_at.tzinfo:
                        expires_at = expires_at.astimezone(UTC).replace(tzinfo=None)
                    details["due_at"] = expires_at.isoformat()
                except ValueError:
                    expires_at = None
        if fact.category == "working":
            expires_at = self._working_expiry()
        payload = MemoryItemCreate(
            kind=fact.category,
            content=fact.content,
            title=fact.title,
            importance=fact.importance,
            confidence=confidence,
            status=status,
            expires_at=expires_at,
            session_id=turn.session_id,
            metadata=MemoryMetadata(tags=["extracted"], details=details),
            sources=[
                MemorySourceCreate(
                    source_type="message",
                    source_id=str(turn.user_message_id),
                    source_excerpt=fact.source_excerpt or turn.user_content[:1000],
                    evidence_type="explicit" if explicit_action else "inferred",
                )
            ],
        )
        try:
            item = await self.create(payload, actor="system")
        except MemoryDuplicateError:
            return False
        for name in fact.entities:
            try:
                entity_id = await self._store.ensure_entity(name, "concept")
                await self._store.link_entity(item.id, entity_id, fact.confidence)
            except Exception:
                logger.warning("Не удалось сохранить сущность '%s'", name, exc_info=True)
        return True

    async def _supersede_matching(self, content: str, action: str) -> None:
        """Помечает устаревшими только записи, существенно совпадающие с фактом.

        Ошибочно оставить лишнюю запись безопаснее, чем скрыть чужую.
        """
        terms = _tokens(content) - _GENERIC_TERMS
        if not terms:
            return
        existing = await self._repository.list(
            kinds=["semantic", "working", "prospective"], status="active", limit=10_000
        )
        for item in existing:
            overlap = terms & _tokens(f"{item.title or ''} {item.content}")
            if len(overlap) / len(terms) < _SUPERSEDE_MIN_OVERLAP:
                continue
            await self._repository.update(item.id, {"status": "superseded"})
            await self._store.fts_delete(item.id)
            await self._store.audit(
                "correction", item_id=item.id, actor="user", detail={"action": action}
            )

    # --- Индексирование ----------------------------------------------------

    @staticmethod
    def _embedding_text(item: Any) -> str:
        return f"{item.title or ''}\n{item.content}\n{item.summary or ''}"

    def _text_hash(self, item: Any) -> str:
        return hashlib.sha256(self._embedding_text(item).encode()).hexdigest()

    async def index_item(self, item_id: uuid.UUID) -> dict[str, Any]:
        """Индексирует одну запись. Ошибки пробрасываются в JobRunner."""
        if self._embeddings is None or not self._embeddings.model:
            return {"indexed": False, "skipped": True, "reason": "embeddings_disabled"}
        item = await self._repository.get(item_id)
        if item is None:
            return {"indexed": False, "skipped": True, "reason": "not_found"}
        model = self._embeddings.model
        dimension = self._embeddings.dimension
        text_hash = self._text_hash(item)
        current = await self._store.get_embedding(item_id, model)
        if (
            current is not None
            and current.text_hash == text_hash
            and current.dimension == dimension
        ):
            return {
                "indexed": False,
                "skipped": True,
                "reason": "unchanged",
                "verified": True,
            }

        try:
            vectors = await self._embeddings.embed([self._embedding_text(item)])
        except EmbeddingError:
            raise
        except Exception as exc:
            # Сторонний провайдер может вернуть/выбросить что угодно: считаем
            # такую ошибку временной и даём JobRunner повторить задачу.
            raise EmbeddingTemporaryError(f"EmbeddingProvider: {exc}") from exc
        if not vectors:
            raise EmbeddingTemporaryError("EmbeddingProvider вернул пустой результат")
        vector = vectors[0]
        if len(vector) != dimension:
            raise EmbeddingPermanentError(
                f"Размерность embedding {len(vector)} не совпадает с {dimension}"
            )
        if not all(isinstance(value, (int, float)) and math.isfinite(value) for value in vector):
            raise EmbeddingPermanentError("Embedding содержит нечисловые значения")

        await self._store.save_embedding(item_id, model, dimension, vector, text_hash)
        saved = await self._store.get_embedding(item_id, model)
        if (
            saved is None
            or saved.text_hash != text_hash
            or saved.dimension != dimension
            or len(json.loads(saved.vector)) != dimension
        ):
            raise EmbeddingPermanentError("Embedding не подтверждён после сохранения")
        return {
            "indexed": True,
            "skipped": False,
            "reason": None,
            "verified": True,
            "model": model,
            "dimension": dimension,
            "text_hash": text_hash,
        }

    async def backfill_missing_indexes(self) -> dict[str, int]:
        """Безопасная Initial Indexing: только отсутствующие/устаревшие индексы.

        Вызывается при старте приложения и через POST /reindex. Полная
        переиндексация не выполняется: актуальные vector'ы не пересоздаются.
        """
        items = await self._repository.list(limit=10_000, include_expired=True)
        result = {"items_checked": len(items), "fts_rebuilt": 0, "queued": 0}
        item_ids = {_norm_uuid(item.id) for item in items}
        fts_ids = {_norm_uuid(value) for value in await self._store.fts_item_ids()}
        if fts_ids != item_ids:
            # Перестраиваем только FTS5: сами воспоминания не затрагиваются.
            await self._store.fts_rebuild()
            result["fts_rebuilt"] = 1
        if self._embeddings is None or not self._embeddings.model:
            return result

        model = self._embeddings.model
        dimension = self._embeddings.dimension
        by_item = {
            _norm_uuid(row.memory_item_id): row for row in await self._store.embeddings(model)
        }
        for item in items:
            row = by_item.get(_norm_uuid(item.id))
            text_hash = self._text_hash(item)
            if row is not None and row.text_hash == text_hash and row.dimension == dimension:
                continue
            # Ключ с text_hash: актуальная задача не дублируется, изменение
            # текста создаёт новую задачу, старые completed-задачи не мешают.
            key = f"embed:{item.id}:{text_hash}"
            already_queued = await self._store.has_job("embed_item", key, include_terminal=True)
            await self._store.enqueue(
                "embed_item", {"item_id": str(item.id)}, key=key, include_terminal=True
            )
            if not already_queued:
                result["queued"] += 1
        return result

    async def reindex_all(self) -> dict[str, int]:
        return await self.backfill_missing_indexes()

    async def search_diagnostics(self) -> dict[str, Any]:
        items = await self._repository.list(limit=10_000, include_expired=True)
        now = utcnow()
        by_status = Counter(item.status for item in items)
        searchable = [
            item
            for item in items
            if item.status == "active" and (item.expires_at is None or item.expires_at > now)
        ]
        item_ids = {_norm_uuid(item.id) for item in items}

        model = self._embeddings.model if self._embeddings else ""
        dimension = self._embeddings.dimension if self._embeddings else 0
        rows = await self._store.embeddings(model) if model else []
        by_item = {_norm_uuid(row.memory_item_id): row for row in rows}
        with_embedding = 0
        stale = 0
        for item in items:
            row = by_item.get(_norm_uuid(item.id))
            if row is None:
                continue
            if row.text_hash == self._text_hash(item) and row.dimension == dimension:
                with_embedding += 1
            else:
                stale += 1
        orphan_embeddings = sum(1 for key in by_item if key not in item_ids)

        fts_ids = {_norm_uuid(value) for value in await self._store.fts_item_ids()}
        fts_available = await self._store.fts_available()
        fts_probe = False
        if fts_available:
            token = ""
            for item in items:
                for part in (item.title, item.summary, item.content):
                    if part:
                        match = re.search(r"[\w-]{3,}", part)
                        if match:
                            token = match.group(0)
                            break
                if token:
                    break
            try:
                fts_probe = (
                    len(await self._store.fts_search(f'"{token}"', 1)) >= 1 if token else True
                )
            except Exception:
                fts_probe = False

        jobs = await self._store.job_stats()
        embed_jobs = await self._store.job_stats(kind="embed_item")
        outcomes = await self._store.embed_job_outcomes()
        return {
            "fts_available": fts_available,
            "fts_probe": fts_probe,
            "embedding_enabled": bool(model),
            "embedding_model": model,
            "embedding_dimension": dimension,
            "vectors": len(rows),
            "items_total": len(items),
            "items_active": by_status.get("active", 0),
            "items_archived": by_status.get("archived", 0),
            "items_candidate": by_status.get("candidate", 0),
            "items_searchable": len(searchable),
            "items_excluded_from_search": len(items) - len(searchable),
            "items_with_embedding": with_embedding,
            "items_without_embedding": len(items) - with_embedding - stale,
            "items_with_stale_embedding": stale,
            "orphan_embeddings": orphan_embeddings,
            "fts_rows": len(fts_ids),
            "items_without_fts": len(item_ids - fts_ids),
            "jobs": jobs,
            "embed_jobs_queued": embed_jobs["queued"],
            "embed_jobs_running": embed_jobs["running"],
            "embed_jobs_completed": embed_jobs["completed"],
            "embed_jobs_failed": embed_jobs["failed"],
            "embed_jobs_indexed": outcomes["indexed"],
            "embed_jobs_skipped": outcomes["skipped"],
        }

    # --- Sleep Engine, Prospective, Core ----------------------------------

    async def consolidate(self) -> dict[str, Any]:
        stats = await self._consolidator.consolidate()
        try:
            diary = await self._diary.update()
        except Exception as exc:
            # Дневник — производная запись: его ошибка не отменяет консолидацию.
            logger.warning("Не удалось обновить дневник памяти: %s", exc)
            diary = {"updated": 0, "entries": 0, "errors": 1, "error": str(exc)[:200]}
        if diary.get("updated") or diary.get("errors"):
            stats = {**stats, "diary": diary}
        return stats

    async def diary_entries(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = await self._store.list_diary_entries(limit=limit)
        return [
            {
                "id": str(row.id),
                "entry_date": row.entry_date,
                "content": row.content,
                "source_count": row.source_count,
                "model": row.model,
                "created_at": row.created_at.isoformat(),
                "updated_at": row.updated_at.isoformat(),
            }
            for row in rows
        ]

    async def enqueue_consolidation(self) -> dict[str, Any]:
        """Ставит консолидацию в фоновую очередь по ручному запросу."""
        job = await self._store.enqueue(
            "consolidate", {}, key=f"manual:{int(time.time())}"
        )
        return {"job_id": str(job.id), "status": job.status}

    async def check_prospective(self) -> dict[str, int]:
        stats = {"due": 0, "expired": 0}
        now = utcnow()
        items = await self._repository.list(kinds=["prospective"], limit=500, include_expired=True)
        for item in items:
            if item.status not in ("active", "candidate"):
                continue
            details = (item.metadata_json or {}).get("details", {})
            state = details.get("task_state", "pending")
            if state in ("completed", "cancelled", "due", "expired"):
                continue
            due = details.get("due_at")
            if not due and item.expires_at is not None:
                due = item.expires_at.isoformat()
            if not due:
                continue
            try:
                due_at = datetime.fromisoformat(due)
            except ValueError:
                continue
            if due_at > now:
                continue
            new_state = "expired" if item.expires_at and item.expires_at < now else "due"
            details["task_state"] = new_state
            await self._repository.update(
                item.id,
                {"metadata_json": {**(item.metadata_json or {}), "details": details}},
            )
            await self._store.audit(
                "status_changed", item_id=item.id, detail={"task_state": new_state}
            )
            stats[new_state] += 1
            self._bus.publish(
                "memory.prospective.due",
                {"id": str(item.id), "state": new_state, "content": item.content[:200]},
            )
        return stats

    async def suggestions(self) -> list[dict[str, Any]]:
        rows = await self._store.suggestions("pending")
        return [
            {
                "id": str(row.id),
                "target": row.target,
                "item_id": str(row.item_id) if row.item_id else None,
                "payload": row.payload_json,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]

    async def resolve_suggestion(self, suggestion_id: uuid.UUID, accept: bool) -> dict[str, Any]:
        rows = await self._store.suggestions("pending", limit=500)
        suggestion = next((row for row in rows if row.id == suggestion_id), None)
        if suggestion is None:
            raise MemoryNotFoundError("Предложение не найдено.")
        await self._store.resolve_suggestion(suggestion_id, "accepted" if accept else "rejected")
        if accept and suggestion.target == "core":
            payload = suggestion.payload_json
            await self.create(
                MemoryItemCreate(
                    kind="core",
                    content=str(payload["content"]),
                    title=payload.get("title"),
                    importance=0.95,
                    confidence=0.9,
                    sources=[
                        MemorySourceCreate(
                            source_type="consolidation",
                            source_id=str(suggestion.item_id) if suggestion.item_id else None,
                            evidence_type="explicit",
                        )
                    ],
                ),
                actor="user",
            )
        await self._store.audit(
            "suggestion_accepted" if accept else "suggestion_rejected",
            actor="user",
            detail={"suggestion_id": str(suggestion_id)},
        )
        return {"id": str(suggestion_id), "accepted": accept}

    async def set_prospective_state(self, item_id: uuid.UUID, state: str) -> MemoryItemRead:
        item = await self._repository.get(item_id)
        if item is None:
            raise MemoryNotFoundError("Воспоминание не найдено.")
        metadata = dict(item.metadata_json or {})
        details = dict(metadata.get("details", {}))
        details["task_state"] = state
        metadata["details"] = details
        updated = await self._repository.update(item_id, {"metadata_json": metadata})
        await self._store.audit(
            "status_changed", item_id=item_id, actor="user", detail={"task_state": state}
        )
        self._bus.publish("memory.item.updated", {"id": str(item_id), "task_state": state})
        return MemoryItemRead.model_validate(updated)

    async def audit_log(self, item_id: uuid.UUID | None = None) -> list[dict[str, Any]]:
        rows = await self._store.audit_log(item_id)
        return [
            {
                "id": str(row.id),
                "item_id": str(row.item_id) if row.item_id else None,
                "action": row.action,
                "actor": row.actor,
                "source": row.source,
                "detail": row.detail_json,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]

    async def jobs(self, status: str | None = None) -> list[dict[str, Any]]:
        rows = await self._store.list_jobs(status=status)
        return [
            {
                "id": str(row.id),
                "kind": row.kind,
                "status": row.status,
                "attempts": row.attempts,
                "run_after": row.run_after.isoformat(),
                "last_error": row.last_error,
                "result": row.result_json,
            }
            for row in rows
        ]

    async def runs(self) -> list[dict[str, Any]]:
        rows = await self._store.runs()
        return [
            {
                "id": str(row.id),
                "status": row.status,
                "stats": row.stats_json,
                "started_at": row.started_at.isoformat(),
                "finished_at": row.finished_at.isoformat() if row.finished_at else None,
                "error": row.error,
            }
            for row in rows
        ]

    # --- Экспорт / импорт / полное удаление --------------------------------

    async def export_memory(self) -> dict[str, Any]:
        items = await self._repository.list(limit=10_000, include_expired=True)
        exported = []
        for item in items:
            detail = await self.get(item.id)
            exported.append(
                {
                    **MemoryItemRead.model_validate(item).model_dump(mode="json"),
                    "sources": [
                        source.model_dump(mode="json")
                        for source in (detail.sources if detail else [])
                    ],
                    "relations": [
                        relation.model_dump(mode="json")
                        for relation in (detail.relations if detail else [])
                    ],
                }
            )
        return {"version": 1, "exported_at": utcnow().isoformat(), "items": exported}

    async def import_memory(self, data: dict[str, Any]) -> dict[str, int]:
        if data.get("version") != 1 or not isinstance(data.get("items"), list):
            from companion.memory.errors import MemoryValidationError

            raise MemoryValidationError("Неподдерживаемый формат импорта.")
        stats = {"imported": 0, "duplicates": 0, "invalid": 0, "relations": 0}
        id_map: dict[str, uuid.UUID] = {}
        for raw in data["items"]:
            try:
                payload = MemoryItemCreate.model_validate(
                    {key: raw[key] for key in MemoryItemCreate.model_fields if key in raw}
                )
                item = await self.create(payload, actor="import")
                id_map[str(raw.get("id", ""))] = item.id
                stats["imported"] += 1
            except MemoryDuplicateError:
                stats["duplicates"] += 1
            except Exception:
                stats["invalid"] += 1
        for raw in data["items"]:
            source = id_map.get(str(raw.get("id", "")))
            if source is None:
                continue
            for relation in raw.get("relations", []):
                target = id_map.get(str(relation.get("target_item_id", "")))
                if target is None or target == source:
                    continue
                try:
                    await self.add_relation(
                        source,
                        MemoryRelationCreate(
                            target_id=target,
                            relation_type=relation.get("relation_type", "related_to"),
                        ),
                    )
                    stats["relations"] += 1
                except Exception:
                    logger.warning(
                        "Не удалось импортировать связь %s -> %s",
                        source,
                        target,
                        exc_info=True,
                    )
        return stats

    async def forget_all(self) -> int:
        items = await self._repository.list(limit=10_000, include_expired=True)
        count = 0
        for item in items:
            if await self.delete(item.id):
                count += 1
        diary = await self._store.clear_diary()
        await self._store.purge_derived()
        await self._store.audit(
            "purge_all", actor="user", detail={"count": count, "diary": diary}
        )
        return count

