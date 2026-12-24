"""Pydantic-схемы валидации входящих параметров Persona Engine."""

from typing import Literal

from pydantic import BaseModel, Field

from companion.persona.policies import AFFECT_KEYS, INITIATIVE_CATEGORIES, TRAITS

TraitName = Literal[
    "warmth",
    "curiosity",
    "playfulness",
    "initiative",
    "expressiveness",
    "directness",
    "reflectiveness",
    "sociability",
]
InitiativeLevel = Literal["low", "balanced", "high", "off"]
AdaptationMode = Literal["manual", "auto_small"]


class IdentityPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=60)
    self_description: str | None = Field(default=None, min_length=1, max_length=4000)
    role: str | None = Field(default=None, max_length=200)
    values: list[str] | None = Field(default=None, max_length=20)
    principles: list[str] | None = Field(default=None, max_length=20)
    boundaries: list[str] | None = Field(default=None, max_length=20)
    quirks: list[str] | None = Field(default=None, max_length=20)
    self_concept: str | None = Field(default=None, max_length=2000)


class TraitPatch(BaseModel):
    baseline: float | None = Field(default=None, ge=0.0, le=1.0)
    locked: bool | None = None


class AffectBaseline(BaseModel):
    valence: float = Field(default=0.25, ge=-1.0, le=1.0)
    arousal: float = Field(default=0.35, ge=0.0, le=1.0)
    engagement: float = Field(default=0.60, ge=0.0, le=1.0)
    tension: float = Field(default=0.15, ge=0.0, le=1.0)
    energy: float = Field(default=0.50, ge=0.0, le=1.0)

    def as_dict(self) -> dict[str, float]:
        return {key: getattr(self, key) for key in AFFECT_KEYS}


class AffectConfigPatch(BaseModel):
    enabled: bool | None = None
    decay_rate: float | None = Field(default=None, ge=0.01, le=5.0)
    transition_limit: float | None = Field(default=None, ge=0.0, le=1.0)
    min_delta: float | None = Field(default=None, ge=0.0, le=0.2)
    baseline: AffectBaseline | None = None


class InitiativeCategories(BaseModel):
    conversational: bool = True
    contextual: bool = True
    memory: bool = True
    task: bool = False


class InitiativePatch(BaseModel):
    level: InitiativeLevel | None = None
    cooldown_seconds: int | None = Field(default=None, ge=0, le=86400)
    max_per_hour: int | None = Field(default=None, ge=1, le=50)
    paused: bool | None = None
    categories: InitiativeCategories | None = None


class AdaptationConfigPatch(BaseModel):
    enabled: bool | None = None
    mode: AdaptationMode | None = None
    max_change_per_period: float | None = Field(default=None, ge=0.01, le=0.5)
    period_days: int | None = Field(default=None, ge=1, le=90)


def trait_name(value: str) -> TraitName:
    if value not in TRAITS:
        from companion.memory.errors import MemoryValidationError

        raise MemoryValidationError(f"Неизвестная черта: {value}")
    return value  # type: ignore[return-value]


def category_name(value: str) -> str:
    if value not in INITIATIVE_CATEGORIES:
        from companion.memory.errors import MemoryValidationError

        raise MemoryValidationError(f"Неизвестная категория инициативы: {value}")
    return value
