"""Общие фикстуры: временная БД и подменяемый LLM-провайдер."""

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

# Starlette TestClient обращается к приложению как к "testserver".
os.environ["ALLOWED_HOSTS"] = '["testserver"]'


from companion.core.config import Settings  # noqa: E402
from companion.main import create_app  # noqa: E402
from companion.voice.manager import VoiceManager  # noqa: E402
from tests.fakes import FakeProvider  # noqa: E402


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    # Тесты не должны загружать локальные модели из backend/.env
    return Settings(
        database_url=f"sqlite+aiosqlite:///{tmp_path / 'companion.db'}",
        system_prompt="Ты — тестовый компаньон.",
        health_check_timeout=0.2,
        voice_enabled=False,
        resource_model_lifecycle_enabled=False,
        resource_process_monitor_enabled=False,
    )


@pytest.fixture
def provider() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def client(settings: Settings, provider: FakeProvider) -> Iterator[TestClient]:
    app = create_app(settings, provider=provider)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def voice_manager(settings: Settings, tmp_path: Path) -> VoiceManager:
    """Голос включён, но моделей нет: оба провайдера недоступны."""
    test_settings = settings.model_copy(
        update={
            "voice_enabled": True,
            "stt_model_dir": str(tmp_path / "missing-stt"),
            "tts_model_path": "",
            # Изоляция от локального Qwen runtime на 8765: тесты не должны
            # зависеть от запущенных пользовательских сервисов.
            "qwen_tts_service_url": "http://127.0.0.1:9",
        }
    )
    return VoiceManager(test_settings)
