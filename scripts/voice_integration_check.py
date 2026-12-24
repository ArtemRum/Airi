"""Интеграция реальной Ollama с голосовым протоколом и тестовым TTS.

TTS здесь подменяется только в этом скрипте: продакшн-код использует Piper.
Скрипт проверяет потоковый конвейер и сохраняемость фактически озвученного текста.

Запуск из backend:
    PYTHONPATH=src uv run python ../scripts/voice_integration_check.py
"""

import asyncio
import tempfile
import time
import uuid
from collections.abc import AsyncIterator

from fastapi.testclient import TestClient

from companion.core.config import Settings
from companion.llm.ollama import OllamaProvider
from companion.main import create_app
from companion.voice.manager import VoiceManager
from companion.voice.providers.tts_protocol import AudioChunk


class ScriptTTS:
    """Небольшие задержки имитируют синтез, но не подменяют реальный протокол."""

    async def synthesize(self, text: str, settings: dict) -> AsyncIterator[AudioChunk]:
        for index in range(2):
            await asyncio.sleep(0.01)
            yield AudioChunk(
                data=f"{index}:{text[:6]}".encode(),
                sample_rate=22050,
            )

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        pass


def main() -> None:
    with tempfile.TemporaryDirectory() as directory:
        settings = Settings(
            database_url=f"sqlite+aiosqlite:///{directory}/voice.db",
            ollama_think=False,
            health_check_timeout=2,
        )
        provider = OllamaProvider(
            settings.ollama_base_url,
            settings.ollama_timeout,
            health_timeout=settings.health_check_timeout,
            think=settings.ollama_think,
        )
        manager = VoiceManager(settings)
        manager.tts = ScriptTTS()
        manager.tts_error = None

        app = create_app(settings, provider=provider, voice_manager=manager)
        started = time.monotonic()

        with TestClient(app) as client:
            health = client.get("/api/v1/health").json()
            if not health["ollama"]["available"]:
                raise SystemExit("Ollama недоступна")
            session_id = client.post("/api/v1/sessions").json()["id"]
            request_id = str(uuid.uuid4())
            timings: dict[str, float] = {}
            segments: list[str] = []

            with client.websocket_connect("/api/v1/ws") as websocket:
                websocket.send_json(
                    {
                        "type": "chat.send",
                        "request_id": request_id,
                        "session_id": session_id,
                        "content": "Скажи коротко: привет из Airi!",
                        "model": "qwen3.5:4b",
                        "response_mode": "voice",
                    }
                )

                audio_count = 0
                while True:
                    event = websocket.receive_json()
                    kind = event["type"]
                    if kind == "chat.delta" and "first_delta" not in timings:
                        timings["first_delta"] = time.monotonic() - started
                    elif kind == "voice.segment.started":
                        if "first_segment" not in timings:
                            timings["first_segment"] = time.monotonic() - started
                        segments.append(event["payload"]["segment_id"])
                    elif kind == "voice.audio_segment":
                        websocket.receive_bytes()
                        audio_count += 1
                        if "first_audio" not in timings:
                            timings["first_audio"] = time.monotonic() - started
                    elif kind == "chat.completed":
                        timings["llm_completed"] = time.monotonic() - started
                        break
                    elif kind == "chat.error":
                        raise AssertionError(event["payload"])

                for segment_id in segments:
                    websocket.send_json(
                        {
                            "type": "voice.playback.ack",
                            "request_id": request_id,
                            "payload": {"segment_id": segment_id},
                        }
                    )
                while True:
                    event = websocket.receive_json()
                    if event["type"] == "voice.playback.finished":
                        timings["playback_finished"] = time.monotonic() - started
                        spoken = event["payload"]["spoken_text"]
                        break
                    if event["type"] == "chat.error":
                        raise AssertionError(event["payload"])

            messages = client.get(f"/api/v1/sessions/{session_id}/messages").json()

        for name, value in timings.items():
            print(f"{name:20} {value:.2f}s")
        print(f"audio segments:      {audio_count}")
        print(f"segments:          {len(segments)}")
        print(f"spoken text:       {spoken!r}")
        print(f"saved text:        {messages[1]['content']!r}")
        print(f"saved status:      {messages[1]['status']}")
        assert messages[1]["status"] == "completed"
        assert messages[1]["content"] == spoken
        assert "first_audio" in timings and "first_delta" in timings
        print("OK")


if __name__ == "__main__":
    main()
