"""Тесты REST Voice Engine."""

import io
import wave
from array import array

from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.main import create_app
from companion.voice.manager import VoiceManager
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
