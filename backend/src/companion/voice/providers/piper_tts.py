"""Локальный TTS на базе piper-tts (PiperVoice.synthesize)."""

import asyncio
from collections.abc import AsyncIterator

from companion.voice.config import VoiceConfig
from companion.voice.errors import (
    TTSModelNotFoundError,
    TTSNotConfiguredError,
    TTSSynthesisError,
)
from companion.voice.providers.tts_protocol import AudioChunk

_SENTINEL = object()


class PiperTTS:
    """Модель загружается один раз; синтез выполняется вне event loop."""

    def __init__(self, config: VoiceConfig, provider_name: str | None = None) -> None:
        self._config = config
        self._voice = None
        self._module = None

        if not config.enabled or config.tts_provider != (provider_name or "piper"):
            raise TTSNotConfiguredError("TTS выключен или выбран другой провайдер.")
        if config.tts_model_path is None:
            raise TTSNotConfiguredError("TTS_MODEL_PATH не задан.")
        if not config.tts_model_path.is_file():
            raise TTSModelNotFoundError(f"Модель Piper не найдена: {config.tts_model_path}")
        try:
            import piper_tts
        except ImportError as exc:
            raise TTSNotConfiguredError(
                "piper-tts не установлен. Установите extra voice-tts."
            ) from exc

        self._module = piper_tts
        try:
            self._voice = piper_tts.PiperVoice.load(
                str(config.tts_model_path),
                use_cuda=False,
            )
        except Exception as exc:
            raise TTSModelNotFoundError(f"Не удалось загрузить модель Piper: {exc}") from exc

    async def synthesize(
        self,
        text: str,
        settings: dict[str, object],
    ) -> AsyncIterator[AudioChunk]:
        if self._voice is None or self._module is None:
            raise TTSNotConfiguredError("TTS не готов.")
        speed = float(settings.get("speed", self._config.tts_speed))
        volume = float(settings.get("volume", self._config.tts_volume))
        try:
            synthesis_config = self._module.SynthesisConfig(
                length_scale=1.0 / max(0.25, speed),
                volume=max(0.0, min(2.0, volume)),
            )
            iterator = self._voice.synthesize(text, syn_config=synthesis_config)
            while True:
                chunk = await asyncio.to_thread(next, iterator, _SENTINEL)
                if chunk is _SENTINEL:
                    break
                yield AudioChunk(
                    data=chunk.audio_int16_bytes,
                    sample_rate=chunk.sample_rate,
                    channels=chunk.sample_channels,
                )
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            raise TTSSynthesisError(f"Ошибка синтеза Piper: {exc}") from exc
        finally:
            close = getattr(iterator, "close", None) if "iterator" in locals() else None
            if close is not None:
                await asyncio.to_thread(close)

    async def health_check(self) -> bool:
        return self._voice is not None

    async def aclose(self) -> None:
        self._voice = None
