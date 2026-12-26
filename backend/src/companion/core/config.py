"""Конфигурация приложения. Все настройки приходят из окружения или .env."""

from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_host: str = "127.0.0.1"
    app_port: int = 8000

    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_timeout: float = 120.0
    health_check_timeout: float = 2.0
    ollama_think: bool = False

    database_url: str = "sqlite+aiosqlite:///./data/companion.db"

    system_prompt: str = "You are a helpful AI companion."
    history_limit: int = 30
    # Бюджет токенов на историю; старые сообщения сворачиваются в системную сводку.
    # 0 — не ограничивать по токенам.
    history_token_budget: int = 4000
    history_compressed_message_chars: int = 200
    history_summary_max_chars: int = 1600
    max_message_length: int = 4000

    allowed_hosts: list[str] = Field(
        default_factory=lambda: ["127.0.0.1", "localhost", "::1"]
    )
    cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://127.0.0.1:5173",
            "http://localhost:5173",
            "http://127.0.0.1:3000",
            "http://localhost:3000",
        ]
    )

    # Голосовой интерфейс (опциональные зависимости и модели)
    voice_enabled: bool = True
    stt_provider: str = "sherpa_onnx"
    stt_model_dir: str = "./data/models/voice/stt"
    stt_language: str = "ru"
    stt_num_threads: int = 2
    stt_sample_rate: int = 16000
    tts_provider: str = "qwen3_tts"
    tts_model_path: str = ""
    qwen_tts_service_url: str = "http://127.0.0.1:8765"
    qwen_tts_model_dir: str = "./data/models/voice/qwen3-tts-gguf"
    qwen_tts_language: str = "Russian"
    qwen_tts_chunk_frames: int = 2048
    qwen_tts_timeout: float = 120.0
    tts_voice_name: str = "default"
    tts_speed: float = 1.0
    tts_volume: float = 1.0
    voice_max_recording_seconds: int = 60
    voice_max_upload_mb: int = 10
    voice_max_audio_queue_bytes: int = 8_000_000
    voice_natural_disfluencies_enabled: bool = True

    # Speech Behavior: естественная манера речи между сегментами
    speech_behavior_enabled: bool = True
    speech_fillers_enabled: bool = True
    speech_filler_threshold_ms: int = 1200
    speech_max_fillers_per_response: int = 4
    speech_min_segments_between_fillers: int = 1
    speech_delivery_instructions_enabled: bool = True
    speech_filler_dir: str = "./data/models/voice/fillers"
    speech_filler_fade_in_ms: int = 180
    speech_filler_fade_out_ms: int = 220
    speech_filler_volume: float = 0.35
    speech_metrics_enabled: bool = True
    speech_filler_pregen_enabled: bool = True
    speech_filler_pregen_idle_seconds: int = 90
    speech_filler_pregen_interval_seconds: int = 8
    speech_filler_pregen_min_free_memory_mb: int = 2048
    speech_filler_pregen_max_load_per_cpu: float = 0.75
    speech_filler_pregen_max_gpu_load_percent: int = 35

    # Memory Engine: компактный контекст и контролируемый захват эпизодов
    memory_enabled: bool = True
    memory_context_enabled: bool = True
    memory_context_token_budget: int = 600
    memory_context_max_items: int = 5
    memory_context_item_chars: int = 500
    memory_core_max_items: int = 4
    memory_capture_enabled: bool = True
    memory_capture_min_chars: int = 40
    memory_capture_max_chars: int = 1200
    memory_capture_importance: float = Field(default=0.6, ge=0.0, le=1.0)
    memory_capture_confidence: float = Field(default=0.8, ge=0.0, le=1.0)
    # TTL рабочих заметок по умолчанию; 0 — не назначать срок автоматически.
    memory_working_ttl_hours: float = 24.0

    # Извлечение фактов через LLM (используется существующий LLMProvider)
    memory_extraction_enabled: bool = True
    memory_extraction_model: str = ""  # пусто — модель из завершённого хода
    memory_extraction_timeout: float = 60.0
    memory_extraction_retry_delay: float = 30.0
    memory_extraction_min_chars: int = 30
    memory_extraction_max_items: int = 12

    # Координация активного диалога и фоновых задач
    resource_coordinator_enabled: bool = True
    # Выгрузка моделей Ollama и Qwen3-TTS после полного простоя
    resource_model_lifecycle_enabled: bool = True
    resource_model_idle_unload_seconds: float = 900.0
    resource_model_check_interval_seconds: float = 30.0
    # Наблюдение RSS/CPU процессов Ollama и Qwen runtime; 0 — бюджет не ограничен
    resource_process_monitor_enabled: bool = True
    resource_process_rss_budget_mb: float = 0.0
    resource_process_cpu_budget_percent: float = 0.0

    # Фоновая очередь задач (SQLite, без внешнего брокера)
    memory_job_enabled: bool = True
    memory_job_poll_interval: float = 2.0
    memory_job_lease_seconds: int = 120
    memory_job_max_attempts: int = 3
    memory_job_batch_size: int = 4
    memory_job_min_free_memory_mb: int = 256

    # Гибридный поиск
    memory_embedding_enabled: bool = True
    memory_embedding_model: str = ""  # пусто — семантический поиск выключен
    memory_embedding_dimension: int = 768
    memory_embedding_timeout: float = 20.0
    memory_embedding_retry_delay: float = 30.0
    memory_search_fts_limit: int = 10
    memory_search_dense_limit: int = 10
    memory_search_dense_min_score: float = 0.5
    memory_search_rrf_k: int = 60
    memory_search_max_results: int = 15

    # Sleep Engine и Prospective Memory
    memory_consolidation_enabled: bool = True
    # interval — раз в memory_consolidation_interval_seconds после простоя;
    # nightly — один раз за локальную дату внутри ночного окна [start, end).
    memory_consolidation_schedule: Literal["interval", "nightly"] = "interval"
    memory_consolidation_idle_seconds: int = 900
    memory_consolidation_interval_seconds: int = 3600
    memory_consolidation_night_start_hour: int = Field(default=3, ge=0, le=23)
    memory_consolidation_night_end_hour: int = Field(default=6, ge=0, le=23)
    memory_prospective_check_interval: int = 300

    # LLM-подтверждение нечётких дубликатов во время консолидации
    memory_consolidation_llm_dedup_enabled: bool = True
    memory_consolidation_llm_dedup_model: str = ""  # пусто — chat-модель из Ollama
    memory_consolidation_llm_dedup_timeout: float = 30.0
    memory_consolidation_llm_dedup_min_similarity: float = 0.45
    memory_consolidation_llm_dedup_max_pairs: int = 5
    memory_consolidation_llm_dedup_min_confidence: float = 0.8

    # Дневник Airi: LLM-сводка прошедших дней в Sleep Engine
    memory_diary_enabled: bool = True
    memory_diary_model: str = ""  # пусто — модель извлечения или первая chat-модель Ollama
    memory_diary_timeout: float = 60.0
    memory_diary_max_chars: int = Field(default=1200, ge=50, le=4000)
    memory_diary_max_days_per_run: int = Field(default=3, ge=1, le=30)
    memory_diary_max_input_chars: int = Field(default=6000, ge=500, le=30000)


@lru_cache
def get_settings() -> Settings:
    return Settings()
