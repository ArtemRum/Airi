"""WebSocket чата: текст, голос, прерывание и подтверждение воспроизведения."""

import asyncio
import json
import logging
import uuid

from fastapi import APIRouter, Depends, WebSocket
from pydantic import ValidationError

from companion.api.deps import (
    get_ws_chat_service,
    get_ws_memory_bus,
    get_ws_memory_service,
    get_ws_persona_bus,
    get_ws_persona_service,
    get_ws_profile_service,
    get_ws_voice_manager,
)
from companion.db.repositories import MessageRepository
from companion.memory.events import MemoryEventBus
from companion.memory.protocol import MemoryEngine
from companion.persona.events import PersonaEventBus
from companion.persona.protocol import TurnContext, TurnObservation
from companion.persona.service import PersonaService
from companion.schemas.chat import ChatSendRequest
from companion.schemas.events import (
    ChatCompleted,
    ChatError,
    ChatErrorPayload,
    ChatInterrupted,
    ChatInterruptedPayload,
    ChatInterruptRequest,
    ChatStarted,
    PlaybackAckRequest,
    VoicePlaybackFinished,
    VoicePlaybackFinishedPayload,
    VoiceUnavailable,
    VoiceUnavailablePayload,
)
from companion.services.chat import ChatService, to_error_event
from companion.services.profile import ProfileService
from companion.voice.errors import VoiceError
from companion.voice.manager import VoiceManager
from companion.voice.services.playback_tracker import PlaybackTracker
from companion.voice.services.voice_output import EventWriter, VoiceOperation
from companion.voice.speech.behavior import SpeechBehavior

router = APIRouter(prefix="/api/v1")
logger = logging.getLogger(__name__)

Incoming = ChatSendRequest | ChatInterruptRequest | PlaybackAckRequest


def _error(request_id: uuid.UUID, code: str, message: str) -> dict:
    return ChatError(
        request_id=request_id,
        payload=ChatErrorPayload(code=code, message=message),
    ).model_dump(mode="json")


def _parse(raw: str) -> Incoming:
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Ожидается JSON-объект.")
    match data.get("type"):
        case "chat.send":
            return ChatSendRequest.model_validate(data)
        case "chat.interrupt":
            return ChatInterruptRequest.model_validate(data)
        case "voice.playback.ack":
            return PlaybackAckRequest.model_validate(data)
        case _:
            raise ValueError("Неизвестный тип события.")


