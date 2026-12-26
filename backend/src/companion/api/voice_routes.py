"""REST endpoints голосового интерфейса."""

import io
import uuid
import wave

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile

from companion.api.deps import get_profile_service, get_resource_coordinator, get_voice_manager
from companion.resources.coordinator import (
    ActivityKind,
    ResourceCoordinator,
    track_foreground,
)
from companion.services.profile import ProfileService
from companion.voice.errors import STTNotConfiguredError, TTSNotConfiguredError, VoiceError
from companion.voice.manager import VoiceManager
from companion.voice.schemas import (
    TranscriptionResponse,
    VoiceComponentStatus,
    VoiceDesignPreviewRequest,
    VoicePreviewRequest,
    VoiceProfileCreatedResponse,
    VoiceProviderOption,
    VoiceProviderSelectRequest,
    VoiceStatusResponse,
)
from companion.voice.services.voice_input import VoiceInputService

router = APIRouter(prefix="/api/v1/voice")


@router.get("/metrics")
async def speech_metrics(
    manager: VoiceManager = Depends(get_voice_manager),
    profile_id: str = "standard",
) -> dict[str, object]:
    library = manager.get_filler_library(profile_id)
    return {
        **manager.metrics.get(),
        "profile_id": profile_id,
        "fillers": library.stats,
    }


@router.get("/profiles")
async def voice_profiles(manager: VoiceManager = Depends(get_voice_manager)) -> dict[str, object]:
    """List Base voice profiles available in the native Qwen runtime."""
    if manager.tts is None or not hasattr(manager.tts, "list_voice_profiles"):
        return {"profiles": [], "default_profile": "standard"}
    try:
        profiles = await manager.tts.list_voice_profiles()  # type: ignore[attr-defined]
    except Exception as exc:
        return {"profiles": [], "default_profile": "standard", "error": str(exc)}
    preferred = manager.config.tts_voice_name
    default_profile = next(
        (item["id"] for item in profiles if item["id"] == preferred),
        next(
            (item["id"] for item in profiles if item["id"] == "standard"),
            profiles[0]["id"] if profiles else "standard",
        ),
    )
    return {"profiles": profiles, "default_profile": default_profile}


async def _voice_status_response(manager: VoiceManager) -> VoiceStatusResponse:
    stt_available = manager.stt is not None and await manager.stt.health_check()
    tts_available = manager.tts is not None and await manager.tts.health_check()
    stt_detail = manager.stt_error
    if manager.stt is not None and not stt_available and not stt_detail:
        stt_detail = "Локальный STT не прошёл проверку доступности."
    tts_detail = manager.tts_error
    if manager.tts is not None and not tts_available and not tts_detail:
        tts_detail = "Локальный TTS не прошёл проверку доступности."
    if manager.tts is None and not tts_available and not tts_detail:
        tts_detail = "Сервис TTS не отвечает. Проверьте, что он запущен."
    options = [VoiceProviderOption(**item) for item in await manager.tts_provider_options()]
    active = manager.active_tts_provider or manager.config.tts_provider
    model = (
        str(manager.config.tts_model_path)
        if active == "piper"
        else str(manager.config.qwen_tts_model_dir)
    )
    return VoiceStatusResponse(
        enabled=manager.config.enabled,
        stt=VoiceComponentStatus(
            available=stt_available,
            provider=manager.config.stt_provider,
            model=str(manager.config.stt_model_dir) if manager.stt_ready else None,
            detail=stt_detail,
        ),
        tts=VoiceComponentStatus(
            available=tts_available,
            provider=active,
            model=model if tts_available else None,
            detail=tts_detail,
        ),
        max_recording_seconds=manager.config.max_recording_seconds,
        max_upload_mb=manager.config.max_upload_bytes // (1024 * 1024),
        tts_providers=options,
        selected_tts_provider=active,
    )


@router.get("/status", response_model=VoiceStatusResponse)
async def voice_status(manager: VoiceManager = Depends(get_voice_manager)) -> VoiceStatusResponse:
    return await _voice_status_response(manager)


@router.post("/provider", response_model=VoiceStatusResponse)
async def select_tts_provider(
    payload: VoiceProviderSelectRequest,
    manager: VoiceManager = Depends(get_voice_manager),
) -> VoiceStatusResponse:
    """Переключает активный TTS между реально доступными движками."""
    try:
        await manager.select_tts_provider(payload.provider)
    except VoiceError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return await _voice_status_response(manager)


