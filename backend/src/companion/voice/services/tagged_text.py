"""Разбор невидимых эмоциональных и речевых тегов в потоке LLM."""

import re

from companion.voice.services.emotion import EMOTIONS, EXPRESSION_TO_SPEECH, Emotion
from companion.voice.services.sentence_buffer import SentenceBuffer
from companion.voice.speech.models import DELIVERIES, Delivery

_TAG = re.compile(r"\[(emotion|expression|delivery):([a-z][a-z0-9_-]*)\]", re.IGNORECASE)
_TAG_KINDS = ("emotion", "expression", "delivery")
TaggedSegment = tuple[str, Emotion, Delivery | None]
TaggedChar = tuple[str, Emotion, Delivery | None]


def _is_tag_prefix(text: str) -> bool:
    """Может ли незакрытый фрагмент оказаться началом служебного тега."""
    name, colon, value = text[1:].lower().partition(":")
    if colon:
        return name in _TAG_KINDS and re.fullmatch(r"[a-z0-9_-]{0,32}", value) is not None
    return any(kind.startswith(name) for kind in _TAG_KINDS)


class TaggedSentenceBuffer:
    """Отдаёт предложения без тегов вместе с метаданными их начала.

    Теги могут приходить по частям и несколько сегментов могут оказаться в одном
    токене LLM. Поэтому метаданные сохраняются для каждого видимого символа, а не
    берутся из последнего разобранного тега для всего результата `feed()`.
    """

    def __init__(
        self,
        max_chars: int = 300,
        *,
        default_emotion: Emotion = "neutral",
        default_delivery: Delivery | None = None,
    ) -> None:
        self._raw = ""
        self._emotion: Emotion = default_emotion
        self._delivery: Delivery | None = default_delivery
        self._sentences = SentenceBuffer(max_chars)
        self._tagged_chars: list[TaggedChar] = []

    def feed(self, token: str) -> list[TaggedSegment]:
        return self.consume(token)[1]

    def consume(self, token: str) -> tuple[str, list[TaggedSegment]]:
        """Возвращает видимый текст и законченные сегменты с метаданными."""
        if not token:
            return "", []

        raw = self._raw + token
        self._raw = ""
        visible_parts: list[str] = []
        position = 0

        for match in _TAG.finditer(raw):
            self._append_visible(raw[position : match.start()], visible_parts)
            kind, value = match.group(1).lower(), match.group(2).lower()
            if kind == "expression":
                # Expression labels such as "determined" and "sassy" are normalized
                # to the finite emotion/delivery vocabulary used by the voice pipeline.
                emotion, delivery = EXPRESSION_TO_SPEECH.get(value, ("neutral", "normal"))
                self._emotion = emotion
                self._delivery = delivery
            elif kind == "emotion" and value in EMOTIONS:
                self._emotion = value  # type: ignore[assignment]
            elif kind == "delivery" and value in DELIVERIES:
                self._delivery = value  # type: ignore[assignment]
            position = match.end()

        tail = raw[position:]
        # Не выводим незаконченный тег, если он разбит границей токена.
        bracket = tail.rfind("[")
        if bracket >= 0 and _is_tag_prefix(tail[bracket:]):
            self._append_visible(tail[:bracket], visible_parts)
            self._raw = tail[bracket:]
        else:
            self._append_visible(tail, visible_parts)

        visible = "".join(visible_parts)
        segments = self._sentences.feed(visible)
        return visible, self._attach_metadata(segments)

    def flush(self) -> list[TaggedSegment]:
        # Незаконченный управляющий тег не должен попадать в видимый ответ.
        self._raw = ""
        return self._attach_metadata(self._sentences.flush())

    def _append_visible(self, text: str, output: list[str]) -> None:
        if not text:
            return
        output.append(text)
        self._tagged_chars.extend((char, self._emotion, self._delivery) for char in text)

    def _attach_metadata(self, segments: list[str]) -> list[TaggedSegment]:
        result: list[TaggedSegment] = []
        for segment in segments:
            self._discard_leading_whitespace()
            if self._tagged_chars:
                _, emotion, delivery = self._tagged_chars[0]
            else:
                emotion, delivery = "neutral", None

            # SentenceBuffer возвращает исходный текст с удалёнными только
            # граничными пробелами, поэтому длины достаточно для синхронизации.
            del self._tagged_chars[: len(segment)]
            self._discard_leading_whitespace()
            result.append((segment, emotion, delivery))
        return result

    def _discard_leading_whitespace(self) -> None:
        while self._tagged_chars and self._tagged_chars[0][0].isspace():
            del self._tagged_chars[0]

    @property
    def pending(self) -> str:
        return self._sentences.pending + self._raw
