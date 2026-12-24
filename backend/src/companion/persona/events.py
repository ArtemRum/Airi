"""Шина событий Persona Engine для существующего WebSocket-канала."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

PERSONA_EVENTS = (
    "persona.identity.updated",
    "persona.state.updated",
    "persona.traits.updated",
    "persona.proposal.created",
    "persona.proposal.resolved",
    "persona.initiative.updated",
)


class PersonaEventBus:
    def __init__(self) -> None:
        self._subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> None:
        if event_type not in PERSONA_EVENTS:
            return
        event = {"type": event_type, "payload": payload or {}}
        for queue in tuple(self._subscribers):
            queue.put_nowait(event)

    @asynccontextmanager
    async def subscribe(self) -> AsyncIterator[asyncio.Queue[dict[str, Any]]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers.add(queue)
        try:
            yield queue
        finally:
            self._subscribers.discard(queue)
