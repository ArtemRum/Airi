"""Конфигурация приложения. Все настройки приходят из окружения или .env."""

from functools import lru_cache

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
    max_message_length: int = 4000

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
    tts_provider: str = "piper"
    tts_model_path: str = ""
    tts_voice_name: str = "default"
    tts_speed: float = 1.0
    tts_volume: float = 1.0
    voice_max_recording_seconds: int = 60
    voice_max_upload_mb: int = 10
    voice_max_audio_queue_bytes: int = 8_000_000


@lru_cache
def get_settings() -> Settings:
    return Settings()
