"""Протокол Persona Engine и неизменяемые структуры контекста/снимка."""

import uuid
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol

from companion.voice.services.emotion import Emotion
from companion.voice.speech.models import Delivery


@dataclass(frozen=True)
class ConversationContext:
    session_id: uuid.UUID
    user_message: str
    history: list[dict[str, str]] = field(default_factory=list)
    response_mode: str = "text"
    interaction_preferences: str = ""


@dataclass(frozen=True)
class TurnContext:
    session_id: uuid.UUID
    user_message: str
    assistant_text: str
    response_mode: str = "text"
    expression_hint: str | None = None


@dataclass(frozen=True)
class TurnObservation:
    turn_id: uuid.UUID
    session_id: uuid.UUID
    user_message: str
    assistant_text: str
    response_mode: str = "text"
    explicit_feedback: str | None = None


@dataclass(frozen=True)
class TurnExpression:
    """Согласованное выражение одного хода для Speech Behavior и будущего Avatar."""

    emotion: Emotion = "neutral"
    intensity: float = 0.5
    delivery: Delivery = "normal"
    confidence: float = 0.5

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PersonaSnapshot:
    """Единый детерминированный источник данных о личности для одного хода."""

    identity: dict[str, Any]
    personality: dict[str, Any]
    affective_state: dict[str, Any]
    expression_context: dict[str, Any]
    interaction_preferences: str
    initiative_policy: dict[str, Any]
    config_version: int

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PersonaState:
    identity: dict[str, Any]
    traits: list[dict[str, Any]]
    affect: dict[str, Any]
    initiative: dict[str, Any]
    config_version: int


class PersonaEngine(Protocol):
    """ChatService зависит от протокола, а не от хранилища и вычислений."""

    async def prepare_turn(self, context: ConversationContext) -> PersonaSnapshot: ...

    async def render_context(self, snapshot: PersonaSnapshot) -> str: ...

    async def finalize_turn(
        self, context: TurnContext, snapshot: PersonaSnapshot
    ) -> TurnExpression: ...

    async def observe_turn(self, observation: TurnObservation) -> None: ...

    async def get_current_state(self) -> PersonaState: ...

    async def build_initiative_hint(
        self,
        *,
        snapshot: PersonaSnapshot,
        session_id: uuid.UUID,
        user_message: str,
        memory_items: list[dict[str, Any]] | None = None,
    ) -> str: ...


def fallback_expression() -> TurnExpression:
    return TurnExpression()
