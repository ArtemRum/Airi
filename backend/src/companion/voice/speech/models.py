"""Типы и метаданные речевых сегментов Speech Behavior."""

from dataclasses import dataclass
from typing import Literal

Delivery = Literal["normal", "thoughtful", "hesitant", "warm", "excited", "calm"]
PauseKind = Literal["none", "natural", "thinking", "hesitation", "breath"]

DELIVERIES: tuple[Delivery, ...] = (
    "normal",
    "thoughtful",
    "hesitant",
    "warm",
    "excited",
    "calm",
)
PAUSE_KINDS: tuple[PauseKind, ...] = (
    "none",
    "natural",
    "thinking",
    "hesitation",
    "breath",
)

DELIVERY_BY_EMOTION: dict[str, Delivery] = {
    "neutral": "normal",
    "happy": "excited",
    "sad": "calm",
    "curious": "thoughtful",
    "empathetic": "warm",
    "excited": "excited",
    "concerned": "hesitant",
    "confident": "calm",
}

DEFAULT_PAUSES: dict[Delivery, tuple[PauseKind, int]] = {
    # Даже нейтральная речь не должна звучать как непрерывный поток склеенных фраз.
    "normal": ("natural", 220),
    "thoughtful": ("thinking", 450),
    "hesitant": ("hesitation", 380),
    "warm": ("natural", 280),
    "excited": ("natural", 150),
    "calm": ("natural", 320),
}

DELIVERY_INSTRUCTIONS: dict[Delivery, str] = {
    "normal": "",
    "thoughtful": "Говори задумчиво и вдумчиво, с лёгкими паузами между словами.",
    "hesitant": "Говори чуть неуверенно, с небольшими заминками при подборе слов.",
    "warm": "Говори мягко, тепло и дружелюбно.",
    "excited": "Говори энергично и оживлённо, но без преувеличения.",
    "calm": "Говори спокойно и размеренно.",
}

MAX_PAUSE_MS = 1500


@dataclass(frozen=True)
class SegmentSpeech:
    """Ограниченные метаданные произношения одного сегмента."""

    delivery: Delivery = "normal"
    pause_after_ms: int = 0
    pause_kind: PauseKind = "none"
    filler_after: PauseKind = "none"

    def as_dict(self) -> dict[str, object]:
        return {
            "delivery": self.delivery,
            "pause_after_ms": self.pause_after_ms,
            "pause_kind": self.pause_kind,
            "filler_after": self.filler_after,
        }


def safe_delivery(value: object) -> Delivery:
    return value if isinstance(value, str) and value in DELIVERIES else "normal"  # type: ignore[return-value]


def safe_pause_kind(value: object) -> PauseKind:
    return value if isinstance(value, str) and value in PAUSE_KINDS else "none"  # type: ignore[return-value]


def plan_speech(
    *,
    emotion: str = "neutral",
    delivery: object = None,
    pause_kind: object = None,
    pause_after_ms: object = None,
) -> SegmentSpeech:
    """Строит корректные метаданные; некорректные значения от LLM не ломают речь."""
    explicit_delivery = (
        delivery if isinstance(delivery, str) and delivery in DELIVERIES else None
    )
    chosen = explicit_delivery or DELIVERY_BY_EMOTION.get(emotion, "normal")
    default_kind, default_ms = DEFAULT_PAUSES[chosen]
    explicit_pause = pause_kind if isinstance(pause_kind, str) and pause_kind in PAUSE_KINDS else None
    kind = explicit_pause or default_kind
    if isinstance(pause_after_ms, bool) or not isinstance(pause_after_ms, (int, float)):
        ms = default_ms
    else:
        ms = int(pause_after_ms)
    ms = max(0, min(MAX_PAUSE_MS, ms))
    filler = kind if kind in ("thinking", "hesitation", "breath") else "none"
    return SegmentSpeech(
        delivery=chosen,
        pause_after_ms=ms,
        pause_kind=kind,
        filler_after=filler,
    )
