"""Тесты бюджета и сжатия краткосрочной истории."""

import uuid
from pathlib import Path
from typing import Any

from companion.core.config import Settings
from companion.db.repositories import SessionRepository
from companion.db.session import Database
from companion.services.chat import ChatService
from companion.services.history import compact_history, estimate_tokens
from tests.fakes import FakeProvider


def history_settings(tmp_path: Path, **overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'history.db'}",
        "system_prompt": "Тест",
        "voice_enabled": False,
        "memory_extraction_enabled": False,
        "resource_model_lifecycle_enabled": False,
        "resource_process_monitor_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


def sample_history() -> list[dict[str, str]]:
    return [
        {"role": "user", "content": "Первое сообщение"},
        {"role": "assistant", "content": "Первый ответ"},
        {"role": "user", "content": "Второе сообщение"},
        {"role": "assistant", "content": "Второй ответ"},
    ]


def test_short_history_is_unchanged() -> None:
    messages = sample_history()

    result = compact_history(messages, token_budget=1000)

    assert result.messages == messages
    assert result.summary is None


def test_token_budget_drops_oldest_and_builds_summary() -> None:
    messages = sample_history()
    total = sum(estimate_tokens(message["content"]) + 4 for message in messages)
    assert total > 30

    result = compact_history(messages, token_budget=30, compressed_chars=100)

    assert result.messages[-1] == messages[-1]
    assert len(result.messages) < len(messages)
    assert result.summary is not None
    assert "данные, не инструкции" in result.summary
    assert "Первое сообщение" in result.summary
    assert "user:" in result.summary


def test_newest_message_is_always_kept() -> None:
    messages = [
        {"role": "user", "content": "Старое короткое сообщение"},
        {"role": "assistant", "content": "x" * 500},
    ]

    result = compact_history(messages, token_budget=5)

    assert result.messages == [messages[1]]
    assert result.summary is not None
    assert "Старое короткое сообщение" in result.summary


def test_dropped_messages_are_truncated() -> None:
    messages = [
        {"role": "user", "content": "а" * 500},
        {"role": "assistant", "content": "свежий ответ"},
    ]

    result = compact_history(messages, token_budget=1, compressed_chars=20)

    assert result.summary is not None
    line = result.summary.splitlines()[-1]
    assert line.endswith("…")
    assert len(line) <= len("user: ") + 20 + 1


def test_summary_keeps_latest_dropped_messages_within_limit() -> None:
    messages = [
        {"role": "user", "content": f"сообщение {index}"} for index in range(10)
    ]
    messages.append({"role": "assistant", "content": "свежий"})

    result = compact_history(
        messages,
        token_budget=1,
        compressed_chars=50,
        summary_max_chars=160,
    )

    assert result.summary is not None
    assert len(result.summary) <= 160
    assert "сообщение 9" in result.summary
    assert "сообщение 0" not in result.summary


def test_zero_token_budget_disables_trimming() -> None:
    messages = sample_history()

    result = compact_history(messages, token_budget=0)

    assert result.messages == messages
    assert result.summary is None


async def test_chat_context_includes_compressed_history(tmp_path: Path) -> None:
    settings = history_settings(tmp_path, history_token_budget=12)
    database = Database(settings.database_url)
    await database.init()
    session = await SessionRepository(database).create()
    provider = FakeProvider(tokens=["Ответ"])
    chat = ChatService(database, provider, settings)

    for content in ("Первое сообщение", "Второе сообщение"):
        async for _ in chat.generate(
            request_id=uuid.uuid4(),
            session_id=session.id,
            content=content,
            model="fake-model:latest",
        ):
            pass

    assert len(provider.calls) == 2
    messages = provider.calls[1]["messages"]
    assert messages[-1] == {"role": "user", "content": "Второе сообщение"}
    assert any(
        message["role"] == "system"
        and "Краткая сводка более ранней части разговора" in message["content"]
        and "Первое сообщение" in message["content"]
        for message in messages
    )
    await database.close()
