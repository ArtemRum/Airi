"""Тесты голосового WebSocket-протокола и прерываний."""

import uuid

from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.main import create_app
from companion.voice.errors import TTSSynthesisError
from companion.voice.manager import VoiceManager
from tests.fakes import FakeProvider, FakeTTS


def voice_client(
    settings: Settings,
    provider: FakeProvider,
    tts: FakeTTS,
) -> TestClient:
    manager = VoiceManager(settings)
    manager.tts = tts
    manager.tts_error = None
    return create_app(settings, provider=provider, voice_manager=manager)


def new_session(client: TestClient) -> str:
    return client.post("/api/v1/sessions").json()["id"]


def send_voice(ws, session_id: str, content: str = "Привет! Как дела?") -> str:
    request_id = str(uuid.uuid4())
    ws.send_json(
        {
            "type": "chat.send",
            "request_id": request_id,
            "session_id": session_id,
            "content": content,
            "model": "fake-model:latest",
            "response_mode": "voice",
        }
    )
    return request_id


def read_until_completed(ws):
    events = []
    audio = []
    while True:
        event = ws.receive_json()
        events.append(event)
        if event["type"] == "voice.audio_chunk":
            audio.append(ws.receive_bytes())
        if event["type"] in ("chat.completed", "chat.error", "chat.interrupted"):
            return events, audio


def segment_ids(events) -> list[str]:
    return [
        event["payload"]["segment_id"]
        for event in events
        if event["type"] == "voice.segment.started"
    ]


def test_full_voice_sequence_and_ack(settings: Settings) -> None:
    provider = FakeProvider(tokens=["Привет! ", "Как дела?"])
    tts = FakeTTS(chunks_per_segment=2)
    with TestClient(voice_client(settings, provider, tts)) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = send_voice(ws, session_id)
            events, audio = read_until_completed(ws)

            types = [event["type"] for event in events]
            assert types[0] == "chat.started"
            assert "chat.delta" in types
            assert types.count("voice.segment.started") == 2
            assert types.count("voice.audio_chunk") == 4
            assert types.count("voice.segment.end") == 2
            assert "chat.completed" in types
            assert all(event["request_id"] == request_id for event in events)
            assert len(audio) == 4
            assert tts.calls == ["Привет!", "Как дела?"]

            for segment_id in segment_ids(events):
                ws.send_json(
                    {
                        "type": "voice.playback.ack",
                        "request_id": request_id,
                        "payload": {"segment_id": segment_id},
                    }
                )
            while True:
                event = ws.receive_json()
                if event["type"] == "voice.playback.finished":
                    break

        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert [item["status"] for item in messages] == ["completed", "completed"]
        assert messages[1]["content"] == "Привет! Как дела?"
        assert provider.calls[0]["messages"][-1] == {"role": "user", "content": "Привет! Как дела?"}


def test_interrupt_after_one_segment(settings: Settings) -> None:
    provider = FakeProvider(tokens=["Привет! ", "Очень длинный ответ без конца."])
    tts = FakeTTS(chunks_per_segment=1)
    with TestClient(voice_client(settings, provider, tts)) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = send_voice(ws, session_id)
            events, _ = read_until_completed(ws)
            ids = segment_ids(events)
            assert len(ids) == 2

            ws.send_json(
                {
                    "type": "voice.playback.ack",
                    "request_id": request_id,
                    "payload": {"segment_id": ids[0]},
                }
            )
            ws.send_json({"type": "chat.interrupt", "request_id": request_id})
            interrupted = ws.receive_json()

            # повторная команда идемпотентна
            ws.send_json({"type": "chat.interrupt", "request_id": request_id})

        assert interrupted["type"] == "chat.interrupted"
        assert interrupted["payload"]["spoken_text"] == "Привет!"
        assert interrupted["payload"]["status"] == "interrupted"

        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert messages[1]["status"] == "interrupted"
        assert messages[1]["content"] == "Привет!"


def test_interrupt_before_any_ack(settings: Settings) -> None:
    provider = FakeProvider(tokens=["Привет! ", "Второй сегмент."])
    with TestClient(voice_client(settings, provider, FakeTTS())) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = send_voice(ws, session_id)
            read_until_completed(ws)
            ws.send_json({"type": "chat.interrupt", "request_id": request_id})
            event = ws.receive_json()

        assert event["type"] == "chat.interrupted"
        assert event["payload"]["spoken_text"] == ""

        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert messages[1]["status"] == "interrupted"
        assert messages[1]["content"] == ""


