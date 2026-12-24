"""Гибридное эмоциональное состояние: плавный decay, инерция и ограниченные переходы."""

import math
import re
from datetime import datetime
from typing import Any

from companion.db.models import utcnow
from companion.persona.models import PersonaSettings
from companion.persona.policies import AFFECT_DECAY_RATES, AFFECT_KEYS, DEFAULT_DECAY_RATE
from companion.persona.traits import clamp

_WORDS = re.compile(r"[а-яёa-z0-9-]+", re.IGNORECASE)

# Фразы для лексической классификации (нормализованный текст, слова через пробел).
_POSITIVE_PHRASES: tuple[str, ...] = (
    "спасибо",
    "отлично",
    "супер",
    "класс",
    "рад",
    "рада",
    "понравилось",
    "хорошо",
    "интересно",
    "здорово",
    "получилось",
    "нравится",
)
_NEGATIVE_PHRASES: tuple[str, ...] = (
    "грустно",
    "плохо",
    "плохой",
    "устал",
    "устала",
    "обидно",
    "злюсь",
    "разочарован",
    "разочарована",
    "тревожно",
    "тяжело",
    "страшно",
    "больно",
    "неприятно",
    "бесит",
)
# Явные отрицательные фразы содержат частицу «не» сами по себе.
_NEGATIVE_EXPLICIT: tuple[str, ...] = ("не получилось", "не вышло", "не справился", "не справилась")
_AMBIGUITY_PHRASES: tuple[str, ...] = (
    "не знаю",
    "может быть",
    "возможно",
    "сомневаюсь",
    "наверное",
)
_TASK_PHRASES: tuple[str, ...] = (
    "сделай",
    "помоги",
    "задача",
    "план",
    "напиши",
    "проверь",
    "нужно",
    "исправь",
    "почини",
)
_QUESTION_PHRASES: tuple[str, ...] = (
    "почему",
    "зачем",
    "как",
    "что такое",
    "что значит",
    "кто",
    "где",
    "когда",
    "какой",
    "какая",
    "какие",
    "сколько",
    "можно ли",
    "расскажи",
    "объясни",
    "правда",
)
# Не считать вопросом реплики с отказом обсуждать или просьбой не спрашивать.
_NO_CURIOSITY_PHRASES: tuple[str, ...] = (
    "не хочу обсуждать",
    "не хочу говорить",
    "не спрашивай",
    "не задавай вопрос",
)
_NEGATORS = frozenset({"не", "ни", "без", "нет"})


def _norm(text: str) -> str:
    return " ".join(_WORDS.findall(text.lower()))


def _has_phrase(normalized: str, phrase: str, *, honor_negation: bool = True) -> bool:
    """Поиск целой фразы по границам слов; при необходимости учитывает отрицание."""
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


def _has_any(normalized: str, phrases: tuple[str, ...], *, honor_negation: bool = True) -> bool:
    return any(_has_phrase(normalized, phrase, honor_negation=honor_negation) for phrase in phrases)


def _bounds(key: str) -> tuple[float, float]:
    return (-1.0, 1.0) if key == "valence" else (0.0, 1.0)


def affect_dict(state: Any) -> dict[str, Any]:
    return {
        **{key: round(float(getattr(state, key)), 4) for key in AFFECT_KEYS},
        "updated_at": state.updated_at,
    }


def decay(
    state: dict[str, float],
    baseline: dict[str, float],
    elapsed_seconds: float,
    decay_rate: float = DEFAULT_DECAY_RATE,
) -> dict[str, float]:
    """Экспоненциальный возврат к базовым значениям с разной скоростью по осям."""
    hours = max(0.0, float(elapsed_seconds)) / 3600.0
    scale = max(0.05, float(decay_rate) / DEFAULT_DECAY_RATE)
    result: dict[str, float] = {}
    for key in AFFECT_KEYS:
        low, high = _bounds(key)
        rate = AFFECT_DECAY_RATES.get(key, DEFAULT_DECAY_RATE) * scale
        alpha = 1.0 - math.exp(-rate * hours)
        value = (
            float(state[key]) + (float(baseline.get(key, state[key])) - float(state[key])) * alpha
        )
        result[key] = round(clamp(value, low, high), 4)
    return result


def bounded_update(
    current: dict[str, float],
    deltas: dict[str, float],
    config: PersonaSettings,
    *,
    confidence: float = 0.5,
) -> tuple[dict[str, float], dict[str, float]]:
    """Применяет ограниченные изменения с учётом неопределённости классификации."""
    limit = clamp(float(config.affect_transition_limit), 0.0, 1.0)
    min_delta = clamp(float(config.affect_min_delta), 0.0, 0.2)
    certainty = clamp(confidence, 0.0, 1.0)
    applied: dict[str, float] = {}
    result: dict[str, float] = {}
    for key in AFFECT_KEYS:
        low, high = _bounds(key)
        raw = float(deltas.get(key, 0.0)) * (0.4 + 0.6 * certainty)
        step = clamp(raw, -limit, limit)
        if abs(step) < min_delta:
            step = 0.0
        applied[key] = round(step, 4)
        result[key] = round(clamp(float(current[key]) + step, low, high), 4)
    return result, applied


def elapsed_seconds(since: datetime) -> float:
    return max(0.0, (utcnow() - since).total_seconds())


def classify_turn(user_message: str, assistant_text: str) -> tuple[dict[str, float], float]:
    """Консервативная эвристика по тексту хода (без вызова LLM).

    Учитывает русскую пунктуацию, многословные фразы, отрицания и контекст.
    Не делает выводов о чувствах пользователя по одной реплике и не трактует
    отсутствие сообщений как эмоциональное состояние.
    """
    combined = f"{user_message} {assistant_text}"
    normalized = _norm(combined)
    deltas = {key: 0.0 for key in AFFECT_KEYS}
    if not normalized:
        return deltas, 0.2

    positive = _has_any(normalized, _POSITIVE_PHRASES)
    negative = _has_any(normalized, _NEGATIVE_PHRASES) or _has_any(
        normalized, _NEGATIVE_EXPLICIT, honor_negation=False
    )
    ambiguity = _has_any(normalized, _AMBIGUITY_PHRASES, honor_negation=False)
    task = _has_any(normalized, _TASK_PHRASES)

    no_curiosity = _has_any(normalized, _NO_CURIOSITY_PHRASES, honor_negation=False)
    has_question_mark = "?" in combined
    has_question_word = _has_any(normalized, _QUESTION_PHRASES)
    curiosity = (has_question_mark or has_question_word) and not no_curiosity

    hits = 0
    if positive:
        deltas["valence"] += 0.18
        deltas["tension"] -= 0.06
        hits += 1
    if negative:
        deltas["valence"] -= 0.20
        deltas["tension"] += 0.10
        hits += 1
    if curiosity:
        # Обычный вопрос — мягкий сигнал интереса, а не сильная эмоция.
        deltas["arousal"] += 0.06
        deltas["engagement"] += 0.06
        hits += 1
    if task:
        deltas["engagement"] += 0.10
        deltas["energy"] += 0.06
        hits += 1
    if ambiguity:
        deltas["tension"] += 0.04
        hits += 1

    # Один ход даёт невысокую уверенность: состояние меняется плавно.
    confidence = round(min(0.55, 0.22 + 0.10 * hits), 3)
    return deltas, confidence
