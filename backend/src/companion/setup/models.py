"""Состояние Airi Setup Wizard: черновик, статус и применённые ответы.

Identity, черты характера, аффект и инициатива не дублируются здесь:
эта таблица хранит только ответы опроса, статус, версию схемы и
пользовательские предпочтения (память, желаемые возможности, границы),
для которых нет отдельных полей в существующих подсистемах.
"""

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from companion.db.base import Base
from companion.db.models import utcnow

SETUP_SCHEMA_VERSION = 1


class SetupState(Base):
    __tablename__ = "setup_state"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    schema_version: Mapped[int] = mapped_column(
        Integer, nullable=False, default=SETUP_SCHEMA_VERSION
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="not_started")
    draft_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    draft_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    applied_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    completion_signature: Mapped[str | None] = mapped_column(String(64), nullable=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, nullable=False, default=utcnow, onupdate=utcnow
    )
