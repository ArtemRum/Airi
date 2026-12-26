"""Тесты REST Voice Engine."""

import io
import wave
from array import array

import httpx
from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.main import create_app
from companion.voice.manager import VoiceManager
from companion.voice.providers.tts_protocol import AudioChunk
from tests.fakes import FakeProvider, FakeSTT


def wav_bytes(frames: int, rate: int = 16000) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(rate)
        wav.writeframes(array("h", [0] * frames).tobytes())
    return buffer.getvalue()


def test_voice_status_without_models(settings: Settings, voice_manager: VoiceManager) -> None:
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)
    with TestClient(app) as client:
        response = client.get("/api/v1/voice/status")

    assert response.status_code == 200
    body = response.json()
    assert body["enabled"] is True
    assert body["stt"]["available"] is False
    assert body["tts"]["available"] is False
    assert body["stt"]["detail"]
    assert body["tts"]["detail"]


class FakeVoiceProfileTTS:
    async def design_voice(self, text: str, instruct: str) -> AudioChunk:
        assert text == "Привет!"
        assert instruct == "Мягкий голос."
        return AudioChunk(data=array("h", [100, -100]).tobytes(), sample_rate=24000)

    async def create_voice_profile(self, **kwargs: object) -> dict[str, str]:
        assert kwargs["name"] == "Мой голос"
        assert kwargs["description"] == "Мягкий голос."
        assert kwargs["reference_text"] == "Привет!"
        assert kwargs["reference_wav"] == b"approved-reference-wav"
        return {"id": "custom-a1b2c3d4", "name": "Мой голос"}


async def test_voice_design_preview_returns_wav(
    settings: Settings, voice_manager: VoiceManager
) -> None:
    voice_manager.tts = FakeVoiceProfileTTS()  # type: ignore[assignment]
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/api/v1/voice/design/preview",
            json={"text": "Привет!", "instruct": "Мягкий голос."},
        )
    assert response.status_code == 200
    with wave.open(io.BytesIO(response.content), "rb") as wav:
        assert wav.getframerate() == 24000
        assert wav.getnchannels() == 1
        assert wav.getsampwidth() == 2
        assert wav.getnframes() == 2


async def test_create_voice_profile_uses_uploaded_approved_sample(
    settings: Settings,
    voice_manager: VoiceManager,
) -> None:
    voice_manager.tts = FakeVoiceProfileTTS()  # type: ignore[assignment]
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post(
            "/api/v1/voice/profiles",
            data={
                "name": "Мой голос",
                "description": "Мягкий голос.",
                "reference_text": "Привет!",
            },
            files={"file": ("reference.wav", b"approved-reference-wav", "audio/wav")},
        )
    assert response.status_code == 201
    assert response.json()["id"] == "custom-a1b2c3d4"


def test_voice_disabled(settings: Settings) -> None:
    settings.voice_enabled = False
    manager = VoiceManager(settings)
    app = create_app(settings, provider=FakeProvider(), voice_manager=manager)
    with TestClient(app) as client:
        body = client.get("/api/v1/voice/status").json()

    assert body["enabled"] is False
    assert body["stt"]["available"] is False


def test_transcribe_success(settings: Settings, voice_manager: VoiceManager) -> None:
    voice_manager.stt = FakeSTT("Привет, как дела?")
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/transcribe",
            files={"file": ("speech.wav", wav_bytes(1600), "audio/wav")},
        )

    assert response.status_code == 200
    body = response.json()
    assert body["success"] is True
    assert body["error"] is None
    assert body["data"]["text"] == "Привет, как дела?"
    assert body["data"]["language"] == "ru"
    assert body["data"]["duration_ms"] == 1000


def test_transcribe_invalid_audio(settings: Settings, voice_manager: VoiceManager) -> None:
    voice_manager.stt = FakeSTT()
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/transcribe",
            files={"file": ("bad.wav", b"not a wav", "audio/wav")},
        )

    assert response.status_code == 400
    assert response.json()["detail"]["code"] == "INVALID_AUDIO_FORMAT"


def test_transcribe_too_long(settings: Settings, voice_manager: VoiceManager) -> None:
    settings.voice_max_recording_seconds = 1
    manager = VoiceManager(settings)
    manager.stt = FakeSTT()
    app = create_app(settings, provider=FakeProvider(), voice_manager=manager)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/transcribe",
            files={"file": ("long.wav", wav_bytes(32000), "audio/wav")},
        )

    assert response.status_code == 413
    assert response.json()["detail"]["code"] == "AUDIO_TOO_LONG"


def test_transcribe_empty_result(settings: Settings, voice_manager: VoiceManager) -> None:
    voice_manager.stt = FakeSTT("   ")
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/transcribe",
            files={"file": ("silence.wav", wav_bytes(1600), "audio/wav")},
        )

    assert response.status_code == 422
    assert response.json()["detail"]["code"] == "EMPTY_TRANSCRIPTION"


def test_transcribe_without_stt(settings: Settings, voice_manager: VoiceManager) -> None:
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)
    with TestClient(app) as client:
        response = client.post(
            "/api/v1/voice/transcribe",
            files={"file": ("speech.wav", wav_bytes(1600), "audio/wav")},
        )

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "STT_NOT_CONFIGURED"
    # Ошибка STT не ломает текстовый режим
    assert client.get("/api/v1/health").status_code == 200
    assert client.get("/api/v1/models").status_code == 200
