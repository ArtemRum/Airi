"""SQLAlchemy-модели Persona Engine в той же SQLite, что и остальное приложение."""

import uuid
from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Float,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from companion.db.base import Base
from companion.db.models import utcnow


class PersonaIdentity(Base):
    """Устойчивая идентичность. Имя и самоописание хранятся в таблице `profile`."""

    __tablename__ = "persona_identity"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    role: Mapped[str] = mapped_column(String(200), default="")
    values_json: Mapped[list] = mapped_column(JSON, default=list)
    principles_json: Mapped[list] = mapped_column(JSON, default=list)
    boundaries_json: Mapped[list] = mapped_column(JSON, default=list)
    quirks_json: Mapped[list] = mapped_column(JSON, default=list)
    self_concept: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class PersonaSettings(Base):
    """Единая конфигурация динамики состояния, адаптации и инициативности."""

    __tablename__ = "persona_settings"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    config_version: Mapped[int] = mapped_column(Integer, default=1)
    affect_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    affect_decay_rate: Mapped[float] = mapped_column(Float, default=0.40)
    affect_transition_limit: Mapped[float] = mapped_column(Float, default=0.25)
    affect_min_delta: Mapped[float] = mapped_column(Float, default=0.01)
    affect_baseline_json: Mapped[dict] = mapped_column(JSON, default=dict)
    adaptation_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    adaptation_mode: Mapped[str] = mapped_column(String(16), default="manual")
    adaptation_max_change_per_period: Mapped[float] = mapped_column(Float, default=0.05)
    adaptation_period_days: Mapped[int] = mapped_column(Integer, default=7)
    initiative_level: Mapped[str] = mapped_column(String(16), default="balanced")
    initiative_cooldown_seconds: Mapped[int] = mapped_column(Integer, default=600)
    initiative_max_per_hour: Mapped[int] = mapped_column(Integer, default=3)
    initiative_paused: Mapped[bool] = mapped_column(Boolean, default=False)
    initiative_categories_json: Mapped[dict] = mapped_column(JSON, default=dict)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class PersonaTrait(Base):
    """Двухкомпонентная черта: baseline пользователя + накопленная адаптация."""

    __tablename__ = "persona_traits"

    trait: Mapped[str] = mapped_column(String(32), primary_key=True)
    baseline: Mapped[float] = mapped_column(Float)
    initial_baseline: Mapped[float] = mapped_column(Float)
    learned_adjustment: Mapped[float] = mapped_column(Float, default=0.0)
    locked: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class PersonaAffectiveState(Base):
    """Устойчивое операционное состояние между ходами и сессиями."""

    __tablename__ = "persona_affective_state"

    id: Mapped[int] = mapped_column(primary_key=True, default=1)
    valence: Mapped[float] = mapped_column(Float, default=0.25)
    arousal: Mapped[float] = mapped_column(Float, default=0.35)
    engagement: Mapped[float] = mapped_column(Float, default=0.60)
    tension: Mapped[float] = mapped_column(Float, default=0.15)
    energy: Mapped[float] = mapped_column(Float, default=0.50)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


class PersonaStateEvent(Base):
    """Источник и причина изменения эмоционального состояния."""

    __tablename__ = "persona_state_events"

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    deltas_json: Mapped[dict] = mapped_column(JSON, default=dict)
    source: Mapped[str] = mapped_column(String(64))
    reason: Mapped[str] = mapped_column(Text, default="")
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PersonaObservation(Base):
    """Дедуплицированное наблюдение для Adaptation Engine."""

    __tablename__ = "persona_observations"
    __table_args__ = (Index("ix_persona_observations_kind", "kind", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    signature: Mapped[str] = mapped_column(String(64), unique=True)
    kind: Mapped[str] = mapped_column(String(48))
    source: Mapped[str] = mapped_column(String(64))
    payload_json: Mapped[dict] = mapped_column(JSON, default=dict)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PersonaProposal(Base):
    """Предложение изменения характера с источниками и решением пользователя."""

    __tablename__ = "persona_proposals"
    __table_args__ = (
        UniqueConstraint("observation_signature", name="uq_persona_proposal_signature"),
        Index("ix_persona_proposals_status", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    kind: Mapped[str] = mapped_column(String(32), default="trait_adjustment")
    trait: Mapped[str | None] = mapped_column(String(32), nullable=True)
    delta: Mapped[float] = mapped_column(Float, default=0.0)
    reason: Mapped[str] = mapped_column(Text, default="")
    sources_json: Mapped[list] = mapped_column(JSON, default=list)
    confidence: Mapped[float] = mapped_column(Float, default=0.5)
    observation_signature: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(16), default="pending")
    decision_note: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class PersonaHistory(Base):
    """Аудит изменений личности, состояния и настроек."""

    __tablename__ = "persona_history"
    __table_args__ = (Index("ix_persona_history_created", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    entity: Mapped[str] = mapped_column(String(32))
    action: Mapped[str] = mapped_column(String(48))
    source: Mapped[str] = mapped_column(String(64), default="user")
    reason: Mapped[str] = mapped_column(Text, default="")
    before_json: Mapped[dict] = mapped_column(JSON, default=dict)
    after_json: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PersonaInitiativeEvent(Base):
    """История предложений инициативы для cooldown и предотвращения повторов."""

    __tablename__ = "persona_initiative_events"
    __table_args__ = (Index("ix_persona_initiative_created", "created_at"),)

    id: Mapped[uuid.UUID] = mapped_column(Uuid, primary_key=True, default=uuid.uuid4)
    category: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(16))
    signature: Mapped[str] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
