"""Схемы REST Voice Engine."""

from typing import Literal

from pydantic import BaseModel, Field

from companion.voice.providers.stt_protocol import TranscriptionResult


class VoiceComponentStatus(BaseModel):
    available: bool
    provider: str
    model: str | None = None
    detail: str | None = None


class VoiceProviderOption(BaseModel):
    id: str
    name: str
    available: bool
    detail: str | None = None


class VoiceProviderSelectRequest(BaseModel):
    provider: Literal["qwen3_tts", "piper"]


class VoiceStatusResponse(BaseModel):
    enabled: bool
    stt: VoiceComponentStatus
    tts: VoiceComponentStatus
    max_recording_seconds: int
    max_upload_mb: int
    tts_providers: list[VoiceProviderOption] = Field(default_factory=list)
    selected_tts_provider: str | None = None


class VoicePreviewRequest(BaseModel):
    text: str = Field(default="Привет! Это Airi.", min_length=1, max_length=200)
    speed: float | None = Field(default=None, ge=0.25, le=4.0)
    volume: float | None = Field(default=None, ge=0.0, le=2.0)
    profile_id: str = Field(default="standard", pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$")


class VoiceDesignPreviewRequest(BaseModel):
    """Create a temporary VoiceDesign sample; it is not saved as a profile."""

    text: str = Field(
        default=(
            "Привет! Меня зовут Айри. Я рада познакомиться. "
            "Сегодня мы проверяем мой голос, чтобы он оставался узнаваемым."
        ),
        min_length=1,
        max_length=500,
    )
    instruct: str = Field(min_length=3, max_length=2000)


class VoiceProfileCreatedResponse(BaseModel):
    id: str
    name: str
    description: str = ""


class TranscriptionResponse(BaseModel):
    success: bool = True
    data: TranscriptionResult
    error: None = None