def test_tts_error_keeps_only_acknowledged_text(settings: Settings) -> None:
    provider = FakeProvider(tokens=["Привет! ", "Второй сегмент."])
    tts = FakeTTS(error=TTSSynthesisError("синтез недоступен"))
    with TestClient(voice_client(settings, provider, tts)) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = send_voice(ws, session_id)
            events, _ = read_until_completed(ws)
            assert any(event["type"] == "chat.error" for event in events)

            ids = segment_ids(events)
            if ids:
                ws.send_json(
                    {
                        "type": "voice.playback.ack",
                        "request_id": request_id,
                        "payload": {"segment_id": ids[0]},
                    }
                )
                ws.send_json({"type": "chat.interrupt", "request_id": request_id})

        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert messages[0]["status"] == "completed"
        assert messages[1]["content"] in ("", "Привет!")


def test_voice_unavailable_falls_back_to_text(
    settings: Settings,
    voice_manager: VoiceManager,
) -> None:
    provider = FakeProvider(tokens=["Привет!"])
    app = create_app(settings, provider=provider, voice_manager=voice_manager)
    with TestClient(app) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            send_voice(ws, session_id)
            types = []
            while True:
                event = ws.receive_json()
                types.append(event["type"])
                if event["type"] == "chat.completed":
                    break

        assert "voice.unavailable" in types
        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert messages[1]["status"] == "completed"
        assert messages[1]["content"] == "Привет!"


def test_text_mode_is_unchanged(settings: Settings) -> None:
    provider = FakeProvider(tokens=["Привет", ", мир!"])
    with TestClient(voice_client(settings, provider, FakeTTS())) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = str(uuid.uuid4())
            ws.send_json(
                {
                    "type": "chat.send",
                    "request_id": request_id,
                    "session_id": session_id,
                    "content": "Привет",
                    "model": "fake-model:latest",
                }
            )
            types = []
            while True:
                event = ws.receive_json()
                types.append(event["type"])
                if event["type"] == "chat.completed":
                    break

        assert types == ["chat.started", "chat.delta", "chat.delta", "chat.completed"]
        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert messages[1]["content"] == "Привет, мир!"



def test_tts_failure_releases_connection_for_next_message(
    settings: Settings,
) -> None:
    provider = FakeProvider(tokens=["Привет!"])
    tts = FakeTTS(error=TTSSynthesisError("синтез недоступен"))

    with TestClient(voice_client(settings, provider, tts)) as client:
        session_id = new_session(client)

        with client.websocket_connect("/api/v1/ws") as ws:
            first_request_id = send_voice(ws, session_id)

            while True:
                event = ws.receive_json()

                if (
                    event["request_id"] == first_request_id
                    and event["type"] in ("chat.completed", "chat.error")
                ):
                    terminal_event = event
                    break

            assert terminal_event["type"] == "chat.error"

            second_request_id = str(uuid.uuid4())

            ws.send_json({
                "type": "chat.send",
                "request_id": second_request_id,
                "session_id": session_id,
                "content": "Следующее сообщение",
                "model": "fake-model:latest",
                "response_mode": "text",
            })

            response = ws.receive_json()

            # Освобождаем первую операцию, прежде чем проверять результат.
            # Это необходимо для чистого завершения тестового WebSocket.
            if response["type"] != "chat.started":
                ws.send_json({
                    "type": "chat.interrupt",
                    "request_id": first_request_id,
                })

                while True:
                    cleanup_event = ws.receive_json()

                    if (
                        cleanup_event["type"] == "chat.interrupted"
                        and cleanup_event["request_id"] == first_request_id
                    ):
                        break

            assert response["type"] == "chat.started"
            assert response["request_id"] == second_request_id

            while True:
                event = ws.receive_json()

                if (
                    event["type"] == "chat.completed"
                    and event["request_id"] == second_request_id
                ):
                    break
                    
            messages = client.get(
                f"/api/v1/sessions/{session_id}/messages"
            ).json()

            assert messages[0]["status"] == "completed"
            assert messages[1]["status"] == "failed"
            assert messages[1]["content"] == ""
