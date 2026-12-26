"""Sleep Engine: идемпотентная консолидация накопленной памяти.

Не переписывает историю и не меняет личность: дубликаты помечаются superseded,
неподтверждённые факты повышаются до active только при нескольких источниках,
Core Memorychanging только через предложение с подтверждением пользователя.
"""

import hashlib
import logging
import uuid
from collections import defaultdict
from datetime import timedelta
from typing import Any

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.llm.protocol import LLMProvider
from companion.memory.dedup import (
    DedupComparisonError,
    LlmDeduplicator,
    make_dedup_key,
    similarity,
)
from companion.memory.events import MemoryEventBus
from companion.memory.repository import MemoryRepository
from companion.memory.store import MemoryStore

logger = logging.getLogger(__name__)


class Consolidator:
    def __init__(
        self,
        repository: MemoryRepository,
        store: MemoryStore,
        bus: MemoryEventBus,
        *,
        provider: LLMProvider | None = None,
        settings: Settings | None = None,
    ) -> None:
        self._repository = repository
        self._store = store
        self._bus = bus
        self._provider = provider
        self._settings = settings
        self._llm: LlmDeduplicator | None = None
        if (
            provider is not None
            and settings is not None
            and settings.memory_consolidation_llm_dedup_enabled
        ):
            self._llm = LlmDeduplicator(
                provider,
                timeout=settings.memory_consolidation_llm_dedup_timeout,
            )

    async def consolidate(self) -> dict[str, Any]:
        items = await self._repository.list(limit=500, include_expired=True)
        active = [item for item in items if item.status in ("active", "candidate")]
        signature = hashlib.sha256(
            "|".join(f"{item.id}:{item.updated_at.isoformat()}" for item in active).encode()
        ).hexdigest()
        run = await self._store.start_run(signature)
        if run is None:
            return {"skipped": True, "reason": "unchanged_input"}

        stats: dict[str, Any] = {
            "duplicates": 0,
            "llm_compared": 0,
            "llm_duplicates": 0,
            "promoted": 0,
            "archived_working": 0,
            "core_suggestions": 0,
            "reindexed": 0,
        }
        changed: set[uuid.UUID] = set()
        try:
            await self._merge_duplicates(active, stats, changed)
            await self._promote_facts(active, stats, changed)
            await self._archive_stale_working(active, stats, changed)
            await self._suggest_core(active, stats)
            for item_id in changed:
                item = await self._repository.get(item_id)
                if item is None:
                    continue
                await self._store.fts_upsert(
                    item_id,
                    item.title or "",
                    item.content,
                    item.summary or "",
                    (item.metadata_json or {}).get("tags", []),
                )
                await self._store.enqueue(
                    "embed_item",
                    {"item_id": str(item_id)},
                    key=f"embed:{item_id}",
                )
                stats["reindexed"] += 1
            await self._store.finish_run(run.id, stats)
            await self._store.audit(
                "consolidation",
                actor="system",
                source="sleep_engine",
                detail={"run_id": str(run.id), **stats},
            )
            self._bus.publish(
                "memory.consolidation.completed", {"run_id": str(run.id), **stats}
            )
            return stats
        except Exception as exc:
            await self._store.finish_run(run.id, stats, error=str(exc)[:2000])
            self._bus.publish(
                "memory.consolidation.failed", {"run_id": str(run.id), "error": str(exc)[:500]}
            )
            raise

    async def _merge_duplicates(
        self, items: list, stats: dict[str, Any], changed: set[uuid.UUID]
    ) -> None:
        superseded: set[uuid.UUID] = set()
        groups: dict[str, list] = defaultdict(list)
        for item in items:
            if item.kind not in ("semantic", "procedural", "episodic"):
                continue
            # Факты глобальны: одинаковое содержание из разных разговоров — дубликат.
            key = make_dedup_key(item.kind, item.content, None)
            groups[key].append(item)
        for group in groups.values():
            if len(group) < 2:
                continue
            group.sort(key=lambda item: (item.confidence, item.importance), reverse=True)
            keeper = group[0]
            for duplicate in group[1:]:
                if duplicate.status == "superseded" or duplicate.id in superseded:
                    continue
                await self._supersede_duplicate(
                    keeper,
                    duplicate,
                    detail={"action": "duplicate_superseded"},
                    relation_confidence=0.9,
                    stats=stats,
                    changed=changed,
                )
                superseded.add(duplicate.id)
        await self._merge_llm_duplicates(items, stats, changed, superseded)
        # Убираем поглощённые записи, чтобы promotion не трогал устаревшие объекты.
        if superseded:
            items[:] = [item for item in items if item.id not in superseded]

    async def _supersede_duplicate(
        self,
        keeper: Any,
        duplicate: Any,
        *,
        detail: dict[str, Any],
        relation_confidence: float,
        stats: dict[str, Any],
        changed: set[uuid.UUID],
    ) -> None:
        # Источники дубля сохраняем у keeper: повторные подтверждения из
        # разных сессий должны позволять поднять candidate до active.
        await self._repository.copy_sources(duplicate.id, keeper.id)
        await self._repository.update(duplicate.id, {"status": "superseded"})
        await self._store.fts_delete(duplicate.id)
        try:
            await self._repository.add_relation(
                keeper.id, duplicate.id, "supersedes", relation_confidence
            )
        except Exception:
            pass  # связь уже существует — идемпотентность
        await self._store.audit(
            "consolidation",
            item_id=duplicate.id,
            detail={**detail, "keeper": str(keeper.id)},
        )
        stats["duplicates"] += 1
        changed.add(duplicate.id)

    @staticmethod
    def _item_rank(item: Any) -> tuple[float, float]:
        return (item.confidence, item.importance)

    async def _resolve_dedup_model(self) -> str | None:
        if self._settings is None or self._provider is None:
            return None
        configured = (
            self._settings.memory_consolidation_llm_dedup_model.strip()
            or self._settings.memory_extraction_model.strip()
        )
        if configured:
            return configured
        try:
            models = await self._provider.list_models()
        except Exception:
            logger.warning(
                "Не удалось получить список моделей Ollama для LLM-дедупликации",
                exc_info=True,
            )
            return None
        for item in models:
            name = item.get("name") if isinstance(item, dict) else None
            if name and "embed" not in str(name).lower():
                return str(name)
        return None

    async def _merge_llm_duplicates(
        self,
        items: list,
        stats: dict[str, Any],
        changed: set[uuid.UUID],
        superseded: set[uuid.UUID],
    ) -> None:
        if self._llm is None or self._settings is None:
            return
        min_similarity = self._settings.memory_consolidation_llm_dedup_min_similarity
        max_pairs = self._settings.memory_consolidation_llm_dedup_max_pairs
        min_confidence = self._settings.memory_consolidation_llm_dedup_min_confidence
        if min_similarity <= 0 or max_pairs <= 0:
            return
        candidates = [
            item
            for item in items
            if item.kind in ("semantic", "procedural")
            and item.status in ("active", "candidate")
            and item.id not in superseded
        ]
        pairs: list[tuple[float, Any, Any]] = []
        for index, first in enumerate(candidates):
            for second in candidates[index + 1 :]:
                if first.kind != second.kind:
                    continue
                score = similarity(first.content, second.content)
                if score >= min_similarity:
                    pairs.append((score, first, second))
        if not pairs:
            return
        pairs.sort(key=lambda entry: entry[0], reverse=True)
        model = await self._resolve_dedup_model()
        if not model:
            return
        for score, left, right in pairs[:max_pairs]:
            if left.id in superseded or right.id in superseded:
                continue
            if self._item_rank(left) >= self._item_rank(right):
                keeper, duplicate = left, right
            else:
                keeper, duplicate = right, left
            try:
                decision = await self._llm.compare(
                    keeper.content, duplicate.content, model
                )
            except DedupComparisonError:
                # LLM недоступна или ответ невалиден: остальные пары не пробуем.
                break
            stats["llm_compared"] += 1
            if not decision.same_fact or decision.confidence < min_confidence:
                continue
            await self._supersede_duplicate(
                keeper,
                duplicate,
                detail={
                    "action": "duplicate_superseded",
                    "method": "llm",
                    "similarity": round(score, 3),
                    "confidence": decision.confidence,
                },
                relation_confidence=decision.confidence,
                stats=stats,
                changed=changed,
            )
            superseded.add(duplicate.id)
            stats["llm_duplicates"] += 1

    async def _promote_facts(
        self, items: list, stats: dict[str, Any], changed: set[uuid.UUID]
    ) -> None:
        for item in items:
            if item.kind != "semantic" or item.status != "candidate":
                continue
            sources = await self._repository.sources(item.id)
            if len(sources) < 2 or item.confidence < 0.5:
                continue
            await self._repository.update(
                item.id,
                {
                    "status": "active",
                    "confidence": min(1.0, item.confidence + 0.1),
                },
            )
            await self._store.audit(
                "consolidation", item_id=item.id, detail={"action": "multi_source_promotion"}
            )
            stats["promoted"] += 1
            changed.add(item.id)

    async def _archive_stale_working(
        self, items: list, stats: dict[str, Any], changed: set[uuid.UUID]
    ) -> None:
        now = utcnow()
        for item in items:
            if item.kind != "working" or item.status != "active":
                continue
            expired = item.expires_at is not None and item.expires_at < now
            stale = (now - item.updated_at) > timedelta(days=7)
            if not (expired or stale):
                continue
            await self._repository.update(item.id, {"status": "archived"})
            await self._store.fts_delete(item.id)
            await self._store.audit(
                "consolidation", item_id=item.id, detail={"action": "working_archived"}
            )
            stats["archived_working"] += 1
            changed.add(item.id)

    async def _suggest_core(self, _items: list, stats: dict[str, Any]) -> None:
        # Повторно читаем записи: консолидация могла изменить статус/уверенность.
        items = await self._repository.list(limit=500, include_expired=True)
        pending = await self._store.suggestions("pending", limit=500)
        existing = {
            (suggestion.target, str(suggestion.payload_json.get("content")))
            for suggestion in pending
        }
        for item in items:
            if item.kind != "semantic" or item.status != "active":
                continue
            if item.importance < 0.9 or item.confidence < 0.8:
                continue
            if len(await self._repository.sources(item.id)) < 2:
                continue
            key = ("core", item.content)
            if key in existing:
                continue
            await self._store.add_suggestion(
                "core",
                {
                    "content": item.content,
                    "title": item.title,
                    "source_item_id": str(item.id),
                    "reason": "Несколько источников подтверждают важный факт.",
                },
                item_id=item.id,
            )
            existing.add(key)
            stats["core_suggestions"] += 1
