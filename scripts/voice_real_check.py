"""Проверка реального голосового цикла с запущенным backend и настоящими моделями.

Запуск из backend (backend должен быть поднят с .env и смонтированными моделями):
    uv run python ../scripts/voice_real_check.py
"""

import asyncio
import json
import time
import uuid
from pathlib import Path

import httpx
import websockets

BASE = "http://127.0.0.1:8000"
WS = "ws://127.0.0.1:8000/api/v1/ws"
TEST_WAV = Path("data/models/voice/stt/test_wavs/1.wav")


async def main() -> None:
    started = time.monotonic()
    async with httpx.AsyncClient(base_url=BASE, timeout=120) as client:
        status = (await client.get("/api/v1/voice/status")).json()
        print("voice status:", status)
        if not status["stt"]["available"] or not status["tts"]["available"]:
            raise SystemExit("STT или TTS недоступны — проверьте .env и модели")

        models = (await client.get("/api/v1/models")).json()
        chat_models = [model for model in models if "embed" not in model["name"].lower()]
        if not chat_models:
            raise SystemExit("Нет установленных chat-моделей Ollama")
        model = chat_models[0]["name"]

        with TEST_WAV.open("rb") as wav:
            transcription = (
                await client.post(
                    "/api/v1/voice/transcribe",
                    files={"file": (TEST_WAV.name, wav, "audio/wav")},
                )
            ).json()
        text = transcription["data"]["text"]
        print(f"STT ({transcription['data']['processing_time_ms']} ms): {text!r}")
        if not text.strip():
            raise SystemExit("Пустая транскрипция")

        session_id = (await client.post("/api/v1/sessions")).json()["id"]
        request_id = str(uuid.uuid4())
        timings: dict[str, float] = {}
        segments: list[str] = []
        chunk_count = 0

        async with websockets.connect(WS) as socket:
            await socket.send(
                json.dumps(
                    {
                        "type": "chat.send",
                        "request_id": request_id,
                        "session_id": session_id,
                        "content": "Скажи коротко: привет!",
                        "model": model,
                        "response_mode": "voice",
                    }
                )
            )
            while True:
                event = json.loads(await asyncio.wait_for(socket.recv(), timeout=120))
                kind = event["type"]
                if kind == "chat.delta" and "first_delta" not in timings:
                    timings["first_delta"] = time.monotonic() - started
                elif kind == "voice.segment.started":
                    if "first_segment" not in timings:
                        timings["first_segment"] = time.monotonic() - started
                    segments.append(event["payload"]["segment_id"])
                elif kind == "voice.audio_segment":
                    await socket.recv()  # бинарный PCM16
                    chunk_count += 1
                    if "first_audio" not in timings:
                        timings["first_audio"] = time.monotonic() - started
                elif kind == "voice.segment.end":
                    await socket.send(
                        json.dumps(
                            {
                                "type": "voice.playback.ack",
                                "request_id": request_id,
                                "payload": {"segment_id": event["payload"]["segment_id"]},
                            }
                        )
                    )
                elif kind == "chat.completed":
                    timings["llm_completed"] = time.monotonic() - started
                elif kind == "voice.playback.finished":
                    timings["playback_finished"] = time.monotonic() - started
                    spoken = event["payload"]["spoken_text"]
                    break
                elif kind == "chat.error":
                    raise AssertionError(event["payload"])

        messages = (await client.get(f"/api/v1/sessions/{session_id}/messages")).json()

    for name, value in timings.items():
        print(f"{name:20} {value:.2f}s")
    print("segments:", len(segments), "audio segments:", chunk_count)
    print("spoken:", repr(spoken))
    print("saved: ", repr(messages[1]["content"]), messages[1]["status"])
    assert messages[1]["status"] == "completed"
    assert messages[1]["content"] == spoken
    print("OK")


if __name__ == "__main__":
    asyncio.run(main())
