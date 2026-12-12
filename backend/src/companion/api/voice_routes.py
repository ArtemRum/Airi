"""REST endpoints голосового интерфейса."""

from fastapi import APIRouter, Depends, File, UploadFile

from companion.api.deps import get_voice_manager
from companion.voice.errors import STTNotConfiguredError
from companion.voice.manager import VoiceManager
from companion.voice.schemas import (
    TranscriptionResponse,
    VoiceComponentStatus,
    VoiceStatusResponse,
)
from companion.voice.services.voice_input import VoiceInputService

router = APIRouter(prefix="/api/v1/voice")


@router.get("/status", response_model=VoiceStatusResponse)
async def voice_status(manager: VoiceManager = Depends(get_voice_manager)) -> VoiceStatusResponse:
    return VoiceStatusResponse(
        enabled=manager.config.enabled,
        stt=VoiceComponentStatus(
            available=manager.stt_ready,
            provider=manager.config.stt_provider,
            model=str(manager.config.stt_model_dir) if manager.stt_ready else None,
            detail=manager.stt_error,
        ),
        tts=VoiceComponentStatus(
            available=manager.tts_ready,
            provider=manager.config.tts_provider,
            model=str(manager.config.tts_model_path) if manager.tts_ready else None,
            detail=manager.tts_error,
        ),
        max_recording_seconds=manager.config.max_recording_seconds,
        max_upload_mb=manager.config.max_upload_bytes // (1024 * 1024),
    )


@router.post("/transcribe", response_model=TranscriptionResponse)
async def transcribe(
    file: UploadFile = File(...),
    manager: VoiceManager = Depends(get_voice_manager),
) -> TranscriptionResponse:
    if manager.stt is None:
        raise STTNotConfiguredError(manager.stt_error or "STT не настроен.")
    data = await file.read(manager.config.max_upload_bytes + 1)
    result = await VoiceInputService(manager.config, manager.stt).transcribe_upload(data)
    return TranscriptionResponse(data=result)
