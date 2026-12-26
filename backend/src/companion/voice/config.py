"""Конфигурация голоса, извлечённая из общих Settings."""

from dataclasses import dataclass
from pathlib import Path

from companion.core.config import Settings

# Женский русский голос Piper по умолчанию (Irina, medium).
DEFAULT_PIPER_MODEL = "data/models/voice/ru_RU-irina-medium.onnx"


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
    qwen_tts_service_url: str
    qwen_tts_model_dir: Path
    qwen_tts_language: str
    qwen_tts_chunk_frames: int
    qwen_tts_timeout: float
    tts_speed: float
    tts_volume: float
    max_recording_seconds: int
    max_upload_bytes: int
    max_audio_queue_bytes: int
    speech_behavior_enabled: bool
    speech_fillers_enabled: bool
    speech_filler_threshold_ms: int
    speech_max_fillers_per_response: int
    speech_min_segments_between_fillers: int
    speech_delivery_instructions_enabled: bool
    speech_filler_dir: Path
    speech_filler_fade_in_ms: int
    speech_filler_fade_out_ms: int
    speech_filler_volume: float
    speech_metrics_enabled: bool
    speech_filler_pregen_enabled: bool
    speech_filler_pregen_idle_seconds: int
    speech_filler_pregen_interval_seconds: int
    speech_filler_pregen_min_free_memory_mb: int
    speech_filler_pregen_max_load_per_cpu: float
    speech_filler_pregen_max_gpu_load_percent: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "VoiceConfig":
        backend_root = Path(__file__).resolve().parents[3]
        if settings.tts_model_path:
            model_path = Path(settings.tts_model_path).expanduser()
            if not model_path.is_absolute():
                model_path = (backend_root / model_path).resolve()
        else:
            model_path = (backend_root / DEFAULT_PIPER_MODEL).resolve()
        filler_dir = Path(settings.speech_filler_dir).expanduser()
        if not filler_dir.is_absolute():
            # Speech paths in backend/.env are relative to the backend project root,
            # regardless of whether uvicorn was launched from backend/ or repository root.
            filler_dir = (backend_root / filler_dir).resolve()
        return cls(
            enabled=settings.voice_enabled,
            stt_provider=settings.stt_provider,
            stt_model_dir=Path(settings.stt_model_dir),
            stt_language=settings.stt_language,
            stt_num_threads=max(1, settings.stt_num_threads),
            stt_sample_rate=settings.stt_sample_rate,
            tts_provider=settings.tts_provider,
            tts_model_path=model_path,
            tts_voice_name=(
                settings.tts_voice_name.strip()
                if settings.tts_voice_name.strip() not in ("", "default")
                else "standard"
            ),
            qwen_tts_service_url=settings.qwen_tts_service_url.rstrip("/"),
            qwen_tts_model_dir=Path(settings.qwen_tts_model_dir),
            qwen_tts_language=settings.qwen_tts_language,
            qwen_tts_chunk_frames=max(1, settings.qwen_tts_chunk_frames),
            qwen_tts_timeout=settings.qwen_tts_timeout,
            tts_speed=max(0.25, min(4.0, settings.tts_speed)),
            tts_volume=max(0.0, min(2.0, settings.tts_volume)),
            max_recording_seconds=settings.voice_max_recording_seconds,
            max_upload_bytes=settings.voice_max_upload_mb * 1024 * 1024,
            max_audio_queue_bytes=settings.voice_max_audio_queue_bytes,
            speech_behavior_enabled=settings.speech_behavior_enabled,
            speech_fillers_enabled=settings.speech_fillers_enabled,
            speech_filler_threshold_ms=max(0, settings.speech_filler_threshold_ms),
            speech_max_fillers_per_response=max(0, settings.speech_max_fillers_per_response),
            speech_min_segments_between_fillers=max(
                0, settings.speech_min_segments_between_fillers
            ),
            speech_delivery_instructions_enabled=settings.speech_delivery_instructions_enabled,
            speech_filler_dir=filler_dir,
            speech_filler_fade_in_ms=max(0, min(1000, settings.speech_filler_fade_in_ms)),
            speech_filler_fade_out_ms=max(0, min(1500, settings.speech_filler_fade_out_ms)),
            speech_filler_volume=max(0.05, min(1.0, settings.speech_filler_volume)),
            speech_metrics_enabled=settings.speech_metrics_enabled,
            speech_filler_pregen_enabled=settings.speech_filler_pregen_enabled,
            speech_filler_pregen_idle_seconds=max(10, settings.speech_filler_pregen_idle_seconds),
            speech_filler_pregen_interval_seconds=max(
                2, settings.speech_filler_pregen_interval_seconds
            ),
            speech_filler_pregen_min_free_memory_mb=max(
                512, settings.speech_filler_pregen_min_free_memory_mb
            ),
            speech_filler_pregen_max_load_per_cpu=max(
                0.1, min(2.0, settings.speech_filler_pregen_max_load_per_cpu)
            ),
            speech_filler_pregen_max_gpu_load_percent=max(
                0, min(100, settings.speech_filler_pregen_max_gpu_load_percent)
            ),
        )
