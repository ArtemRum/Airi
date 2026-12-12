"""Схемы REST Voice Engine."""

from pydantic import BaseModel

from companion.voice.providers.stt_protocol import TranscriptionResult


class VoiceComponentStatus(BaseModel):
    available: bool
    provider: str
    model: str | None = None
    detail: str | None = None


class VoiceStatusResponse(BaseModel):
    enabled: bool
    stt: VoiceComponentStatus
    tts: VoiceComponentStatus
    max_recording_seconds: int
    max_upload_mb: int


class TranscriptionResponse(BaseModel):
    success: bool = True
    data: TranscriptionResult
    error: None = None
