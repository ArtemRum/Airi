"""Схемы REST API и входящих WebSocket-сообщений."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_MESSAGE_LENGTH = 4000


class OllamaHealth(BaseModel):
    available: bool
    base_url: str


class ProcessInfo(BaseModel):
    role: str
    pid: int
    rss_mb: float | None = None
    cpu_percent: float | None = None


class ResourceStatus(BaseModel):
    active: dict[str, int] = Field(default_factory=dict)
    background_kind: str | None = None
    background_priority: str | None = None
    background_allowed: bool = True
    blocked_reason: str | None = None
    blocked_checks: int = 0
    preemptions: int = 0
    waiting: list[str] = Field(default_factory=list)
    processes: list[ProcessInfo] = Field(default_factory=list)
    last_probe: dict[str, float | None] | None = None


class LoadedOllamaModel(BaseModel):
    name: str
    size_mb: float | None = None
    vram_mb: float | None = None
    expires_at: str | None = None


class ModelStatus(BaseModel):
    ollama: list[LoadedOllamaModel] = Field(default_factory=list)
    qwen_loaded: bool = False
    qwen_mode: str | None = None
    unloads: int = 0


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    app: str = "companion"
    ollama: OllamaHealth
    resources: ResourceStatus | None = None
    models: ModelStatus | None = None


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
    status: Literal["pending", "completed", "failed", "interrupted"]
    model: str | None
    created_at: datetime


class VoiceSettingsRequest(BaseModel):
    speed: float = Field(default=1.0, ge=0.25, le=4.0)
    volume: float = Field(default=1.0, ge=0.0, le=2.0)
    profile_id: str = Field(default="standard", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class ChatSendRequest(BaseModel):
    type: Literal["chat.send"] = "chat.send"
    request_id: uuid.UUID
    session_id: uuid.UUID
    content: str = Field(min_length=1, max_length=MAX_MESSAGE_LENGTH)
    model: str = Field(min_length=1, max_length=200)
    response_mode: Literal["text", "voice"] = "text"
    voice_settings: VoiceSettingsRequest | None = None
