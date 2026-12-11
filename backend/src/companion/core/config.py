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


@lru_cache
def get_settings() -> Settings:
    return Settings()
