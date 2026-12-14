"""Тесты Qwen3-TTS провайдера без реальной модели."""

import httpx
import pytest

from companion.core.config import Settings
from companion.voice.config import VoiceConfig
from companion.voice.errors import (
    QwenTTSNotConfiguredError,
    QwenTTSServiceError,
)
from companion.schemas.chat import VoiceSettingsRequest
from companion.voice.providers.qwen_tts import QwenTTSProvider


def config() -> VoiceConfig:
    return VoiceConfig.from_settings(
        Settings(
            tts_provider="qwen3_tts",
            qwen_tts_service_url="http://127.0.0.1:8765",
            qwen_tts_chunk_frames=2,
            voice_enabled=True,
        )
    )



class FragmentedAudioStream(httpx.AsyncByteStream):
    """HTTP transport может разрезать PCM даже посреди 16-bit sample."""

    async def __aiter__(self):
        yield b"\x01"
        yield b"\x00\x02"
        yield b"\x00\x03\x00"

    async def aclose(self) -> None:
        return None

def make_provider(handler) -> QwenTTSProvider:
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(handler),
        base_url="http://127.0.0.1:8765",
    )
    return QwenTTSProvider(config(), client=client)


async def test_qwen_config_is_loaded() -> None:
    cfg = config()
    assert cfg.qwen_tts_service_url == "http://127.0.0.1:8765"
    assert cfg.qwen_tts_chunk_frames == 2
    with pytest.raises(QwenTTSNotConfiguredError):
        from dataclasses import replace

        QwenTTSProvider(replace(cfg, tts_provider="piper"))


async def test_synthesize_returns_ordered_pcm_chunks() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured.update(json.loads(request.content))
        return httpx.Response(
            200,
            content=b"\x01\x00\x02\x00\x03\x00",
            headers={"X-Sample-Rate": "24000", "X-Audio-Format": "pcm_s16le"},
        )

    provider = make_provider(handler)
    settings = {
        "speed": 1.2,
        "volume": 0.8,
        "emotion": "happy",
        "voice_description": "Тёплый женский голос",
        "voice_profile_id": "custom-art",
        "delivery": "warm",
    }
    chunks = [chunk async for chunk in provider.synthesize("Привет!", settings)]

    assert [chunk.data for chunk in chunks] == [
        b"\x01\x00\x02\x00",
        b"\x03\x00",
    ]
    assert all(chunk.sample_rate == 24000 for chunk in chunks)
    assert all(chunk.channels == 1 for chunk in chunks)
    assert captured["text"] == "Привет!"
    assert captured["profile_id"] == "custom-art"
    assert captured["emotion"] == "happy"
    assert captured["delivery"] == "warm"
    assert "instruct" not in captured
    assert "speed" not in captured
    assert captured["volume"] == 0.8
    await provider.aclose()


async def test_synthesize_reassembles_pcm_across_arbitrary_http_chunks() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            stream=FragmentedAudioStream(),
            headers={"X-Sample-Rate": "24000", "X-Audio-Format": "pcm_s16le"},
        )

    provider = make_provider(handler)
    chunks = [chunk async for chunk in provider.synthesize("Фрагменты", {})]

    assert [chunk.data for chunk in chunks] == [
        b"\x01\x00\x02\x00",
        b"\x03\x00",
    ]
    await provider.aclose()


async def test_synthesize_rejects_malformed_pcm_streams() -> None:
    odd_provider = make_provider(
        lambda _request: httpx.Response(
            200,
            content=b"\x01\x00\x02",
            headers={"X-Sample-Rate": "24000", "X-Audio-Format": "pcm_s16le"},
        )
    )
    with pytest.raises(QwenTTSServiceError):
        _ = [chunk async for chunk in odd_provider.synthesize("Odd", {})]
    await odd_provider.aclose()

    empty_provider = make_provider(
        lambda _request: httpx.Response(
            200,
            content=b"",
            headers={"X-Sample-Rate": "24000", "X-Audio-Format": "pcm_s16le"},
        )
    )
    with pytest.raises(QwenTTSServiceError, match="пустой"):
        _ = [chunk async for chunk in empty_provider.synthesize("Empty", {})]
    await empty_provider.aclose()


