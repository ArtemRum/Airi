"""Схемы REST API и входящих WebSocket-сообщений."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_MESSAGE_LENGTH = 4000


class OllamaHealth(BaseModel):
    available: bool
    base_url: str


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    app: str = "companion"
    ollama: OllamaHealth


class ModelInfo(BaseModel):
    name: str
    size: int | None = None
    modified_at: str | None = None


class SessionCreate(BaseModel):
    title: str | None = Field(default=None, max_length=200)


class SessionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class MessageRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    session_id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    status: Literal["pending", "completed", "failed"]
    model: str | None
    created_at: datetime


class ChatSendRequest(BaseModel):
    type: Literal["chat.send"] = "chat.send"
    request_id: uuid.UUID
    session_id: uuid.UUID
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)
    model: str = Field(min_length=1, max_length=200)
