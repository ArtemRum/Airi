"""Двухкомпонентная модель черт характера: baseline + накопленная адаптация."""

from typing import Any

from companion.persona.models import PersonaTrait
from companion.persona.policies import MAX_LEARNED_ADJUSTMENT, TRAITS


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def effective_value(baseline: float, learned_adjustment: float) -> float:
    """Детерминированный итог с ограничением диапазона 0..1."""
    return round(clamp(baseline + learned_adjustment), 4)


def trait_view(row: PersonaTrait) -> dict[str, Any]:
    label, description = TRAITS.get(row.trait, (row.trait, ""))
    return {
        "trait": row.trait,
        "label": label,
        "description": description,
        "baseline": round(float(row.baseline), 4),
        "initial_baseline": round(float(row.initial_baseline), 4),
        "learned_adjustment": round(float(row.learned_adjustment), 4),
        "effective_value": effective_value(row.baseline, row.learned_adjustment),
        "locked": bool(row.locked),
    }


def bounded_delta(
    current_adjustment: float,
    delta: float,
    *,
    max_step: float = 0.02,
    max_learned: float = MAX_LEARNED_ADJUSTMENT,
) -> float:
    """Ограничивает шаг и суммарное накопленное изменение одной черты."""
    step = max(-max_step, min(max_step, float(delta)))
    return round(max(-max_learned, min(max_learned, current_adjustment + step)), 4)
