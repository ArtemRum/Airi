"""Исходящие WebSocket-события чата."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class ChatStartedPayload(BaseModel):
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID


class ChatStarted(BaseModel):
    type: Literal["chat.started"] = "chat.started"
    request_id: uuid.UUID
    payload: ChatStartedPayload


class ChatDeltaPayload(BaseModel):
    content: str


class ChatDelta(BaseModel):
    type: Literal["chat.delta"] = "chat.delta"
    request_id: uuid.UUID
    payload: ChatDeltaPayload


class ChatCompletedPayload(BaseModel):
    message_id: uuid.UUID
    content: str


class ChatCompleted(BaseModel):
    type: Literal["chat.completed"] = "chat.completed"
    request_id: uuid.UUID
    payload: ChatCompletedPayload


class ChatErrorPayload(BaseModel):
    code: str
    message: str


class ChatError(BaseModel):
    type: Literal["chat.error"] = "chat.error"
    request_id: uuid.UUID
    payload: ChatErrorPayload


ChatEvent = Annotated[
    ChatStarted | ChatDelta | ChatCompleted | ChatError,
    Field(discriminator="type"),
]