class ActiveOperation:
    """Одна активная генерация на соединение."""

    def __init__(
        self,
        *,
        request: ChatSendRequest,
        service: ChatService,
        messages: MessageRepository,
        writer: EventWriter,
        manager: VoiceManager,
        profiles: ProfileService,
        memory: MemoryEngine | None = None,
        persona: PersonaService | None = None,
    ) -> None:
        self.request = request
        self.request_id = request.request_id
        self._service = service
        self._messages = messages
        self._writer = writer
        self._manager = manager
        self._profiles = profiles
        self._memory = memory
        self._persona = persona
        voice_profile_id = (
            request.voice_settings.profile_id if request.voice_settings is not None else "standard"
        )
        self._voice_profile_id = voice_profile_id
        self._behavior = SpeechBehavior(
            manager.config,
            manager.get_filler_library(voice_profile_id),
            manager.metrics,
        )
        self._metrics_finished = False
        self._voice: VoiceOperation | None = None
        self._tracker: PlaybackTracker | None = None
        self._assistant_id: uuid.UUID | None = None
        self._user_id: uuid.UUID | None = None
        self.interrupted = False
        self.done = asyncio.Event()
        self.task: asyncio.Task | None = None

    @property
    def is_voice(self) -> bool:
        return self._voice is not None

    def start(self) -> None:
        self._manager.begin_activity()
        self.task = asyncio.create_task(self._run_with_activity())

    async def _run_with_activity(self) -> None:
        try:
            await self._run()
        finally:
            self._manager.end_activity()

    async def _on_progress(self, text: str) -> None:
        if self._assistant_id is not None:
            await self._messages.set_status(self._assistant_id, "pending", text)

    def _finish_metrics(self, *, interrupted: bool) -> None:
        if self._metrics_finished:
            return
        self._metrics_finished = True
        self._behavior.metrics.finish_operation(interrupted=interrupted)

    async def _run(self) -> None:
        response_mode = self.request.response_mode
        tts = self._manager.tts
        if response_mode == "voice":
            tts_available = False
            if tts is not None:
                try:
                    tts_available = await tts.health_check()
                except Exception:
                    logger.exception("TTS health check failed before voice response")

            if not tts_available:
                await self._writer.event(
                    VoiceUnavailable(
                        request_id=self.request_id,
                        payload=VoiceUnavailablePayload(
                            code="TTS_NOT_CONFIGURED",
                            message=self._manager.tts_error
                            or "Локальный TTS недоступен. Проверьте запуск и повторите запрос.",
                        ),
                    )
                )
                response_mode = "text"

        if response_mode == "voice" and tts is not None:
            # Reconcile profile signatures/filler manifests before constructing the
            # operation's per-profile library. This also catches a custom profile
            # overwritten under the same ID while the backend remained running.
            if hasattr(tts, "list_voice_profiles"):
                try:
                    await tts.list_voice_profiles()  # type: ignore[attr-defined]
                except Exception:
                    logger.warning("Could not refresh voice profiles before speech", exc_info=True)
            self._behavior = SpeechBehavior(
                self._manager.config,
                self._manager.get_filler_library(self._voice_profile_id),
                self._manager.metrics,
            )

        if response_mode == "voice" and tts is not None:
            profile = await self._profiles.get()
            voice_settings: dict[str, object] = {
                "speed": self._manager.config.tts_speed,
                "volume": self._manager.config.tts_volume,
                "voice_description": profile.voice_description,
                "voice_profile_id": (self._voice_profile_id),
            }
            if self.request.voice_settings is not None:
                voice_settings.update(
                    self.request.voice_settings.model_dump(exclude={"profile_id"})
                )
                voice_settings["voice_profile_id"] = self._voice_profile_id

            self._tracker = PlaybackTracker()
            self._voice = VoiceOperation(
                request_id=self.request_id,
                writer=self._writer,
                tts=tts,
                tracker=self._tracker,
                config=self._manager.config,
                behavior=self._behavior,
                on_progress=self._on_progress,
                settings=voice_settings,
            )
            self._voice.start()

        events = self._service.generate(
            request_id=self.request_id,
            session_id=self.request.session_id,
            content=self.request.content,
            model=self.request.model,
            response_mode=response_mode,
            voice=self._voice,
        )
        completed_event: ChatCompleted | None = None
        try:
            async for event in events:
                if isinstance(event, ChatStarted):
                    self._assistant_id = event.payload.assistant_message_id
                    self._user_id = event.payload.user_message_id
                if isinstance(event, ChatCompleted) and self._voice is not None:
                    # LLM уже закончила, но все голосовые события должны уйти первыми
                    completed_event = event
                    continue
                await self._writer.event(event)

            if self._voice is not None:
                await self._voice.finish_generation()
                if completed_event is not None:
                    await self._writer.event(completed_event)
                if not self.interrupted:
                    await self._voice.wait_completion()
                if not self.interrupted and self._assistant_id is not None:
                    spoken = self._voice.spoken_text
                    await self._messages.set_status(self._assistant_id, "completed", spoken)
                    if self._memory is not None:
                        try:
                            # Голосовой ход финализируется здесь один раз, после ACK
                            # всех сегментов: spoken_text уже окончателен.
                            await self._memory.record_turn(
                                turn_id=self.request_id,
                                session_id=self.request.session_id,
                                user_message_id=self._user_id or self._assistant_id,
                                assistant_message_id=self._assistant_id,
                                user_content=self.request.content,
                                assistant_content=spoken,
                                response_mode="voice",
                                model=self.request.model,
                            )
                        except Exception:
                            logger.warning(
                                "Не удалось передать голосовой ход в память", exc_info=True
                            )
                    if self._persona is not None:
                        snapshot = getattr(self._voice, "persona_snapshot", None)
                        if snapshot is not None:
                            try:
                                await self._persona.finalize_turn(
                                    TurnContext(
                                        session_id=self.request.session_id,
                                        user_message=self.request.content,
                                        assistant_text=spoken,
                                        response_mode="voice",
                                    ),
                                    snapshot,
                                )
                                await self._persona.observe_turn(
                                    TurnObservation(
                                        turn_id=self.request_id,
                                        session_id=self.request.session_id,
                                        user_message=self.request.content,
                                        assistant_text=spoken,
                                        response_mode="voice",
                                    )
                                )
                            except Exception:
                                logger.warning(
                                    "Не удалось завершить голосовой ход Persona Engine",
                                    exc_info=True,
                                )
                    await self._writer.event(
                        VoicePlaybackFinished(
                            request_id=self.request_id,
                            payload=VoicePlaybackFinishedPayload(
                                message_id=self._assistant_id,
                                spoken_text=spoken,
                            ),
                        )
                    )
            self._finish_metrics(interrupted=False)
            self.done.set()
        except asyncio.CancelledError:
            if self._voice is not None:
                await self._voice.stop()
            await self._finalize_interrupted()
            self._finish_metrics(interrupted=True)
            self.done.set()
            raise
        except Exception as exc:
            if self._voice is not None:
                await self._voice.stop()

            if self._assistant_id is not None:
                partial = self._voice.spoken_text if self._voice else ""
                await self._messages.fail(self._assistant_id, partial)

            if isinstance(exc, VoiceError):
                error_event = ChatError(
                    request_id=self.request_id,
                    payload=ChatErrorPayload(
                        code=exc.code,
                        message=str(exc) or exc.code,
                    ),
                )
            else:
                error_event = to_error_event(self.request_id, exc)

            await self._writer.event(error_event)
            self._finish_metrics(interrupted=True)
            self.done.set()
        finally:
            await asyncio.shield(events.aclose())

    async def ack(self, segment_id: str) -> None:
        if self._voice is not None and not self.interrupted:
            await self._voice.ack(segment_id)

    async def interrupt(self) -> None:
        if self.interrupted or self.done.is_set():
            return  # идемпотентность
        self.interrupted = True
        await self._stop_tasks()
        await self._finalize_interrupted()
        await self._writer.event(
            ChatInterrupted(
                request_id=self.request_id,
                payload=ChatInterruptedPayload(
                    message_id=self._assistant_id or uuid.uuid4(),
                    spoken_text=self._voice.spoken_text if self._voice else "",
                ),
            )
        )
        self._finish_metrics(interrupted=True)
        self.done.set()

    async def cancel(self) -> None:
        """Отключение клиента: отменить всё и зафиксировать произнесённое."""
        if self.done.is_set():
            return
        self.interrupted = True
        await self._stop_tasks()
        await self._finalize_interrupted()
        self._finish_metrics(interrupted=True)
        self.done.set()

    async def _stop_tasks(self) -> None:
        if self._voice is not None:
            await self._voice.stop()
        if self.task is not None and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    async def _finalize_interrupted(self) -> None:
        if self._assistant_id is not None:
            spoken = self._voice.spoken_text if self._voice else ""
            await self._messages.set_status(self._assistant_id, "interrupted", spoken)


