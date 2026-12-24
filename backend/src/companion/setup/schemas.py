"""Pydantic-валидация ответов Airi Setup Wizard и ответов API."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from companion.setup.catalog import OPTION_IDS
from companion.setup.models import SETUP_SCHEMA_VERSION

SETUP_STEPS = 9  # 8 основных вопросов + свободное описание


def _check_ids(values: list[str], group: str) -> list[str]:
    allowed = OPTION_IDS[group]
    seen: list[str] = []
    for value in values:
        if value not in allowed:
            raise ValueError(f"Неизвестный вариант ответа '{value}' для '{group}'.")
        if value not in seen:
            seen.append(value)
    return seen


class RoleAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    primary: str | None = None
    secondary: list[str] = Field(default_factory=list, max_length=6)
    custom_description: str = Field(default="", max_length=500)

    @field_validator("primary")
    @classmethod
    def _valid_primary(cls, value: str | None) -> str | None:
        if value is not None and value not in OPTION_IDS["role"]:
            raise ValueError("Неизвестная роль Airi.")
        return value

    @field_validator("secondary")
    @classmethod
    def _valid_secondary(cls, values: list[str]) -> list[str]:
        return _check_ids(values, "role")

    @model_validator(mode="after")
    def _no_self_secondary(self) -> "RoleAnswers":
        self.secondary = [item for item in self.secondary if item != self.primary]
        return self


class PersonalityAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    selected: list[str] = Field(default_factory=list, max_length=8)
    priority: list[str] = Field(default_factory=list, max_length=4)
    free_text: str = Field(default="", max_length=1000)

    @field_validator("selected", "priority")
    @classmethod
    def _valid_traits(cls, values: list[str]) -> list[str]:
        return _check_ids(values, "trait")

    @model_validator(mode="after")
    def _priority_subset(self) -> "PersonalityAnswers":
        self.priority = [item for item in self.priority if item in self.selected]
        return self


class CommunicationAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    styles: list[str] = Field(default_factory=list, max_length=6)
    question_frequency: str | None = None
    emoji: str | None = None
    structure: str | None = None
    explanations: str | None = None
    long_messages: str | None = None

    @field_validator("styles")
    @classmethod
    def _valid_styles(cls, values: list[str]) -> list[str]:
        return _check_ids(values, "communication")

    @field_validator("question_frequency", "emoji", "structure", "explanations", "long_messages")
    @classmethod
    def _valid_preference(cls, value: str | None, info: Any) -> str | None:
        if value is not None and value not in OPTION_IDS[info.field_name]:
            raise ValueError(f"Неизвестный вариант предпочтения: {value}.")
        return value


class EmotionAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    style: str | None = None
    voice_visual_importance: str | None = None

    @field_validator("style")
    @classmethod
    def _valid_style(cls, value: str | None) -> str | None:
        if value is not None and value not in OPTION_IDS["emotion"]:
            raise ValueError("Неизвестный стиль эмоциональности.")
        return value

    @field_validator("voice_visual_importance")
    @classmethod
    def _valid_importance(cls, value: str | None) -> str | None:
        if value is not None and value not in OPTION_IDS["voice_visual_importance"]:
            raise ValueError("Неизвестная оценка важности выразительности.")
        return value


class InitiativeCategoriesAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversational: bool | None = None
    contextual: bool | None = None
    memory: bool | None = None
    task: bool | None = None


class InitiativeAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    level: str | None = None
    categories: InitiativeCategoriesAnswers | None = None

    @field_validator("level")
    @classmethod
    def _valid_level(cls, value: str | None) -> str | None:
        if value is not None and value not in OPTION_IDS["initiative"]:
            raise ValueError("Неизвестный уровень инициативности.")
        return value


class MemoryAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    categories: list[str] = Field(default_factory=list, max_length=7)
    capture_mode: str | None = None

    @field_validator("categories")
    @classmethod
    def _valid_categories(cls, values: list[str]) -> list[str]:
        return _check_ids(values, "memory_category")

    @field_validator("capture_mode")
    @classmethod
    def _valid_capture_mode(cls, value: str | None) -> str | None:
        if value is not None and value not in OPTION_IDS["memory_capture"]:
            raise ValueError("Неизвестный режим запоминания.")
        return value


class CapabilityAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    desired_ids: list[str] = Field(default_factory=list, max_length=40)
    priority_ids: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("desired_ids", "priority_ids")
    @classmethod
    def _valid_capabilities(cls, values: list[str]) -> list[str]:
        return _check_ids(values, "capability")

    @model_validator(mode="after")
    def _priority_subset(self) -> "CapabilityAnswers":
        self.priority_ids = [item for item in self.priority_ids if item in self.desired_ids]
        return self


class BoundariesAnswers(BaseModel):
    model_config = ConfigDict(extra="forbid")

    choices: list[str] = Field(default_factory=list, max_length=20)
    autonomy: str | None = None
    require_confirmation: bool | None = None

    @field_validator("choices")
    @classmethod
    def _valid_choices(cls, values: list[str]) -> list[str]:
        return _check_ids(values, "boundary")

    @field_validator("autonomy")
    @classmethod
    def _valid_autonomy(cls, value: str | None) -> str | None:
        if value is not None and value not in OPTION_IDS["autonomy"]:
            raise ValueError("Неизвестный уровень автономности.")
        return value


class SetupAnswers(BaseModel):
    """Полный набор ответов опроса; любые разделы могут быть пропущены."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal[1] = SETUP_SCHEMA_VERSION
    role: RoleAnswers = Field(default_factory=RoleAnswers)
    personality: PersonalityAnswers = Field(default_factory=PersonalityAnswers)
    communication: CommunicationAnswers = Field(default_factory=CommunicationAnswers)
    emotion: EmotionAnswers = Field(default_factory=EmotionAnswers)
    initiative: InitiativeAnswers = Field(default_factory=InitiativeAnswers)
    memory: MemoryAnswers = Field(default_factory=MemoryAnswers)
    capabilities: CapabilityAnswers = Field(default_factory=CapabilityAnswers)
    boundaries: BoundariesAnswers = Field(default_factory=BoundariesAnswers)
    free_description: str = Field(default="", max_length=2000)


class DraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: SetupAnswers
    step: int = Field(default=0, ge=0, le=SETUP_STEPS)


class SetupApplyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    answers: SetupAnswers


class SetupStatusResponse(BaseModel):
    status: Literal["not_started", "in_progress", "completed", "skipped"]
    schema_version: int
    has_draft: bool
    draft_step: int
    draft: SetupAnswers | None
    applied: SetupAnswers | None
    applied_at: datetime | None
    updated_at: datetime | None
    catalog: dict[str, Any]
    suggested_answers: SetupAnswers


class SetupPreviewResponse(BaseModel):
    schema_version: int
    intro: str
    sections: dict[str, list[str]]
    changes: dict[str, Any]
    capabilities: list[dict[str, Any]]
    limitations: list[str]
    warnings: list[str]


class SetupApplyResponse(BaseModel):
    status: Literal["completed"]
    schema_version: int
    applied_at: datetime
    config_version: int
    idempotent: bool
    preview: SetupPreviewResponse
