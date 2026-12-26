"""Проверка полного цикла: Frontend-протокол -> Backend -> Ollama -> SQLite.

Запуск из каталога backend:
    uv run python ../scripts/integration_check.py
    uv run python ../scripts/integration_check.py --session <id> --verify-only
"""

import argparse
import asyncio
import json
import uuid

import httpx
import websockets

BASE = "http://127.0.0.1:8000"
WS_URL = "ws://127.0.0.1:8000/api/v1/ws"


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", default=None)
    parser.add_argument("--session", default=None)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()

    async with httpx.AsyncClient(base_url=BASE, timeout=120) as client:
        health = (await client.get("/api/v1/health")).json()
        print(f"health: {health}")
        if not health["ollama"]["available"]:
            raise SystemExit("Ollama недоступна")

        models = (await client.get("/api/v1/models")).json()
        print(f"models: {[model['name'] for model in models]}")
        chat_models = [model for model in models if "embed" not in model["name"].lower()]
        if not chat_models:
            raise SystemExit("Нет установленных chat-моделей Ollama")

        session_id = args.session
        if not args.verify_only:
            if session_id is None:
                created = await client.post("/api/v1/sessions")
                created.raise_for_status()
                session_id = created.json()["id"]
            model = args.model or chat_models[0]["name"]
            request_id = str(uuid.uuid4())
            print(f"session={session_id} model={model} request={request_id}")

            async with websockets.connect(WS_URL) as socket:
                await socket.send(
                    json.dumps(
                        {
                            "type": "chat.send",
                            "request_id": request_id,
                            "session_id": session_id,
                            "content": "Скажи коротко: привет из Airi!",
                            "model": model,
                        }
                    )
                )
                chunks: list[str] = []
                while True:
                    event = json.loads(await asyncio.wait_for(socket.recv(), timeout=120))
                    if "request_id" not in event:
                        # Память и персона публикуют служебные события без request_id.
                        continue
                    if event["request_id"] != request_id:
                        raise AssertionError("request_id не совпадает")
                    if event["type"] == "chat.started":
                        print("started:", event["payload"])
                    elif event["type"] == "chat.delta":
                        chunks.append(event["payload"]["content"])
                    elif event["type"] == "chat.completed":
                        print("completed:", event["payload"]["content"][:200])
                        break
                    elif event["type"] == "chat.error":
                        raise AssertionError(f"chat.error: {event['payload']}")
                print(f"delta count: {len(chunks)}")

        assert session_id is not None
        messages = (await client.get(f"/api/v1/sessions/{session_id}/messages")).json()
        for message in messages:
            print(f"  {message['role']:9} {message['status']:10} {message['content'][:100]!r}")
        if not args.verify_only:
            assert len(messages) == 2, "Ожидались два сообщения"
            assert messages[0]["status"] == "completed"
            assert messages[1]["status"] == "completed"
        print(f"SESSION_ID={session_id}")
        print("OK")


if __name__ == "__main__":
    asyncio.run(main())