@router.websocket("/ws")
async def chat_websocket(
    websocket: WebSocket,
    service: ChatService = Depends(get_ws_chat_service),
    manager: VoiceManager = Depends(get_ws_voice_manager),
    profiles: ProfileService = Depends(get_ws_profile_service),
    memory: MemoryEngine = Depends(get_ws_memory_service),
    bus: MemoryEventBus = Depends(get_ws_memory_bus),
    persona: PersonaService = Depends(get_ws_persona_service),
    persona_bus: PersonaEventBus = Depends(get_ws_persona_bus),
) -> None:
    await websocket.accept()
    writer = EventWriter(websocket)

    async def forward_events(bus_instance: MemoryEventBus | PersonaEventBus) -> None:
        async with bus_instance.subscribe() as queue:
            while True:
                event = await queue.get()
                await writer.event(event)

    memory_forwarder = asyncio.create_task(forward_events(bus))
    persona_forwarder = asyncio.create_task(forward_events(persona_bus))
    messages = MessageRepository(websocket.app.state.database)
    incoming: asyncio.Queue[tuple[str, str | None] | None] = asyncio.Queue()
    disconnected = asyncio.Event()

    async def receive_loop() -> None:
        try:
            while True:
                message = await websocket.receive()
                if message["type"] == "websocket.disconnect":
                    break
                text = message.get("text")
                if text is not None:
                    incoming.put_nowait(("text", text))
        except Exception:
            pass
        finally:
            disconnected.set()
            incoming.put_nowait(None)

    receiver = asyncio.create_task(receive_loop())
    active: ActiveOperation | None = None
    pending: tuple[str, str | None] | None = None

    async def next_message() -> tuple[str, str | None] | None:
        nonlocal pending
        if pending is not None:
            value = pending
            pending = None
            return value
        return await incoming.get()

    try:
        while True:
            message = await next_message()
            if message is None:
                break
            _, raw = message
            if raw is None:
                continue

            try:
                request = _parse(raw)
            except (json.JSONDecodeError, ValidationError, ValueError) as exc:
                await writer.event(_error(uuid.uuid4(), "INVALID_MESSAGE", str(exc)))
                continue

            if isinstance(request, ChatSendRequest):
                if active is not None and not active.done.is_set():
                    await writer.event(
                        _error(request.request_id, "SESSION_BUSY", "Уже идёт генерация ответа.")
                    )
                    continue
                active = ActiveOperation(
                    request=request,
                    service=service,
                    messages=messages,
                    writer=writer,
                    manager=manager,
                    profiles=profiles,
                    memory=memory,
                    persona=persona,
                )
                active.start()
            elif isinstance(request, ChatInterruptRequest):
                if active is not None and active.request_id == request.request_id:
                    await active.interrupt()
                    active = None
            elif isinstance(request, PlaybackAckRequest):
                if active is not None and active.request_id == request.request_id:
                    await active.ack(request.payload.segment_id)

            while active is not None and not active.done.is_set():
                get_task = asyncio.create_task(incoming.get())
                watcher = asyncio.create_task(disconnected.wait())
                done, _ = await asyncio.wait(
                    {active.task, get_task, watcher},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                watcher.cancel()

                if disconnected.is_set():
                    if not get_task.done():
                        get_task.cancel()
                    await active.cancel()
                    return

                if active.task in done:
                    if not get_task.done():
                        get_task.cancel()
                    try:
                        await active.task
                    except asyncio.CancelledError:
                        pass
                    except Exception as exc:
                        await writer.event(to_error_event(active.request_id, exc))
                    active = None
                    break

                if get_task in done:
                    received = get_task.result()
                    if received is None:
                        await active.cancel()
                        return
                    pending = received
                    break
    finally:
        if active is not None and not active.done.is_set():
            await active.cancel()
        receiver.cancel()
        memory_forwarder.cancel()
        persona_forwarder.cancel()
        await asyncio.gather(receiver, memory_forwarder, persona_forwarder, return_exceptions=True)
