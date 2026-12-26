"""Тесты голосового WebSocket-протокола и прерываний."""

import uuid

from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.main import create_app
from companion.voice.errors import QwenTTSServiceError, TTSSynthesisError
from companion.voice.manager import VoiceManager
from tests.fakes import FakeProvider, FakeTTS


def voice_client(
    settings: Settings,
    provider: FakeProvider,
    tts: FakeTTS,
) -> TestClient:
    # Паузы и ожидание ACK между фразами проверяются в test_speech_behavior.py.
    settings = settings.model_copy(update={"speech_behavior_enabled": False})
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


def _receive_until(
    ws,
    stop_types: set[str],
    *,
    auto_ack: bool = False,
    request_id: str | None = None,
):
    """Читает WS-события до stop_types, при необходимости подтверждая основные сегменты."""
    events = []
    audio = []
    filler_ids: set[str] = set()
    while True:
        event = ws.receive_json()
        if request_id is not None and event.get("request_id") != request_id:
            # Фоновые события persona.*/memory.* не входят в поток операции.
            continue
        events.append(event)
        if event["type"] == "voice.segment.started":
            if event["payload"].get("filler"):
                filler_ids.add(event["payload"]["segment_id"])
        elif event["type"] == "voice.audio_segment":
            audio.append(ws.receive_bytes())
            segment_id = event["payload"]["segment_id"]
            if auto_ack and request_id and segment_id not in filler_ids:
                ws.send_json(
                    {
                        "type": "voice.playback.ack",
                        "request_id": request_id,
                        "payload": {"segment_id": segment_id},
                    }
                )
        if event["type"] in stop_types:
            return events, audio


def read_until_playback_finished(ws, request_id: str):
    return _receive_until(
        ws, {"voice.playback.finished"}, auto_ack=True, request_id=request_id
    )


def segment_ids(events) -> list[str]:
    return [
        event["payload"]["segment_id"]
        for event in events
        if event["type"] == "voice.segment.started"
        and not event["payload"].get("filler")
    ]


def test_full_voice_sequence_and_ack(settings: Settings) -> None:
    provider = FakeProvider(tokens=["Привет! ", "Как дела?"])
    tts = FakeTTS(chunks_per_segment=2)
    with TestClient(voice_client(settings, provider, tts)) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = send_voice(ws, session_id)
            events, audio = read_until_playback_finished(ws, request_id)

            types = [event["type"] for event in events]
            assert types[0] == "chat.started"
            assert "chat.delta" in types
            assert types.count("voice.segment.started") == 2
            assert types.count("voice.audio_segment") == 2
            assert types.count("voice.segment.end") == 2
            assert "chat.completed" in types
            assert "voice.playback.finished" in types
            assert all(event["request_id"] == request_id for event in events)
            assert len(audio) == 2
            # Два внутренних TTS-фрагмента собраны в один бинарный блок на фразу.
            assert all(len(packet) > 0 for packet in audio)
            assert tts.calls == ["Привет!", "Как дела?"]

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
            main_ids: list[str] = []
            filler_ids: set[str] = set()
            first_acked = False
            while True:
                event = ws.receive_json()
                if event.get("request_id") != request_id:
                    continue
                if event["type"] == "voice.segment.started":
                    if event["payload"].get("filler"):
                        filler_ids.add(event["payload"]["segment_id"])
                    else:
                        main_ids.append(event["payload"]["segment_id"])
                elif event["type"] == "voice.audio_segment":
                    ws.receive_bytes()
                    sid = event["payload"]["segment_id"]
                    if not first_acked and sid not in filler_ids:
                        ws.send_json(
                            {
                                "type": "voice.playback.ack",
                                "request_id": request_id,
                                "payload": {"segment_id": sid},
                            }
                        )
                        first_acked = True
                if first_acked and len(main_ids) >= 2:
                    break

            assert len(main_ids) == 2
            ws.send_json({"type": "chat.interrupt", "request_id": request_id})
            while True:
                interrupted = ws.receive_json()
                if interrupted.get("request_id") != request_id:
                    continue
                if interrupted["type"] == "voice.audio_segment":
                    ws.receive_bytes()
                    continue
                if interrupted["type"] == "chat.interrupted":
                    break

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
            _receive_until(ws, {"chat.completed"}, request_id=request_id)
            ws.send_json({"type": "chat.interrupt", "request_id": request_id})
            while True:
                event = ws.receive_json()
                if event.get("request_id") != request_id:
                    continue
                if event["type"] == "voice.audio_segment":
                    ws.receive_bytes()
                    continue
                if event["type"] == "chat.interrupted":
                    break

        assert event["type"] == "chat.interrupted"
        assert event["payload"]["spoken_text"] == ""

        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert messages[1]["status"] == "interrupted"
        assert messages[1]["content"] == ""


