"""Гибридное извлечение: SQLite FTS5 + локальные embeddings + RRF.

Интерфейс ``MemoryRetriever`` сохраняется: ChatService и MemoryService не зависят
от конкретного алгоритма. При недоступности embeddings работает только FTS5,
при ошибке FTS — локальная эвристика по кандидатам.
"""

import json
import logging
import math
import re
from typing import Protocol

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.memory.embeddings import EmbeddingProvider
from companion.memory.models import MemoryItem
from companion.memory.repository import MemoryRepository
from companion.memory.store import MemoryStore
from companion.schemas.memory import MemoryContextItem, MemorySourceRead

logger = logging.getLogger(__name__)

TYPE_PRIORITY = {
    "core": 0.06,
    "working": 0.035,
    "prospective": 0.025,
    "semantic": 0.02,
    "episodic": 0.015,
    "procedural": 0.015,
}


class MemoryRetriever(Protocol):
    async def retrieve(
        self, *, query: str, session_id, limit: int
    ) -> list[MemoryContextItem]: ...


def _tokens(text: str) -> set[str]:
    return {term for term in re.findall(r"[\w-]{3,}", text.lower())}


def _cosine(left: list[float], right: list[float]) -> float:
    if len(left) != len(right) or not left:
        return 0.0
    dot = sum(a * b for a, b in zip(left, right))
    norm_a = math.sqrt(sum(a * a for a in left))
    norm_b = math.sqrt(sum(b * b for b in right))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0


class HybridRetriever:
    def __init__(
        self,
        repository: MemoryRepository,
        store: MemoryStore,
        settings: Settings,
        embeddings: EmbeddingProvider,
    ) -> None:
        self._repository = repository
        self._store = store
        self._settings = settings
        self._embeddings = embeddings

    async def retrieve(
        self, *, query: str, session_id, limit: int
    ) -> list[MemoryContextItem]:
        candidates = await self._repository.candidates(
            session_id, self._settings.memory_context_candidate_limit
        )
        if not candidates:
            return []
        by_id = {str(item.id): item for item in candidates}
        terms = _tokens(query)

        fts_ids = await self._fts(query, terms)
        dense_ids = await self._dense(query, by_id)
        fused = self._rrf(fts_ids, dense_ids)
        if not fused:
            fused = self._lexical(terms, candidates)

        # Core Memory всегда присутствует, даже без совпадения с запросом.
        for item in candidates:
            if item.kind == "core":
                fused.setdefault(str(item.id), 0.5)

        ranked = sorted(fused.items(), key=lambda pair: -pair[1])
        chosen: list[tuple[MemoryItem, float]] = []
        seen_tokens: list[set[str]] = []
        for item_id, score in ranked:
            item = by_id.get(item_id)
            if item is None:
                continue
            tokens = _tokens(f"{item.title or ''} {item.content}")
            if any(self._jaccard(tokens, other) > 0.92 for other in seen_tokens):
                continue  # разнообразие: не возвращаем почти одинаковые записи
            seen_tokens.append(tokens)
            chosen.append((item, score))
            if len(chosen) >= limit:
                break

        items: list[MemoryContextItem] = []
        for item, score in chosen:
            sources = [
                MemorySourceRead.model_validate(source)
                for source in await self._repository.sources(item.id)
            ]
            items.append(
                MemoryContextItem(
                    id=item.id,
                    kind=item.kind,
                    title=item.title,
                    content=item.content,
                    importance=item.importance,
                    confidence=item.confidence,
                    sources=sources,
                    score=round(score, 6),
                    details=(item.metadata_json or {}).get("details", {}),
                )
            )
        return items

    async def _fts(self, query: str, terms: set[str]) -> list[str]:
        if not terms:
            return []
        fts_query = " OR ".join(f'"{term}"' for term in sorted(terms))
        try:
            ids = await self._store.fts_search(
                fts_query, self._settings.memory_search_fts_limit
            )
            return ids
        except Exception:
            logger.warning("FTS5 недоступен, используется резервный поиск", exc_info=True)
            # Резерв: LIKE по тем же кандидатам, что использовал этап I.
            return []

    async def _dense(
        self, query: str, candidates: dict[str, MemoryItem]
    ) -> list[str]:
        if (
            self._embeddings is None
            or not self._settings.memory_embedding_enabled
            or not self._embeddings.model
        ):
            return []
        try:
            vectors = await self._embeddings.embed([query])
            if not vectors:
                return []
            query_vector = vectors[0]
            rows = await self._store.embeddings(self._embeddings.model)
            scores: list[tuple[str, float]] = []
            for row in rows:
                item = candidates.get(str(row.memory_item_id))
                if item is None:
                    continue
                try:
                    vector = json.loads(row.vector)
                except (TypeError, ValueError):
                    continue
                scores.append((str(row.memory_item_id), _cosine(query_vector, vector)))
            scores.sort(key=lambda pair: -pair[1])
            return [item_id for item_id, score in scores if score > 0.01][
                : self._settings.memory_search_dense_limit
            ]
        except Exception:
            logger.warning("Семантический поиск недоступен", exc_info=True)
            return []

    def _rrf(self, fts_ids: list[str], dense_ids: list[str]) -> dict[str, float]:
        k = self._settings.memory_search_rrf_k
        fused: dict[str, float] = {}
        for ranking in (fts_ids, dense_ids):
            for rank, item_id in enumerate(ranking, start=1):
                fused[item_id] = fused.get(item_id, 0.0) + 1.0 / (k + rank)
        return fused

    @staticmethod
    def _lexical(terms: set[str], candidates: list[MemoryItem]) -> dict[str, float]:
        """Резерв без FTS/embeddings: совпадение слов + важность + свежесть."""
        now = utcnow()
        fused: dict[str, float] = {}
        for item in candidates:
            text = " ".join(
                part for part in (item.title, item.summary, item.content) if part
            ).lower()
            hits = sum(1 for term in terms if term in text)
            if not hits and item.kind != "core":
                continue
            age = max(0.0, (now - item.updated_at).total_seconds() / 86400)
            fused[str(item.id)] = hits + item.importance * 0.25 + 1 / (1 + age / 30) * 0.1
        return fused

    @staticmethod
    def _jaccard(left: set[str], right: set[str]) -> float:
        if not left or not right:
            return 0.0
        return len(left & right) / len(left | right)
