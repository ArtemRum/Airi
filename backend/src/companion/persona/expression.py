"""Turn Expression: одно согласованное выражение на логический ход.

Выражение учитывает три слоя:
- устойчивое состояние (affective_state) и характер (effective traits);
- уместную для текущего взаимодействия эмоцию по содержанию реплики пользователя;
- явную подсказку LLM (expression tags), которая имеет приоритет.
"""

import re
from typing import Any

from companion.persona.protocol import TurnExpression
from companion.persona.traits import clamp
from companion.voice.services.emotion import EXPRESSION_TO_SPEECH, Emotion
from companion.voice.speech.models import DELIVERY_BY_EMOTION, Delivery

_WORD = re.compile(r"[а-яёa-z-]+", re.IGNORECASE)

# --- Консервативная классификация содержания реплики (без LLM) ---------------

_SERIOUS_PHRASES: tuple[str, ...] = (
    "умер",
    "умерла",
    "потерял",
    "потеряла",
    "потеря",
    "смерть",
    "болею",
    "заболел",
    "заболела",
    "болезнь",
    "трагедия",
    "авария",
    "развод",
    "уволили",
    "депрессия",
    "паника",
    "страшно",
    "тревожно",
    "грустно",
    "тяжело",
    "плохо",
    "обидно",
    "разочарован",
    "разочарована",
    "не получилось",
    "не вышло",
    "устал",
    "устала",
    "больно",
)
_PERSONAL_DISTRESS_PHRASES: tuple[str, ...] = (
    "у меня",
    "мне плохо",
    "мне грустно",
    "мне тяжело",
    "мне страшно",
    "мне тревожно",
    "я устал",
    "я устала",
    "у меня не получилось",
    "у меня не вышло",
    "я потерял",
    "я потеряла",
    "я болею",
)
_TECHNICAL_PHRASES: tuple[str, ...] = (
    "код",
    "функция",
    "api",
    "sql",
    "ошибка",
    "класс",
    "алгоритм",
    "сервер",
    "python",
    "typescript",
    "интерфейс",
    "запрос",
    "база данных",
    "конфигурация",
    "сборка",
    "ошибка в",
)
_INTERESTING_PHRASES: tuple[str, ...] = (
    "идея",
    "интересно",
    "интересная",
    "интересный",
    "что думаешь",
    "как считаешь",
    "что если",
    "предложение",
    "задумка",
    "концепция",
    "как работает",
    "расскажи",
    "объясни",
)
_NEGATORS = frozenset({"не", "ни", "без", "нет"})


def _normalize(text: str) -> str:
    return " ".join(_WORD.findall(text.lower()))


def _has_phrase(normalized: str, phrase: str, *, honor_negation: bool = True) -> bool:
    haystack = f" {normalized} "
    needle = f" {phrase} "
    start = 0
    while True:
        index = haystack.find(needle, start)
        if index < 0:
            return False
        if not honor_negation:
            return True
        prefix_words = haystack[:index].split()[-2:]
        if not any(word in _NEGATORS for word in prefix_words):
            return True
        start = index + 1


def classify_content(user_message: str) -> str:
    """Возвращает тип содержания реплики: serious / interesting / technical / neutral."""
    normalized = _normalize(user_message)
    if not normalized:
        return "neutral"
    if any(
        _has_phrase(normalized, phrase, honor_negation=phrase.startswith("не "))
        for phrase in _SERIOUS_PHRASES
    ):
        return "serious"
    if any(_has_phrase(normalized, phrase) for phrase in _TECHNICAL_PHRASES):
        return "technical"
    if (
        any(_has_phrase(normalized, phrase) for phrase in _INTERESTING_PHRASES)
        or "?" in user_message
    ):
        return "interesting"
    return "neutral"


def _is_personal_distress(user_message: str) -> bool:
    normalized = _normalize(user_message)
    return any(
        _has_phrase(normalized, phrase, honor_negation=phrase.startswith("не "))
        for phrase in _PERSONAL_DISTRESS_PHRASES
    )


def normalize_hint(hint: str | None) -> tuple[Emotion | None, Delivery | None]:
    """Приводит подсказку LLM к существующему словарю Emotion/Delivery."""
    if not hint:
        return None, None
    key = hint.strip().lower()
    if key in EXPRESSION_TO_SPEECH:
        return EXPRESSION_TO_SPEECH[key]
    from companion.voice.services.emotion import EMOTIONS
    from companion.voice.speech.models import DELIVERIES

    if key in EMOTIONS:
        return key, DELIVERY_BY_EMOTION.get(key, "normal")
    if key in DELIVERIES:
        return None, key
    return None, None


def build_expression(
    affect: dict[str, Any],
    effective_traits: dict[str, float],
    *,
    expression_hint: str | None = None,
    user_message: str = "",
) -> TurnExpression:
    """Детерминированно формирует выражение хода из состояния, характера, содержания и тега LLM."""
    hint_emotion, hint_delivery = normalize_hint(expression_hint)
    valence = float(affect.get("valence", 0.0))
    arousal = float(affect.get("arousal", 0.35))
    tension = float(affect.get("tension", 0.15))
    engagement = float(affect.get("engagement", 0.6))
    expressiveness = float(effective_traits.get("expressiveness", 0.65))
    warmth = float(effective_traits.get("warmth", 0.7))
    curiosity = float(effective_traits.get("curiosity", 0.75))
    content = classify_content(user_message)

    emotion: Emotion
    if hint_emotion is not None:
        emotion = hint_emotion
    elif content == "serious":
        # Неприятное событие важнее общего положительного фона.
        if _is_personal_distress(user_message) and warmth >= 0.6:
            emotion = "empathetic"
        elif warmth >= 0.55:
            emotion = "empathetic"
        else:
            emotion = "concerned"
    elif content == "technical" and tension >= 0.55:
        # Напряжённое состояние не должно окрашивать нейтральный технический вопрос.
        emotion = "neutral"
    elif content == "interesting" and curiosity >= 0.5 and tension < 0.55:
        emotion = "curious"
    elif tension >= 0.55:
        emotion = "concerned"
    elif valence >= 0.45 and arousal >= 0.55:
        emotion = "excited" if expressiveness >= 0.7 else "happy"
    elif valence >= 0.30:
        emotion = "happy"
    elif valence <= -0.30:
        emotion = "sad"
    elif engagement >= 0.65 and curiosity >= 0.65:
        emotion = "curious"
    else:
        emotion = "neutral"

    delivery: Delivery = hint_delivery or DELIVERY_BY_EMOTION.get(emotion, "normal")
    if content == "serious":
        # Серьёзная тема: никакой игривой или возбуждённой подачи.
        if delivery in ("excited", "normal"):
            delivery = "warm" if warmth >= 0.6 else "calm"
    elif content == "technical" and tension >= 0.55 and emotion == "neutral":
        delivery = "calm"
    else:
        if delivery == "normal" and warmth >= 0.8:
            delivery = "warm"
        if delivery == "normal" and float(effective_traits.get("reflectiveness", 0.6)) >= 0.8:
            delivery = "thoughtful"
    if content == "serious" and delivery == "excited":
        delivery = "warm"

    intensity = round(
        clamp(
            (0.30 + 0.35 * abs(valence) + 0.20 * arousal + 0.10 * engagement)
            * (0.65 + 0.35 * expressiveness)
        ),
        4,
    )
    confidence = 0.80 if hint_emotion is not None else 0.60
    return TurnExpression(
        emotion=emotion, intensity=intensity, delivery=delivery, confidence=confidence
    )