def test_tts_error_skips_failed_segment_without_breaking_response(settings: Settings) -> None:
    """Ошибка одного сегмента не разрушает весь ответ."""

    class FailsFirst(FakeTTS):
        async def synthesize(self, text: str, settings: dict):
            if not self.calls:
                self.calls.append(text)
                raise TTSSynthesisError("синтез недоступен")
            async for chunk in super().synthesize(text, settings):
                yield chunk

    provider = FakeProvider(tokens=["Привет! ", "Второй сегмент."])
    with TestClient(voice_client(settings, provider, FailsFirst())) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = send_voice(ws, session_id)
            events, _ = read_until_playback_finished(ws, request_id)
            assert not any(event["type"] == "chat.error" for event in events)
            assert any(event["type"] == "chat.completed" for event in events)

        messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()
        assert messages[1]["status"] == "completed"
        assert messages[1]["content"] == "Второй сегмент."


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
    tts = FakeTTS(error=QwenTTSServiceError("TTS-сервис недоступен"))

    with TestClient(voice_client(settings, provider, tts)) as client:
        session_id = new_session(client)

        with client.websocket_connect("/api/v1/ws") as ws:
            first_request_id = send_voice(ws, session_id)

            terminal_event = None
            while True:
                event = ws.receive_json()
                if event.get("request_id") != first_request_id:
                    continue
                if event["type"] == "voice.audio_segment":
                    ws.receive_bytes()
                    continue
                if event["type"] == "chat.error":
                    terminal_event = event
                    break

            assert terminal_event is not None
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


def test_voice_mode_asks_llm_for_contextual_disfluencies_and_keeps_them_in_text(
    settings: Settings,
) -> None:
    provider = FakeProvider(tokens=["Нуу... ", "я бы здесь начала с причины."])
    tts = FakeTTS(chunks_per_segment=1)
    with TestClient(voice_client(settings, provider, tts)) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = send_voice(ws, session_id)
            events, _audio = read_until_playback_finished(ws, request_id)
            completed = next(event for event in events if event["type"] == "chat.completed")
            assert completed["payload"]["content"] == "Нуу... я бы здесь начала с причины."

    system_prompt = provider.calls[0]["messages"][0]["content"]
    assert "разговорные заминки" in system_prompt
    assert "НЕПОСРЕДСТВЕННО ВНУТРИ" in system_prompt
    assert "Сейчас подумаю" in system_prompt
    assert tts.calls == ["Нуу... я бы здесь начала с причины."]


def test_voice_disfluencies_can_be_disabled(settings: Settings) -> None:
    provider = FakeProvider(tokens=["Привет!"])
    disabled = settings.model_copy(update={"voice_natural_disfluencies_enabled": False})
    with TestClient(voice_client(disabled, provider, FakeTTS(chunks_per_segment=1))) as client:
        session_id = new_session(client)
        with client.websocket_connect("/api/v1/ws") as ws:
            request_id = send_voice(ws, session_id)
            read_until_playback_finished(ws, request_id)
    system_prompt = provider.calls[0]["messages"][0]["content"]
    assert "разговорные заминки" not in system_prompt