async def test_synthesize_handles_service_errors() -> None:
    provider = make_provider(lambda _request: httpx.Response(500, text="boom"))

    with pytest.raises(QwenTTSServiceError):
        async for _ in provider.synthesize("Привет", {}):
            pass
    assert await provider.health_check() is False


async def test_health_check() -> None:
    provider = make_provider(lambda _request: httpx.Response(200, json={"status": "ok"}))
    assert await provider.health_check() is True


def test_voice_settings_validates_profile_id() -> None:
    assert VoiceSettingsRequest(profile_id="custom-art").profile_id == "custom-art"
    with pytest.raises(Exception):
        VoiceSettingsRequest(profile_id="../outside")


async def test_profile_list_and_idle_filler_maintenance() -> None:
    import json

    requests: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append((request.method, request.url.path))
        if request.url.path == "/profiles":
            return httpx.Response(
                200,
                json={"profiles": [{"id": "standard", "name": "Airi"}, {"id": "custom-01"}]},
            )
        if request.url.path == "/maintenance/generate-next":
            assert json.loads(request.content) == {}
            return httpx.Response(200, json={"status": "generated", "profile_id": "custom-01"})
        return httpx.Response(404)

    provider = make_provider(handler)
    assert await provider.list_voice_profiles() == [
        {"id": "standard", "name": "Airi"},
        {"id": "custom-01", "name": "custom-01"},
    ]
    assert await provider.generate_next_filler() == {
        "status": "generated", "profile_id": "custom-01"
    }
    assert requests == [
        ("GET", "/profiles"),
        ("POST", "/maintenance/generate-next"),
    ]
    await provider.aclose()


async def test_voice_design_preview_uses_design_endpoint_and_returns_pcm() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        import json

        captured.update(json.loads(request.content))
        assert request.url.path == "/design"
        return httpx.Response(
            200,
            content=b"\x01\x00\x02\x00",
            headers={"X-Sample-Rate": "24000", "X-Audio-Format": "pcm_s16le"},
        )

    provider = make_provider(handler)
    sample = await provider.design_voice("Привет!", "Мягкий, светлый голос.")
    assert sample.data == b"\x01\x00\x02\x00"
    assert sample.sample_rate == 24000
    assert captured == {
        "text": "Привет!",
        "language": "Russian",
        "instruct": "Мягкий, светлый голос.",
    }
    await provider.aclose()


async def test_create_voice_profile_sends_approved_wav_and_metadata() -> None:
    import base64
    import json

    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured.update(json.loads(request.content))
        assert request.url.path == "/profiles/create"
        return httpx.Response(201, json={"id": "custom-a1b2c3d4", "name": "Мягкий голос"})

    provider = make_provider(handler)
    created = await provider.create_voice_profile(
        profile_id="custom-a1b2c3d4",
        name="Мягкий голос",
        description="Тёплый, спокойный женский голос.",
        reference_text="Привет!",
        reference_wav=b"approved-wav-bytes",
    )
    assert created == {"id": "custom-a1b2c3d4", "name": "Мягкий голос"}
    assert captured["profile_id"] == "custom-a1b2c3d4"
    assert captured["name"] == "Мягкий голос"
    assert captured["reference_text"] == "Привет!"
    assert base64.b64decode(str(captured["reference_wav_base64"])) == b"approved-wav-bytes"
    await provider.aclose()


async def test_idle_filler_maintenance_returns_busy_without_throwing() -> None:
    provider = make_provider(lambda _request: httpx.Response(409, json={"status": "busy"}))
    assert await provider.generate_next_filler() == {"status": "busy"}
    await provider.aclose()
