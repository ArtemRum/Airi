"""Тесты запуска и состояния приложения."""

from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.main import create_app
from tests.fakes import FakeProvider


def test_health_reports_ollama_available(client: TestClient) -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["ollama"]["available"] is True
    assert body["ollama"]["base_url"] == "http://127.0.0.1:11434"


def test_app_starts_without_ollama(settings: Settings) -> None:
    """Недоступность Ollama не должна мешать запуску backend."""
    app = create_app(settings, provider=FakeProvider(available=False))

    with TestClient(app) as test_client:
        response = test_client.get("/api/v1/health")
        sessions = test_client.get("/api/v1/sessions")

    assert response.status_code == 200
    assert response.json()["ollama"]["available"] is False
    assert sessions.status_code == 200
    assert sessions.json() == []


def test_models_endpoint(client: TestClient) -> None:
    response = client.get("/api/v1/models")

    assert response.status_code == 200
    assert response.json() == [
        {"name": "fake-model:latest", "size": 1000, "modified_at": None}
    ]
