"""Конфигурация голоса, извлечённая из общих Settings."""

from dataclasses import dataclass
from pathlib import Path

from companion.core.config import Settings


@dataclass(frozen=True)
class VoiceConfig:
    enabled: bool
    stt_provider: str
    stt_model_dir: Path
    stt_language: str
    stt_num_threads: int
    stt_sample_rate: int
    tts_provider: str
    tts_model_path: Path | None
    tts_voice_name: str
    tts_speed: float
    tts_volume: float
    max_recording_seconds: int
    max_upload_bytes: int
    max_audio_queue_bytes: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "VoiceConfig":
        model_path = Path(settings.tts_model_path) if settings.tts_model_path else None
        return cls(
            enabled=settings.voice_enabled,
            stt_provider=settings.stt_provider,
            stt_model_dir=Path(settings.stt_model_dir),
            stt_language=settings.stt_language,
            stt_num_threads=max(1, settings.stt_num_threads),
            stt_sample_rate=settings.stt_sample_rate,
            tts_provider=settings.tts_provider,
            tts_model_path=model_path,
            tts_voice_name=settings.tts_voice_name,
            tts_speed=max(0.25, min(4.0, settings.tts_speed)),
            tts_volume=max(0.0, min(2.0, settings.tts_volume)),
            max_recording_seconds=settings.voice_max_recording_seconds,
            max_upload_bytes=settings.voice_max_upload_mb * 1024 * 1024,
            max_audio_queue_bytes=settings.voice_max_audio_queue_bytes,
        )
