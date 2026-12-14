"""Тесты провайдеров STT/TTS на подменяемых модулях (без моделей)."""

import sys
from array import array
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from companion.core.config import Settings
from companion.voice.config import VoiceConfig
from companion.voice.errors import (
    STTModelNotFoundError,
    STTNotConfiguredError,
    TTSModelNotFoundError,
    TTSNotConfiguredError,
    TTSSynthesisError,
)
from companion.voice.providers.piper_tts import PiperTTS
from companion.voice.providers.sherpa_stt import SherpaOnnxSTT


def config(tmp_path: Path) -> VoiceConfig:
    return VoiceConfig.from_settings(
        Settings(
            tts_speed=9.0,
            tts_volume=-1.0,
            stt_model_dir=str(tmp_path / "missing-stt"),
            tts_provider="piper",
            tts_model_path="",
        )
    )


def test_config_clamps_and_uses_pathlib() -> None:
    cfg = config(Path("/tmp"))
    assert cfg.tts_speed == 4.0
    assert cfg.tts_volume == 0.0
    assert isinstance(cfg.stt_model_dir, Path)


def make_stt_module(monkeypatch, text: str = " привет ") -> SimpleNamespace:
    class FakeStream:
        def __init__(self) -> None:
            self.result = SimpleNamespace(text=text)
            self.samples = []

        def accept_waveform(self, rate, samples) -> None:
            self.samples = samples

    class FakeRecognizer:
        created_with = None

        @classmethod
        def from_transducer(cls, **kwargs):
            cls.created_with = kwargs
            return cls()

        def create_stream(self):
            return FakeStream()

        def decode_stream(self, stream) -> None:
            pass

    module = SimpleNamespace(OfflineRecognizer=FakeRecognizer)
    monkeypatch.setitem(sys.modules, "sherpa_onnx", module)
    return module


async def test_sherpa_stt_transcribes_and_releases(monkeypatch, tmp_path: Path) -> None:
    module = make_stt_module(monkeypatch)
    model_dir = tmp_path / "stt"
    model_dir.mkdir()
    for name in ("tokens.txt", "encoder.int8.onnx", "decoder.onnx", "joiner.int8.onnx"):
        (model_dir / name).write_bytes(b"x")
    cfg = replace(config(tmp_path), stt_model_dir=model_dir, stt_num_threads=3)

    stt = SherpaOnnxSTT(cfg)
    result = await stt.transcribe(array("h", [0, 1000, 2000]).tobytes(), 16000)

    assert result.text == "привет"
    assert result.language == "ru"
    assert module.OfflineRecognizer.created_with["num_threads"] == 3
    assert await stt.health_check() is True
    await stt.aclose()
    assert await stt.health_check() is False


def test_sherpa_stt_missing_model_and_disabled(monkeypatch, tmp_path: Path) -> None:
    make_stt_module(monkeypatch)
    cfg = config(tmp_path)
    with pytest.raises(STTModelNotFoundError):
        SherpaOnnxSTT(cfg)
    with pytest.raises(STTNotConfiguredError):
        SherpaOnnxSTT(replace(cfg, stt_provider="other"))


def make_piper_module(monkeypatch, error: Exception | None = None) -> SimpleNamespace:
    class FakeVoice:
        @classmethod
        def load(cls, path, **kwargs):
            return cls()

        def synthesize(self, text, syn_config=None):
            if error is not None:
                raise error
            for index in range(3):
                yield SimpleNamespace(
                    audio_int16_bytes=f"{index}".encode(),
                    sample_rate=22050,
                    sample_channels=1,
                )

    settings: dict = {}

    def synthesis_config(**kwargs):
        settings.update(kwargs)
        return kwargs

    module = SimpleNamespace(
        PiperVoice=FakeVoice,
        SynthesisConfig=synthesis_config,
        settings=settings,
    )
    monkeypatch.setitem(sys.modules, "piper_tts", module)
    return module


def test_piper_tts_streams_ordered_chunks(monkeypatch, tmp_path: Path) -> None:
    module = make_piper_module(monkeypatch)
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"x")
    cfg = replace(config(tmp_path), tts_model_path=model, tts_speed=2.0, tts_volume=0.5)

    import asyncio

    async def scenario() -> list[bytes]:
        tts = PiperTTS(cfg)
        assert await tts.health_check() is True
        chunks = [chunk.data async for chunk in tts.synthesize("Привет!", {})]
        await tts.aclose()
        assert await tts.health_check() is False
        return chunks

    assert asyncio.run(scenario()) == [b"0", b"1", b"2"]
    assert module.settings["length_scale"] == 0.5
    assert module.settings["volume"] == 0.5


def test_piper_tts_errors(monkeypatch, tmp_path: Path) -> None:
    model = tmp_path / "voice.onnx"
    model.write_bytes(b"x")
    cfg = replace(config(tmp_path), tts_model_path=model)
    make_piper_module(monkeypatch, error=RuntimeError("boom"))
    with pytest.raises(TTSNotConfiguredError):
        PiperTTS(replace(cfg, tts_provider="other"))
    with pytest.raises(TTSModelNotFoundError):
        PiperTTS(replace(cfg, tts_model_path=tmp_path / "missing.onnx"))

    tts = PiperTTS(cfg)

    import asyncio

    async def scenario() -> None:
        async for _ in tts.synthesize("Привет", {}):
            pass

    with pytest.raises(TTSSynthesisError):
        asyncio.run(scenario())
