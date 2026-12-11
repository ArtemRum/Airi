"""WebSocket-канал чата: одно активное событие генерации на соединение."""

import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, WebSocket
from pydantic import ValidationError

from companion.api.deps import get_ws_chat_service
from companion.schemas.chat import ChatSendRequest
from companion.schemas.events import ChatError, ChatErrorPayload, ChatEvent
from companion.services.chat import ChatService, to_error_event

router = APIRouter(prefix="/api/v1")


def _error(request_id: uuid.UUID, code: str, message: str) -> dict:
    return ChatError(
        request_id=request_id,
        payload=ChatErrorPayload(code=code, message=message),
    ).model_dump(mode="json")


@router.websocket("/ws")
async def chat_websocket(
    websocket: WebSocket,
    service: ChatService = Depends(get_ws_chat_service),
) -> None:
    await websocket.accept()

    queue: asyncio.Queue[str | None] = asyncio.Queue()
    disconnected = asyncio.Event()

    async def receive_loop() -> None:
        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                text = message.get("text")
                if text is not None:
                    queue.put_nowait(text)
        except Exception:
            # отключение клиента или closing handshake
            pass
        finally:
            disconnected.set()
            queue.put_nowait(None)

    receiver = asyncio.create_task(receive_loop())
    generation: asyncio.Task | None = None

    async def run_generation(request: ChatSendRequest) -> None:
        events = service.generate(
            request_id=request.request_id,
            session_id=request.session_id,
            content=request.content,
            model=request.model,
        )
        try:
            async for event in events:
                await websocket.send_json(event.model_dump(mode="json"))
        finally:
            # закрываем генератор даже при отмене, чтобы статус в БД не завис
            await asyncio.shield(events.aclose())

    try:
        while True:
            raw = await queue.get()
            if raw is None:
                break

            try:
                request = ChatSendRequest.model_validate(json.loads(raw))
            except (json.JSONDecodeError, ValidationError) as exc:
                await websocket.send_json(
                    _error(uuid.uuid4(), "INVALID_MESSAGE", f"Некорректное сообщение: {exc}")
                )
                continue

            if generation is not None and not generation.done():
                await websocket.send_json(
                    _error(request.request_id, "SESSION_BUSY", "Уже идёт генерация ответа.")
                )
                continue

            generation = asyncio.create_task(run_generation(request))
            while True:
                watcher = asyncio.create_task(disconnected.wait())
                done, _ = await asyncio.wait(
                    {generation, watcher},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                watcher.cancel()

                if disconnected.is_set():
                    generation.cancel()
                    await asyncio.gather(generation, return_exceptions=True)
                    return

                if generation in done:
                    try:
                        await generation
                    except asyncio.CancelledError:
                        pass
                    except Exception as exc:
                        error_event: ChatEvent = to_error_event(request.request_id, exc)
                        await websocket.send_json(error_event.model_dump(mode="json"))
                    generation = None
                    break
    finally:
        if generation is not None and not generation.done():
            generation.cancel()
            await asyncio.gather(generation, return_exceptions=True)
        receiver.cancel()
        await asyncio.gather(receiver, return_exceptions=True)
