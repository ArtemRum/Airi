"""Оркестрация чата: история, контекст, потоковый ответ и сохранение результата."""

import asyncio
import logging
import uuid
import weakref
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Literal, Protocol

from companion.core.config import Settings
from companion.db.repositories import MessageRepository, SessionRepository
from companion.db.session import Database
from companion.llm.protocol import InvalidRequestError, LLMError, LLMProvider
from companion.memory.protocol import MemoryEngine
from companion.persona.protocol import (
    ConversationContext,
    PersonaEngine,
    PersonaSnapshot,
    TurnContext,
    TurnObservation,
    fallback_expression,
)
from companion.resources.coordinator import ActivityKind, ResourceCoordinator
from companion.schemas.events import (
    ChatCompleted,
    ChatCompletedPayload,
    ChatDelta,
    ChatDeltaPayload,
    ChatError,
    ChatErrorPayload,
    ChatEvent,
    ChatStarted,
    ChatStartedPayload,
)
from companion.services.history import compact_history
from companion.services.profile import ProfileService
from companion.voice.services.conversational_style import build_conversation_system_prompt
from companion.voice.services.emotion import Emotion
from companion.voice.services.tagged_text import TaggedSentenceBuffer

logger = logging.getLogger(__name__)


class VoiceSink(Protocol):
    """Минимальный контракт голосового вывода, не зависящий от WebSocket."""

    async def on_segment(
        self,
        text: str,
        emotion: Emotion = "neutral",
        delivery: str | None = None,
    ) -> str: ...

    @property
    def spoken_text(self) -> str: ...


class ChatFlowError(Exception):
    code = "CHAT_ERROR"


class SessionNotFoundError(ChatFlowError):
    code = "SESSION_NOT_FOUND"


class SessionBusyError(ChatFlowError):
    code = "SESSION_BUSY"


class MessageTooLongError(ChatFlowError):
    code = "MESSAGE_TOO_LONG"


def to_error_event(request_id: uuid.UUID, exc: BaseException) -> ChatError:
    """Преобразует любое исключение в событие chat.error."""
    if isinstance(exc, (ChatFlowError, LLMError)):
        code, message = exc.code, exc.message if isinstance(exc, LLMError) else str(exc)
    else:
        code, message = "GENERATION_FAILED", "Не удалось сформировать ответ."
    return ChatError(
        request_id=request_id,
        payload=ChatErrorPayload(code=code, message=message or code),
    )


