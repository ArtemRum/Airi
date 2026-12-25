"""Тесты WebSocket-последовательности и сохранения ответов."""

import uuid

from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.llm.protocol import OllamaUnavailableError
from companion.main import create_app
from companion.voice.services.emotion import SYSTEM_EMOTION_INSTRUCTION
from tests.fakes import FakeProvider


def new_session(client: TestClient) -> str:
    response = client.post("/api/v1/sessions")
    assert response.status_code == 201
    return response.json()["id"]


def receive_for_request(websocket, request_id: str) -> dict:
    """Возвращает следующее событие операции, пропуская фоновые memory.*/persona.*."""
    while True:
        event = websocket.receive_json()
        if event.get("request_id") == request_id:
            return event


def test_full_streaming_sequence(client: TestClient, provider: FakeProvider) -> None:
    session_id = new_session(client)
    request_id = str(uuid.uuid4())

    with client.websocket_connect("/api/v1/ws") as websocket:
        websocket.send_json(
            {
                "type": "chat.send",
                "request_id": request_id,
                "session_id": session_id,
                "content": "Привет!",
                "model": "fake-model:latest",
            }
        )

        started = receive_for_request(websocket, request_id)
        deltas = []
        while True:
            event = receive_for_request(websocket, request_id)
            if event["type"] == "chat.delta":
                deltas.append(event)
            elif event["type"] == "chat.completed":
                completed = event
                break
            else:
                pytest_fail = f"Неожиданное событие: {event}"
                raise AssertionError(pytest_fail)

    assert started["type"] == "chat.started"
    assert started["request_id"] == request_id
    assert uuid.UUID(started["payload"]["user_message_id"])
    assert uuid.UUID(started["payload"]["assistant_message_id"])
    assert [item["payload"]["content"] for item in deltas] == ["Привет", ", ", "мир!"]
    assert completed["payload"]["content"] == "Привет, мир!"
    assert completed["payload"]["message_id"] == started["payload"]["assistant_message_id"]

    messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
    assert [item["role"] for item in messages] == ["user", "assistant"]
    assert [item["status"] for item in messages] == ["completed", "completed"]
    assert messages[1]["content"] == "Привет, мир!"
    assert messages[1]["model"] == "fake-model:latest"
    assert provider.calls[0]["model"] == "fake-model:latest"
    assert provider.calls[0]["messages"][0] == {
        "role": "system",
        "content": f"Ты — тестовый компаньон.\n\n{SYSTEM_EMOTION_INSTRUCTION}",
    }
    assert provider.calls[0]["messages"][-1] == {"role": "user", "content": "Привет!"}


def test_history_is_sent_on_second_message(client: TestClient) -> None:
    session_id = new_session(client)

    with client.websocket_connect("/api/v1/ws") as websocket:
        for index in range(2):
            websocket.send_json(
                {
                    "type": "chat.send",
                    "request_id": str(uuid.uuid4()),
                    "session_id": session_id,
                    "content": f"Сообщение {index}",
                    "model": "fake-model:latest",
                }
            )
            while websocket.receive_json()["type"] != "chat.completed":
                pass

    history = client.get(f"/api/v1/sessions/{session_id}/messages").json()
    assert len(history) == 4
    assert client.get("/api/v1/sessions").json()[0]["title"] == "Сообщение 0"


def test_provider_error_keeps_user_message(settings: Settings) -> None:
    provider = FakeProvider(error=OllamaUnavailableError("Ollama недоступна"))
    with TestClient(create_app(settings, provider=provider)) as client:
        session_id = new_session(client)
        request_id = str(uuid.uuid4())

        with client.websocket_connect("/api/v1/ws") as websocket:
            websocket.send_json(
                {
                    "type": "chat.send",
                    "request_id": request_id,
                    "session_id": session_id,
                    "content": "Сообщение с ошибкой",
                    "model": "fake-model:latest",
                }
            )
            events = []
            while True:
                event = receive_for_request(websocket, request_id)
                events.append(event)
                if event["type"] in ("chat.completed", "chat.error"):
                    break

        assert [event["type"] for event in events][0] == "chat.started"
        assert events[-1]["type"] == "chat.error"
        assert events[-1]["payload"]["code"] == "OLLAMA_UNAVAILABLE"
        assert events[-1]["request_id"] == request_id

        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert messages[0]["status"] == "completed"
        assert messages[0]["content"] == "Сообщение с ошибкой"
        assert messages[1]["status"] == "failed"


def test_invalid_payload_returns_error(client: TestClient) -> None:
    with client.websocket_connect("/api/v1/ws") as websocket:
        websocket.send_json({"type": "chat.send", "content": "нет id"})
        event = websocket.receive_json()

    assert event["type"] == "chat.error"
    assert event["payload"]["code"] == "INVALID_MESSAGE"


def test_unknown_session_returns_error(client: TestClient) -> None:
    with client.websocket_connect("/api/v1/ws") as websocket:
        websocket.send_json(
            {
                "type": "chat.send",
                "request_id": str(uuid.uuid4()),
                "session_id": str(uuid.uuid4()),
                "content": "привет",
                "model": "fake-model:latest",
            }
        )
        event = websocket.receive_json()

    assert event["type"] == "chat.error"
    assert event["payload"]["code"] == "SESSION_NOT_FOUND"
