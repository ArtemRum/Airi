"""Локальный STT на базе sherpa-onnx (offline transducer)."""

import asyncio
import time
from array import array
from pathlib import Path

from companion.voice.audio.processing import resample_pcm16, to_float32
from companion.voice.config import VoiceConfig
from companion.voice.errors import (
    STTModelNotFoundError,
    STTNotConfiguredError,
)
from companion.voice.providers.stt_protocol import TranscriptionResult


def _pick(directory: Path, names: tuple[str, ...]) -> str | None:
    for name in names:
        candidate = directory / name
        if candidate.is_file():
            return str(candidate)
    return None


class SherpaOnnxSTT:
    """Один recognizer на процесс; доступ к нему сериализуется локом."""

    def __init__(self, config: VoiceConfig) -> None:
        self._config = config
        self._lock = asyncio.Lock()
        self._recognizer = None

        if not config.enabled or config.stt_provider != "sherpa_onnx":
            raise STTNotConfiguredError("STT выключен или выбран другой провайдер.")
        try:
            import sherpa_onnx
        except ImportError as exc:
            raise STTNotConfiguredError(
                "sherpa-onnx не установлен. Установите extra voice-stt."
            ) from exc

        model_dir = config.stt_model_dir
        tokens = _pick(model_dir, ("tokens.txt",))
        encoder = _pick(model_dir, ("encoder.int8.onnx", "encoder.onnx"))
        decoder = _pick(model_dir, ("decoder.int8.onnx", "decoder.onnx"))
        joiner = _pick(model_dir, ("joiner.int8.onnx", "joiner.onnx"))
        missing = [
            name
            for name, path in (
                ("tokens.txt", tokens),
                ("encoder", encoder),
                ("decoder", decoder),
                ("joiner", joiner),
            )
            if path is None
        ]
        if missing:
            raise STTModelNotFoundError(
                f"В {model_dir} отсутствуют файлы модели: {', '.join(missing)}."
            )

        self._recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
            tokens=tokens,
            encoder=encoder,
            decoder=decoder,
            joiner=joiner,
            num_threads=config.stt_num_threads,
            sample_rate=config.stt_sample_rate,
            feature_dim=80,
            decoding_method="greedy_search",
            provider="cpu",
        )

    async def transcribe(self, audio: bytes, sample_rate: int) -> TranscriptionResult:
        started = time.perf_counter()
        samples = array("h")
        samples.frombytes(audio[: len(audio) // 2 * 2])
        duration_ms = int(len(samples) / sample_rate * 1000)
        resampled = resample_pcm16(samples, sample_rate, self._config.stt_sample_rate)
        floats = to_float32(resampled)

        async with self._lock:
            text = await asyncio.to_thread(self._recognize, floats)
        return TranscriptionResult(
            text=text,
            language=self._config.stt_language,
            duration_ms=duration_ms,
            processing_time_ms=int((time.perf_counter() - started) * 1000),
        )

    def _recognize(self, samples: list[float]) -> str:
        stream = self._recognizer.create_stream()
        stream.accept_waveform(self._config.stt_sample_rate, samples)
        self._recognizer.decode_stream(stream)
        result = getattr(stream, "result", None)
        text = getattr(result, "text", None)
        if not isinstance(text, str):
            text = str(result or "")
        return text.strip()

    async def health_check(self) -> bool:
        return self._recognizer is not None

    async def aclose(self) -> None:
        self._recognizer = None
