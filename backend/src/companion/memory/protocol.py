"""Контракт Memory Engine. ChatService зависит только от этого интерфейса."""

from __future__ import annotations

import uuid
from typing import Protocol

from companion.memory.context import MemoryContext
from companion.schemas.memory import (
    MemoryItemCreate,
    MemoryItemDetail,
    MemoryItemRead,
    MemoryItemUpdate,
    MemoryRelationCreate,
    MemoryRelationRead,
)


class MemoryEngine(Protocol):
    """Хранение, извлечение и подготовка контекста. LLM не управляет БД напрямую."""

    async def create(self, payload: MemoryItemCreate) -> MemoryItemRead: ...

    async def get(self, item_id: uuid.UUID) -> MemoryItemDetail | None: ...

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
    ) -> list[MemoryItemRead]: ...

    async def update(
        self, item_id: uuid.UUID, payload: MemoryItemUpdate
    ) -> MemoryItemRead: ...

    async def delete(self, item_id: uuid.UUID) -> bool: ...

    async def add_relation(
        self, item_id: uuid.UUID, payload: MemoryRelationCreate
    ) -> MemoryRelationRead: ...

    async def list_relations(self, item_id: uuid.UUID) -> list[MemoryRelationRead]: ...

    async def delete_relation(self, relation_id: uuid.UUID) -> bool: ...

    async def build_context(
        self,
        *,
        query: str,
        session_id: uuid.UUID,
        token_budget: int | None = None,
        max_items: int | None = None,
    ) -> MemoryContext: ...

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
    ) -> None: ...