@router.post("/transcribe", response_model=TranscriptionResponse)
async def transcribe(
    file: UploadFile = File(...),
    manager: VoiceManager = Depends(get_voice_manager),
    coordinator: ResourceCoordinator | None = Depends(get_resource_coordinator),
) -> TranscriptionResponse:
    if manager.stt is None:
        raise STTNotConfiguredError(manager.stt_error or "STT не настроен.")
    async with track_foreground(coordinator, ActivityKind.STT):
        data = await file.read(manager.config.max_upload_bytes + 1)
        result = await VoiceInputService(manager.config, manager.stt).transcribe_upload(data)
    return TranscriptionResponse(data=result)


@router.post("/preview")
async def preview_voice(
    payload: VoicePreviewRequest,
    manager: VoiceManager = Depends(get_voice_manager),
    profiles: ProfileService = Depends(get_profile_service),
    coordinator: ResourceCoordinator | None = Depends(get_resource_coordinator),
) -> Response:
    """Озвучить тестовую фразу текущим голосом Airi (без сохранения)."""
    if manager.tts is None:
        raise TTSNotConfiguredError(manager.tts_error or "TTS недоступен.")

    profile = await profiles.get()
    settings: dict[str, object] = {
        "speed": payload.speed if payload.speed is not None else manager.config.tts_speed,
        "volume": payload.volume if payload.volume is not None else manager.config.tts_volume,
        "voice_description": profile.voice_description,
        "voice_profile_id": payload.profile_id,
        "emotion": "neutral",
    }
    async with track_foreground(coordinator, ActivityKind.TTS):
        chunks = [chunk async for chunk in manager.tts.synthesize(payload.text, settings)]
    if not chunks:
        raise TTSNotConfiguredError("TTS не вернул аудио.")

    sample_rate = chunks[0].sample_rate
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"".join(chunk.data for chunk in chunks))
    return Response(
        content=buffer.getvalue(),
        media_type="audio/wav",
        headers={"X-Sample-Rate": str(sample_rate)},
    )


@router.post("/design/preview")
async def preview_voice_design(
    payload: VoiceDesignPreviewRequest,
    manager: VoiceManager = Depends(get_voice_manager),
    coordinator: ResourceCoordinator | None = Depends(get_resource_coordinator),
) -> Response:
    """Generate a temporary VoiceDesign reference sample for user audition."""
    if manager.tts is None or not hasattr(manager.tts, "design_voice"):
        raise TTSNotConfiguredError(
            "Создание голоса требует Qwen3-TTS VoiceDesign runtime (qwen3_tts)."
        )
    try:
        async with track_foreground(coordinator, ActivityKind.TTS):
            chunk = await manager.tts.design_voice(payload.text, payload.instruct)  # type: ignore[attr-defined]
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Не удалось создать образец голоса: {exc}"
        ) from exc
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(chunk.sample_rate)
        wav.writeframes(chunk.data)
    return Response(content=buffer.getvalue(), media_type="audio/wav")


@router.post("/profiles", response_model=VoiceProfileCreatedResponse, status_code=201)
async def create_voice_profile(
    name: str = Form(..., min_length=1, max_length=80),
    description: str = Form(..., min_length=3, max_length=2000),
    reference_text: str = Form(..., min_length=1, max_length=500),
    file: UploadFile = File(...),
    manager: VoiceManager = Depends(get_voice_manager),
    coordinator: ResourceCoordinator | None = Depends(get_resource_coordinator),
) -> VoiceProfileCreatedResponse:
    """Persist the exact user-approved VoiceDesign sample as a stable Base profile."""
    if manager.tts is None or not hasattr(manager.tts, "create_voice_profile"):
        raise TTSNotConfiguredError(
            "Сохранение голосового профиля требует Qwen3-TTS Base runtime (qwen3_tts)."
        )
    reference_wav = await file.read(12 * 1024 * 1024 + 1)
    if len(reference_wav) > 12 * 1024 * 1024:
        raise HTTPException(status_code=413, detail="Эталонная запись превышает 12 МБ.")
    if not reference_wav:
        raise HTTPException(status_code=400, detail="Эталонная запись пуста.")

    profile_id = f"custom-{uuid.uuid4().hex[:8]}"
    try:
        async with track_foreground(coordinator, ActivityKind.TTS):
            created = await manager.tts.create_voice_profile(  # type: ignore[attr-defined]
                profile_id=profile_id,
                name=name.strip(),
                description=description.strip(),
                reference_text=reference_text.strip(),
                reference_wav=reference_wav,
            )
    except Exception as exc:
        raise HTTPException(
            status_code=502, detail=f"Не удалось сохранить голосовой профиль: {exc}"
        ) from exc
    return VoiceProfileCreatedResponse(
        id=created["id"],
        name=created["name"],
        description=description.strip(),
    )
