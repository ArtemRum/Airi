"""Прикладное применение Alembic-миграций к той же SQLite, что использует приложение.

Импорт моделей памяти в env.py гарантирует, что metadata содержит все таблицы.
Для существующей БД без alembic_version ставится baseline
(таблицы sessions/profile/messages уже есть), затем применяются новые миграции.
"""

import asyncio
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect
from sqlalchemy.engine import make_url

_BACKEND_DIR = Path(__file__).resolve().parents[3]
_BASELINE_REVISION = "0001_baseline"


def _sync_url(url: str) -> str:
    """Alembic выполняет DDL синхронно; async-драйвер для SQLite не нужен."""
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        raise ValueError("Поддерживаются только SQLite URLs (локальное приложение).")
    database = parsed.database or ""
    return f"sqlite:///{database}"


def _config(url: str) -> Config:
    config = Config(str(_BACKEND_DIR / "alembic.ini"))
    config.set_main_option("script_location", str(_BACKEND_DIR / "migrations"))
    config.set_main_option("prepend_sys_path", str(_BACKEND_DIR / "src"))
    config.set_main_option("sqlalchemy.url", _sync_url(url).replace("%", "%%"))
    return config


def run_migrations(url: str) -> None:
    config = _config(url)
    engine = create_engine(_sync_url(url))
    try:
        tables = set(inspect(engine).get_table_names())
        if "alembic_version" not in tables and "sessions" in tables:
            # Легаси-БД: таблицы уже созданы через create_all, данные сохраняем.
            command.stamp(config, _BASELINE_REVISION)
        command.upgrade(config, "head")
    finally:
        engine.dispose()


async def init_database(url: str) -> None:
    """Выносит синхронный Alembic из event loop приложения."""
    await asyncio.to_thread(run_migrations, url)
