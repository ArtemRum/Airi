"""SQLAlchemy-модели памяти. Таблицы живут в той же SQLite, что и история чата.

Регистрация в ``Base.metadata`` происходит через импорт этого модуля из
``companion.db.session`` и ``migrations/env.py``.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from companion.db.base import Base
from companion.db.models import utcnow

# Политика значений совпадает со схемами в companion.schemas.memory.
KINDS = (
    "short_term",
    "working",
    "episodic",
    "semantic",
    "procedural",
    "prospective",
    "core",
)
STATUSES = ("candidate", "active", "superseded", "archived")
SOURCE_TYPES = ("message", "event", "user_edit", "import", "consolidation", "manual")
EVIDENCE_TYPES = ("explicit", "observed", "inferred")
RELATION_TYPES = (
    "about",
    "part_of",
    "caused_by",
    "contradicts",
    "supersedes",
    "related_to",
)


class MemoryItem(Base):
    __tablename__ = "memory_items"
    __table_args__ = (
        Index("ix_memory_items_kind_status", "kind", "status"),
        Index("ix_memory_items_session_updated", "session_id", "updated_at"),
        # SQLite разрешает несколько NULL в уникальном индексе: записи без ключа
        # дедупликации (например, разные эпизоды) не конфликтуют.
        Index("ix_memory_items_dedup", "dedup_key", unique=True),
        CheckConstraint("kind IN ('" + "','".join(KINDS) + "')", name="ck_memory_kind"),
        CheckConstraint(
            "status IN ('" + "','".join(STATUSES) + "')", name="ck_memory_status"
        ),
        CheckConstraint("importance >= 0 AND importance <= 1", name="ck_memory_importance"),
        CheckConstraint("confidence >= 0 AND confidence <= 1", name="ck_memory_confidence"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(24), default="episodic")
    title: Mapped[str | None] = mapped_column(String(200), nullable=True)
    content: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    importance: Mapped[float] = mapped_column(Float, default=0.5)
    confidence: Mapped[float] = mapped_column(Float, default=0.7)
    status: Mapped[str] = mapped_column(String(16), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )
    occurred_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_accessed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    # Ограниченная типизированная метаданная: tags + details, не произвольный JSON.
    metadata_json: Mapped[dict] = mapped_column(JSON, default=dict)
    # Стабильный ключ для защиты от повторного сохранения одного и того же факта.
    dedup_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # Связь с исходным разговором. Удаление разговора удаляет и производные
    # воспоминания: не остаётся активных копий источника.
    session_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid,
        ForeignKey("sessions.id", ondelete="CASCADE"),
        nullable=True,
    )

    sources: Mapped[list["MemorySource"]] = relationship(
        back_populates="item",
        cascade="all, delete-orphan",
        order_by="MemorySource.created_at",
    )
    outgoing_relations: Mapped[list["MemoryRelation"]] = relationship(
        back_populates="source",
        foreign_keys="MemoryRelation.source_item_id",
        cascade="all, delete-orphan",
    )
    incoming_relations: Mapped[list["MemoryRelation"]] = relationship(
        back_populates="target",
        foreign_keys="MemoryRelation.target_item_id",
        cascade="all, delete-orphan",
    )


class MemorySource(Base):
    """Происхождение воспоминания: сообщение, событие, правка пользователя и т.д."""

    __tablename__ = "memory_sources"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    memory_item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("memory_items.id", ondelete="CASCADE"),
    )
    source_type: Mapped[str] = mapped_column(String(16))
    source_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    source_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    evidence_type: Mapped[str] = mapped_column(String(16), default="observed")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    item: Mapped[MemoryItem] = relationship(back_populates="sources")


class MemoryRelation(Base):
    """Связь между воспоминаниями, включая конфликты и замену устаревших фактов."""

    __tablename__ = "memory_relations"
    __table_args__ = (
        Index("ix_memory_relations_target", "target_item_id"),
        Index(
            "uq_memory_relation",
            "source_item_id",
            "target_item_id",
            "relation_type",
            unique=True,
        ),
        CheckConstraint(
            "confidence >= 0 AND confidence <= 1", name="ck_memory_relation_confidence"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    source_item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("memory_items.id", ondelete="CASCADE"),
    )
    target_item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid,
        ForeignKey("memory_items.id", ondelete="CASCADE"),
    )
    relation_type: Mapped[str] = mapped_column(String(16), default="related_to")
    confidence: Mapped[float] = mapped_column(Float, default=1.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    source: Mapped[MemoryItem] = relationship(
        back_populates="outgoing_relations", foreign_keys=[source_item_id]
    )
    target: Mapped[MemoryItem] = relationship(
        back_populates="incoming_relations", foreign_keys=[target_item_id]
    )


class MemoryTurn(Base):
    """Одно завершённое сообщение пользователя + ответ Airi (текст или голос).

    Единая точка входа в Memory Engine: id = request_id хода, поэтому повторная
    доставка события не создаёт дубликат.
    """

    __tablename__ = "memory_turns"
    __table_args__ = (
        Index("ix_memory_turns_status_created", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("sessions.id", ondelete="CASCADE")
    )
    user_message_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    assistant_message_id: Mapped[uuid.UUID] = mapped_column(Uuid)
    user_content: Mapped[str] = mapped_column(Text)
    assistant_content: Mapped[str] = mapped_column(Text)
    response_mode: Mapped[str] = mapped_column(String(8), default="text")
    status: Mapped[str] = mapped_column(String(16), default="recorded")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MemoryEntity(Base):
    __tablename__ = "memory_entities"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    entity_type: Mapped[str] = mapped_column(String(32), default="concept")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MemoryItemEntity(Base):
    __tablename__ = "memory_item_entities"

    memory_item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("memory_items.id", ondelete="CASCADE"), primary_key=True
    )
    entity_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("memory_entities.id", ondelete="CASCADE"), primary_key=True
    )
    confidence: Mapped[float] = mapped_column(Float, default=1.0)


class MemoryEmbedding(Base):
    """Вектор в SQLite. Недействителен при смене модели или текста записи."""

    __tablename__ = "memory_embeddings"
    __table_args__ = (
        UniqueConstraint("memory_item_id", "model", name="uq_memory_embedding_item_model"),
        Index("ix_memory_embeddings_model", "model"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    memory_item_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("memory_items.id", ondelete="CASCADE")
    )
    model: Mapped[str] = mapped_column(String(200))
    dimension: Mapped[int] = mapped_column()
    vector: Mapped[str] = mapped_column(Text)  # JSON-массив float
    text_hash: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MemoryAudit(Base):
    """Технический аудит. Не содержит удалённого содержимого."""

    __tablename__ = "memory_audit_log"
    __table_args__ = (Index("ix_memory_audit_item", "item_id", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    action: Mapped[str] = mapped_column(String(32))
    actor: Mapped[str] = mapped_column(String(16), default="system")
    source: Mapped[str | None] = mapped_column(String(200), nullable=True)
    detail_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class MemorySuggestion(Base):
    """Предложение консолидации, требующее подтверждения пользователя."""

    __tablename__ = "memory_suggestions"
    __table_args__ = (Index("ix_memory_suggestions_status", "status"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    target: Mapped[str] = mapped_column(String(16))
    item_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class MemoryConsolidationRun(Base):
    __tablename__ = "memory_consolidation_runs"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    input_signature: Mapped[str] = mapped_column(String(64), unique=True)
    status: Mapped[str] = mapped_column(String(16), default="running")
    stats_json: Mapped[dict] = mapped_column(JSON, default=dict)
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)


class MemoryDiaryEntry(Base):
    """Запись дневника Airi за локальную дату, обновляемая Sleep Engine через LLM.

    Хранится отдельно от memory_items: дневник — производная сводка дня, а не
    факт для поиска. ``source_hash`` не даёт повторно вызывать LLM, пока ходы
    дня не изменились.
    """

    __tablename__ = "memory_diary_entries"
    __table_args__ = (Index("ix_memory_diary_entries_date", "entry_date", unique=True),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    entry_date: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text)
    source_hash: Mapped[str] = mapped_column(String(64))
    source_count: Mapped[int] = mapped_column(default=0)
    model: Mapped[str | None] = mapped_column(String(200), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )


class BackgroundJob(Base):
    """Лёгкая persistent queue для фоновой работы Memory Engine."""

    __tablename__ = "background_jobs"
    __table_args__ = (Index("ix_background_jobs_status_run", "status", "run_after"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(32))
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(16), default="queued")
    attempts: Mapped[int] = mapped_column(default=0)
    max_attempts: Mapped[int] = mapped_column(default=3)
    run_after: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    lease_until: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    result_json: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow
    )