class ChatService:
    def __init__(
        self,
        db: Database,
        provider: LLMProvider,
        settings: Settings,
        profiles: ProfileService | None = None,
        memory: MemoryEngine | None = None,
        persona: PersonaEngine | None = None,
        coordinator: ResourceCoordinator | None = None,
    ) -> None:
        self._sessions = SessionRepository(db)
        self._messages = MessageRepository(db)
        self._provider = provider
        self._settings = settings
        self._profiles = profiles
        self._memory = memory
        self._persona = persona
        self._coordinator = coordinator
        # Слабые ссылки: блокировка живёт, пока идёт генерация или ждёт очередь.
        self._locks: weakref.WeakValueDictionary[uuid.UUID, asyncio.Lock] = (
            weakref.WeakValueDictionary()
        )

    @asynccontextmanager
    async def _chat_activity(self) -> AsyncIterator[None]:
        if self._coordinator is None:
            yield
            return
        async with self._coordinator.foreground(ActivityKind.CHAT):
            yield

    async def generate(
        self,
        *,
        request_id: uuid.UUID,
        session_id: uuid.UUID,
        content: str,
        model: str,
        response_mode: Literal["text", "voice"] = "text",
        voice: VoiceSink | None = None,
    ) -> AsyncIterator[ChatEvent]:
        """Полный цикл генерации с учётом активности в ResourceCoordinator."""
        inner = self._generate(
            request_id=request_id,
            session_id=session_id,
            content=content,
            model=model,
            response_mode=response_mode,
            voice=voice,
        )
        try:
            async with self._chat_activity():
                async for event in inner:
                    yield event
        finally:
            # При aclose() клиента закрываем вложенный генератор синхронно,
            # чтобы его finally успел пометить сообщение failed до ответа теста.
            await inner.aclose()

    async def _generate(
        self,
        *,
        request_id: uuid.UUID,
        session_id: uuid.UUID,
        content: str,
        model: str,
        response_mode: Literal["text", "voice"] = "text",
        voice: VoiceSink | None = None,
    ) -> AsyncIterator[ChatEvent]:
        """Полный цикл генерации. Блокирует параллельные запросы в одной сессии."""
        if not content.strip():
            raise InvalidRequestError("Сообщение не может быть пустым.")
        if len(content) > self._settings.max_message_length:
            raise MessageTooLongError("Сообщение слишком длинное.")
        if not model.strip():
            raise InvalidRequestError("Не выбрана модель.")
        if response_mode == "voice" and voice is None:
            raise InvalidRequestError("Голосовой вывод недоступен.")

        if await self._sessions.get(session_id) is None:
            raise SessionNotFoundError("Разговор не найден.")

        lock = self._locks.get(session_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[session_id] = lock
        if lock.locked():
            raise SessionBusyError("В этом разговоре уже идёт генерация.")

        async with lock:
            user_message = await self._messages.add(session_id, "user", content)
            await self._sessions.set_title_if_default(session_id, content)
            await self._sessions.touch(session_id)

            history = await self._messages.recent_for_context(
                session_id, self._settings.history_limit
            )
            # PersonaSnapshot формируется один раз на логический ход.
            # Ошибка Persona Engine не должна ломать обычное общение.
            snapshot: PersonaSnapshot | None = None
            if self._persona is not None:
                try:
                    snapshot = await self._persona.prepare_turn(
                        ConversationContext(
                            session_id=session_id,
                            user_message=content,
                            history=[{"role": m.role, "content": m.content} for m in history],
                            response_mode=response_mode,
                        )
                    )
                    if voice is not None and hasattr(voice, "set_persona"):
                        await voice.set_persona(snapshot)
                except Exception:
                    logger.warning("Persona Engine недоступен, отвечаем без снимка", exc_info=True)
            system_prompt = (
                await self._profiles.system_prompt()
                if self._profiles is not None
                else self._settings.system_prompt
            )
            system_prompt = build_conversation_system_prompt(
                system_prompt,
                response_mode=response_mode,
                enabled=self._settings.voice_natural_disfluencies_enabled,
            )
            context: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
            if snapshot is not None:
                try:
                    block = await self._persona.render_context(snapshot)
                    if block:
                        context.append({"role": "system", "content": block})
                except Exception:
                    logger.warning("Не удалось добавить контекст личности", exc_info=True)
            # Память дополняет историю, а не заменяет её. Ошибка извлечения
            # не должна ломать обычное общение: продолжаем без блока памяти.
            memory_items: list[dict[str, object]] = []
            if self._memory is not None:
                try:
                    recalled = await self._memory.build_context(
                        query=content, session_id=session_id
                    )
                    if not recalled.is_empty and recalled.prompt_block:
                        context.append({"role": "system", "content": recalled.prompt_block})
                    memory_items = [
                        {
                            "id": str(item.id),
                            "kind": item.kind,
                            "title": item.title or "",
                            "content": item.content,
                            "importance": item.importance,
                            "score": item.score,
                        }
                        for item in recalled.items
                    ]
                except Exception:
                    logger.warning("Не удалось извлечь память, отвечаем без неё", exc_info=True)
            # Initiative Policy: оценивается в реальном цикле общения после памяти.
            # Ошибка Persona Engine не должна ломать обычный ответ.
            if self._persona is not None and snapshot is not None:
                try:
                    builder = getattr(self._persona, "build_initiative_hint", None)
                    if builder is not None:
                        hint_block = await builder(
                            snapshot=snapshot,
                            session_id=session_id,
                            user_message=content,
                            memory_items=memory_items,
                        )
                        if hint_block:
                            context.append({"role": "system", "content": hint_block})
                except Exception:
                    logger.warning("Не удалось оценить инициативу Persona Engine", exc_info=True)
            compacted = compact_history(
                [
                    {"role": message.role, "content": message.content}
                    for message in history
                    if message.status != "failed" and message.content
                ],
                token_budget=self._settings.history_token_budget,
                compressed_chars=self._settings.history_compressed_message_chars,
                summary_max_chars=self._settings.history_summary_max_chars,
            )
            if compacted.summary:
                context.append({"role": "system", "content": compacted.summary})
            context.extend(compacted.messages)

            assistant_message = await self._messages.add(
                session_id, "assistant", "", status="pending", model=model
            )

            chunks: list[str] = []
            expression = (
                snapshot.expression_context
                if snapshot is not None
                else fallback_expression().as_dict()
            )
            buffer = TaggedSentenceBuffer(
                default_emotion=expression.get("emotion", "neutral"),
                default_delivery=expression.get("delivery") or None,
            )
            finished = False

            def persisted_text() -> str:
                # В голосовом режиме в БД попадает только произнесённая часть
                return voice.spoken_text if voice is not None else "".join(chunks)

            try:
                yield ChatStarted(
                    request_id=request_id,
                    payload=ChatStartedPayload(
                        user_message_id=user_message.id,
                        assistant_message_id=assistant_message.id,
                    ),
                )

                async for token in self._provider.stream_chat(context, model):
                    if not token:
                        continue
                    visible, segments = buffer.consume(token)
                    if visible:
                        chunks.append(visible)
                        yield ChatDelta(
                            request_id=request_id,
                            payload=ChatDeltaPayload(content=visible),
                        )
                    if voice is not None:
                        for segment, emotion, delivery in segments:
                            await voice.on_segment(segment, emotion, delivery)

                if voice is not None:
                    for segment, emotion, delivery in buffer.flush():
                        await voice.on_segment(segment, emotion, delivery)

                full_content = "".join(chunks)
                if voice is None:
                    # shield: отмена клиента не должна прервать сохранение результата
                    await asyncio.shield(
                        self._messages.complete(assistant_message.id, full_content, model)
                    )
                    await asyncio.shield(self._sessions.touch(session_id))
                    await self.finalize_turn(
                        request_id=request_id,
                        session_id=session_id,
                        user_message_id=user_message.id,
                        assistant_message_id=assistant_message.id,
                        user_content=content,
                        assistant_content=full_content,
                        response_mode="text",
                        model=model,
                        snapshot=snapshot,
                    )
                finished = True
                yield ChatCompleted(
                    request_id=request_id,
                    payload=ChatCompletedPayload(
                        message_id=assistant_message.id,
                        content=full_content,
                    ),
                )
            except asyncio.CancelledError:
                await asyncio.shield(self._messages.fail(assistant_message.id, persisted_text()))
                finished = True
                raise
            except Exception:
                await asyncio.shield(self._messages.fail(assistant_message.id, persisted_text()))
                finished = True
                raise
            finally:
                if not finished:
                    await asyncio.shield(
                        self._messages.fail(assistant_message.id, persisted_text())
                    )

    async def finalize_turn(
        self,
        *,
        request_id: uuid.UUID,
        session_id: uuid.UUID,
        user_message_id: uuid.UUID | None,
        assistant_message_id: uuid.UUID,
        user_content: str,
        assistant_content: str,
        response_mode: Literal["text", "voice"],
        model: str,
        snapshot: PersonaSnapshot | None,
    ) -> None:
        """Единая финализация хода: память и Persona Engine, с изоляцией ошибок.

        Вызывается и для текстового, и для голосового режима, чтобы логика
        сохранения хода не расходилась между ChatService и WebSocket.
        """
        if user_message_id is not None and self._memory is not None:
            try:
                # Быстрая запись хода; извлечение фактов через LLM
                # выполняется фоновой очередью, не задерживая ответ.
                await asyncio.shield(
                    self._memory.record_turn(
                        turn_id=request_id,
                        session_id=session_id,
                        user_message_id=user_message_id,
                        assistant_message_id=assistant_message_id,
                        user_content=user_content,
                        assistant_content=assistant_content,
                        response_mode=response_mode,
                        model=model,
                    )
                )
            except Exception:
                logger.warning("Не удалось передать ход в память", exc_info=True)
        if snapshot is not None:
            await self._finish_persona_turn(
                request_id,
                session_id,
                user_content,
                assistant_content,
                snapshot,
                response_mode,
            )

    async def _finish_persona_turn(
        self,
        request_id: uuid.UUID,
        session_id: uuid.UUID,
        user_content: str,
        assistant_content: str,
        snapshot: PersonaSnapshot,
        response_mode: str,
    ) -> None:
        """Финализация и наблюдение: сбой Persona Engine не ломает ответ."""
        if self._persona is None:
            return
        try:
            await self._persona.finalize_turn(
                TurnContext(
                    session_id=session_id,
                    user_message=user_content,
                    assistant_text=assistant_content,
                    response_mode=response_mode,
                ),
                snapshot,
            )
            await self._persona.observe_turn(
                TurnObservation(
                    turn_id=request_id,
                    session_id=session_id,
                    user_message=user_content,
                    assistant_text=assistant_content,
                    response_mode=response_mode,
                )
            )
        except Exception:
            logger.warning("Не удалось завершить ход Persona Engine", exc_info=True)
