"""Тесты Alembic: чистая БД, legacy-БД и downgrade/upgrade."""

import sqlite3
import uuid
from pathlib import Path

import pytest
from alembic import command

from companion.db.migrations import _config
from companion.db.repositories import SessionRepository
from companion.db.session import Database

REQUIRED_TABLES = {
    "sessions",
    "profile",
    "messages",
    "memory_items",
    "memory_sources",
    "memory_relations",
    "memory_turns",
    "memory_entities",
    "memory_item_entities",
    "memory_embeddings",
    "memory_audit_log",
    "memory_suggestions",
    "memory_consolidation_runs",
    "memory_diary_entries",
    "background_jobs",
    "memory_fts",
    "persona_identity",
    "persona_settings",
    "persona_traits",
    "persona_affective_state",
    "persona_state_events",
    "persona_observations",
    "persona_proposals",
    "persona_history",
    "persona_initiative_events",
    "alembic_version",
}


def tables(path: Path) -> set[str]:
    with sqlite3.connect(path) as connection:
        rows = connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    return {row[0] for row in rows}


def version(path: Path) -> str:
    with sqlite3.connect(path) as connection:
        return str(connection.execute("SELECT version_num FROM alembic_version").fetchone()[0])


async def test_fresh_database_gets_all_tables(tmp_path: Path) -> None:
    path = tmp_path / "fresh.db"
    database = Database(f"sqlite+aiosqlite:///{path}")
    await database.init()
    assert REQUIRED_TABLES <= tables(path)
    assert version(path) == "0006_memory_diary"
    await database.close()


async def test_legacy_database_is_stamped_without_data_loss(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    url = f"sqlite+aiosqlite:///{path}"
    # Имитируем БД, созданную старым create_all: baseline-схема без alembic_version.
    command.upgrade(_config(url), "0001_baseline")
    session_id = uuid.uuid4()
    with sqlite3.connect(path) as connection:
        connection.execute(
            "INSERT INTO sessions (id, title, created_at, updated_at) VALUES (?, ?, ?, ?)",
            (session_id.hex, "Старый разговор", "2026-12-01 10:00:00", "2026-12-01 10:00:00"),
        )
        connection.execute("DROP TABLE alembic_version")

    upgraded = Database(url)
    await upgraded.init()
    assert REQUIRED_TABLES <= tables(path)
    assert version(path) == "0006_memory_diary"
    assert await SessionRepository(upgraded).get(session_id) is not None
    await upgraded.close()


async def test_downgrade_and_upgrade_keep_application_tables(tmp_path: Path) -> None:
    path = tmp_path / "downgrade.db"
    url = f"sqlite+aiosqlite:///{path}"
    database = Database(url)
    await database.init()
    await database.close()

    command.downgrade(_config(url), "0002_memory_engine")
    remaining = tables(path)
    assert {"sessions", "profile", "messages"} <= remaining
    assert not {
        "memory_turns",
        "memory_entities",
        "memory_item_entities",
        "memory_embeddings",
        "memory_audit_log",
        "memory_suggestions",
        "memory_consolidation_runs",
        "memory_diary_entries",
        "memory_fts",
        "background_jobs",
        "persona_identity",
        "persona_settings",
        "persona_traits",
        "persona_affective_state",
        "persona_state_events",
        "persona_observations",
        "persona_proposals",
        "persona_history",
        "persona_initiative_events",
    } & remaining
    assert "memory_items" in remaining  # таблицы этапа I сохраняются
    assert version(path) == "0002_memory_engine"

    command.upgrade(_config(url), "head")
    assert REQUIRED_TABLES <= tables(path)
    assert version(path) == "0006_memory_diary"


def test_unsupported_dialect_is_rejected() -> None:
    from companion.db.migrations import run_migrations

    with pytest.raises(ValueError):
        run_migrations("postgresql+asyncpg://localhost/db")
