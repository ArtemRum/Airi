"""Тесты выбора TTS-провайдера и женской модели Piper по умолчанию."""

from array import array
from pathlib import Path

import httpx
import pytest

from companion.core.config import Settings
from companion.main import create_app
from companion.voice.config import VoiceConfig
from companion.voice.errors import VoiceError
from companion.voice.manager import VoiceManager
from companion.voice.providers.tts_protocol import AudioChunk
from tests.fakes import FakeProvider


class StubTTS:
    def __init__(self, available: bool) -> None:
        self.available = available

    async def health_check(self) -> bool:
        return self.available

    async def synthesize(self, text: str, settings: dict[str, object]):
        yield AudioChunk(data=array("h", [10, -10]).tobytes(), sample_rate=24000)

    async def aclose(self) -> None:
        pass


def test_default_piper_model_is_female(tmp_path: Path) -> None:
    cfg = VoiceConfig.from_settings(
        Settings(tts_provider="piper", tts_model_path="", voice_enabled=True)
    )
    assert cfg.tts_model_path is not None
    assert cfg.tts_model_path.name == "ru_RU-irina-medium.onnx"


async def test_status_lists_providers_and_switches_active(
    settings: Settings, voice_manager: VoiceManager
) -> None:
    piper, qwen = StubTTS(True), StubTTS(True)
    voice_manager._tts_registry = {"piper": piper, "qwen3_tts": qwen}
    voice_manager._tts_errors = {}
    voice_manager._active_tts_provider = "qwen3_tts"
    voice_manager.tts = qwen
    voice_manager.tts_error = None
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        status = (await client.get("/api/v1/voice/status")).json()
        assert status["selected_tts_provider"] == "qwen3_tts"
        assert {item["id"] for item in status["tts_providers"]} == {"qwen3_tts", "piper"}
        assert all(item["available"] for item in status["tts_providers"])

        switched = await client.post("/api/v1/voice/provider", json={"provider": "piper"})
        assert switched.status_code == 200
        assert switched.json()["tts"]["provider"] == "piper"
        assert switched.json()["selected_tts_provider"] == "piper"
        assert voice_manager.tts is piper

        back = await client.post("/api/v1/voice/provider", json={"provider": "qwen3_tts"})
        assert back.status_code == 200
        assert voice_manager.tts is qwen


async def test_switch_rejects_unavailable_provider(
    settings: Settings, voice_manager: VoiceManager
) -> None:
    voice_manager._tts_registry = {"piper": StubTTS(True), "qwen3_tts": StubTTS(False)}
    voice_manager._tts_errors = {}
    app = create_app(settings, provider=FakeProvider(), voice_manager=voice_manager)

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        response = await client.post("/api/v1/voice/provider", json={"provider": "qwen3_tts"})
        assert response.status_code == 409
        assert response.json()["detail"]

    with pytest.raises(VoiceError):
        await voice_manager.select_tts_provider("unknown")
