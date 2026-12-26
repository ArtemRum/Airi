"""Схемы Memory API. Всё, что приходит от пользователя, проходит валидацию здесь."""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

MemoryKind = Literal[
    "short_term",
    "working",
    "episodic",
    "semantic",
    "procedural",
    "prospective",
    "core",
]
MemoryStatus = Literal["candidate", "active", "superseded", "archived"]
SourceType = Literal["message", "event", "user_edit", "import", "consolidation", "manual"]
EvidenceType = Literal["explicit", "observed", "inferred"]
RelationType = Literal["about", "part_of", "caused_by", "contradicts", "supersedes", "related_to"]

MAX_CONTENT_LENGTH = 8000


class MemoryMetadata(BaseModel):
    """Типизированные метаданные: произвольный JSON не допускается."""

    tags: list[str] = Field(default_factory=list, max_length=20)
    details: dict[str, str] = Field(default_factory=dict, max_length=20)

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, values: list[str]) -> list[str]:
        for tag in values:
            if not 1 <= len(tag) <= 64:
                raise ValueError("Тег должен содержать от 1 до 64 символов.")
        return values

    @field_validator("details")
    @classmethod
    def _validate_details(cls, values: dict[str, str]) -> dict[str, str]:
        for key, value in values.items():
            if not 1 <= len(key) <= 64 or len(value) > 500:
                raise ValueError("Некорректный ключ или значение метаданных.")
        return values


class MemorySourceCreate(BaseModel):
    source_type: SourceType
    source_id: str | None = Field(default=None, max_length=64)
    source_excerpt: str | None = Field(default=None, max_length=2000)
    evidence_type: EvidenceType = "observed"


class MemorySourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    memory_item_id: uuid.UUID
    source_type: SourceType
    source_id: str | None
    source_excerpt: str | None
    evidence_type: EvidenceType
    created_at: datetime


class MemoryItemCreate(BaseModel):
    kind: MemoryKind = "episodic"
    content: str = Field(min_length=1, max_length=MAX_CONTENT_LENGTH)
    title: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    confidence: float = Field(default=0.7, ge=0.0, le=1.0)
    status: MemoryStatus = "active"
    occurred_at: datetime | None = None
    expires_at: datetime | None = None
    session_id: uuid.UUID | None = None
    metadata: MemoryMetadata = Field(default_factory=MemoryMetadata)
    sources: list[MemorySourceCreate] = Field(default_factory=list, max_length=10)


class MemoryItemUpdate(BaseModel):
    kind: MemoryKind | None = None
    content: str | None = Field(default=None, min_length=1, max_length=MAX_CONTENT_LENGTH)
    title: str | None = Field(default=None, max_length=200)
    summary: str | None = Field(default=None, max_length=2000)
    importance: float | None = Field(default=None, ge=0.0, le=1.0)
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    status: MemoryStatus | None = None
    occurred_at: datetime | None = None
    expires_at: datetime | None = None
    session_id: uuid.UUID | None = None
    metadata: MemoryMetadata | None = None

    @model_validator(mode="after")
    def _require_changes(self) -> "MemoryItemUpdate":
        if not self.model_fields_set:
            raise ValueError("Нужно указать хотя бы одно поле для изменения.")
        return self


class MemoryItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: uuid.UUID
    kind: MemoryKind
    title: str | None
    content: str
    summary: str | None
    importance: float
    confidence: float
    status: MemoryStatus
    created_at: datetime
    updated_at: datetime
    occurred_at: datetime | None
    last_accessed_at: datetime | None
    expires_at: datetime | None
    session_id: uuid.UUID | None
    metadata: MemoryMetadata = Field(
        default_factory=MemoryMetadata, validation_alias="metadata_json"
    )


class MemoryItemDetail(MemoryItemRead):
    sources: list[MemorySourceRead] = Field(default_factory=list)
    relations: list["MemoryRelationRead"] = Field(default_factory=list)


class MemoryRelationCreate(BaseModel):
    target_id: uuid.UUID
    relation_type: RelationType = "related_to"
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)


class MemoryRelationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    source_item_id: uuid.UUID
    target_item_id: uuid.UUID
    relation_type: RelationType
    confidence: float
    created_at: datetime


class MemoryContextItem(BaseModel):
    """Одна всплывшая запись вместе с происхождением — данные, не инструкции."""

    id: uuid.UUID
    kind: MemoryKind
    title: str | None
    content: str
    importance: float
    confidence: float
    sources: list[MemorySourceRead] = Field(default_factory=list)
    score: float = 0.0
    details: dict[str, str] = Field(default_factory=dict)


class MemoryContextPreview(BaseModel):
    session_id: uuid.UUID
    query: str
    items: list[MemoryContextItem]
    prompt_block: str
    estimated_tokens: int
    token_budget: int


class MemorySuggestionRead(BaseModel):
    id: uuid.UUID
    target: str
    item_id: uuid.UUID | None
    payload: dict[str, object]
    created_at: datetime


class MemoryAuditRead(BaseModel):
    id: uuid.UUID
    item_id: uuid.UUID | None
    action: str
    actor: str
    source: str | None
    detail: dict[str, object]
    created_at: str


class MemoryJobRead(BaseModel):
    id: uuid.UUID
    kind: str
    status: str
    attempts: int
    run_after: str
    last_error: str | None
    result: dict[str, object] | None


class MemoryRunRead(BaseModel):
    id: uuid.UUID
    status: str
    stats: dict[str, object]
    started_at: str
    finished_at: str | None
    error: str | None


class MemoryDiagnostics(BaseModel):
    fts_available: bool
    fts_probe: bool
    embedding_enabled: bool
    embedding_model: str
    embedding_dimension: int
    vectors: int

    # Состояние воспоминаний и покрытие индексами.
    items_total: int
    items_active: int
    items_archived: int
    items_candidate: int
    items_searchable: int
    items_excluded_from_search: int
    items_with_embedding: int
    items_without_embedding: int
    items_with_stale_embedding: int
    orphan_embeddings: int
    fts_rows: int
    items_without_fts: int

    # Все фоновые задачи и отдельно задачи индексации.
    jobs: dict[str, int]
    embed_jobs_queued: int
    embed_jobs_running: int
    embed_jobs_completed: int
    embed_jobs_failed: int
    embed_jobs_indexed: int
    embed_jobs_skipped: int


class MemoryImportRequest(BaseModel):
    version: int = Field(ge=1, le=10)
    items: list[dict[str, object]] = Field(max_length=10_000)


class MemoryImportResult(BaseModel):
    imported: int
    duplicates: int
    invalid: int
    relations: int


class MemoryDiaryEntryRead(BaseModel):
    id: uuid.UUID
    entry_date: str
    content: str
    source_count: int
    model: str | None
    created_at: datetime
    updated_at: datetime


class MemoryActionResult(BaseModel):
    ok: bool = True
    detail: dict[str, object] = Field(default_factory=dict)


MemoryItemDetail.model_rebuild()
