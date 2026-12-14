"""Оркестрация чата: история, контекст, потоковый ответ и сохранение результата."""

import asyncio
import uuid
from collections.abc import AsyncIterator
from typing import Literal, Protocol

from companion.core.config import Settings
from companion.db.repositories import MessageRepository, SessionRepository
from companion.db.session import Database
from companion.llm.protocol import InvalidRequestError, LLMError, LLMProvider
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
from companion.services.profile import ProfileService
from companion.voice.services.emotion import Emotion
from companion.voice.services.tagged_text import TaggedSentenceBuffer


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
    ) -> None:
        self._sessions = SessionRepository(db)
        self._messages = MessageRepository(db)
        self._provider = provider
        self._settings = settings
        self._profiles = profiles
        self._locks: dict[uuid.UUID, asyncio.Lock] = {}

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

        lock = self._locks.setdefault(session_id, asyncio.Lock())
        if lock.locked():
            raise SessionBusyError("В этом разговоре уже идёт генерация.")

        async with lock:
            user_message = await self._messages.add(session_id, "user", content)
            await self._sessions.set_title_if_default(session_id, content)
            await self._sessions.touch(session_id)

            history = await self._messages.recent_for_context(
                session_id, self._settings.history_limit
            )
            system_prompt = (
                await self._profiles.system_prompt()
                if self._profiles is not None
                else self._settings.system_prompt
            )
            context: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
            context.extend(
                {"role": message.role, "content": message.content}
                for message in history
                if message.status != "failed"
            )

            assistant_message = await self._messages.add(
                session_id, "assistant", "", status="pending", model=model
            )

            chunks: list[str] = []
            buffer = TaggedSentenceBuffer()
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
