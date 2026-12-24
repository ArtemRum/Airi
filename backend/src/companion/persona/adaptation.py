"""Adaptation Engine: наблюдения → закономерности → предложения → контролируемое применение."""

import hashlib
import re
from collections import defaultdict
from typing import Any

from companion.persona.policies import (
    ADAPTATION_MAX_CHANGE_PER_PERIOD,
    ADAPTATION_MIN_CONFIDENCE,
    ADAPTATION_MIN_OBSERVATIONS,
    MAX_LEARNED_ADJUSTMENT,
    TRAITS,
)
from companion.persona.protocol import TurnObservation
from companion.persona.repository import PersonaRepository
from companion.persona.traits import bounded_delta, trait_view

_WORD = re.compile(r"[а-яёa-z-]+", re.IGNORECASE)

# User Personalization: предпочтения пользователя к формату общения.
# Это НЕ черты Airi и никогда не участвуют в предложениях адаптации характера.
_PERSONALIZATION_SIGNALS: tuple[tuple[tuple[str, ...], str, str], ...] = (
    (
        (
            "подробнее",
            "подробно",
            "подробные",
            "подробных",
            "по шагам",
            "пошагово",
            "пошаговые",
            "пошаговых",
            "детальнее",
            "развёрнуто",
        ),
        "detail",
        "prefers_detailed_explanations",
    ),
    (
        ("короче", "кратко", "покороче", "без подробностей"),
        "brevity",
        "prefers_concise_answers",
    ),
    (
        ("не задавай вопрос", "меньше вопросов", "реже спрашивай", "столько вопросов"),
        "questions",
        "prefers_fewer_questions",
    ),
    (
        ("эмодзи", "смайлики", "смайлик"),
        "emoji",
        "emoji_preference",
    ),
)

# Явная обратная связь о поведении самой Airi (не о предпочтениях пользователя).
# Каждый паттерн — осмысленная фраза, а не одиночное слово: «подробнее» и «короче»
# сюда не входят.
_PERSONALITY_FEEDBACK: tuple[tuple[tuple[str, ...], str, float, bool], ...] = (
    # (фразы, черта, направление, honor_negation)
    (
        (
            "будь добрее",
            "будь теплее",
            "будь мягче",
            "больше теплоты",
            "больше тепла",
            "больше доброты",
            "проявляй больше тепла",
        ),
        "warmth",
        1.0,
        True,
    ),
    (("будь холоднее", "будь суше", "меньше теплоты", "меньше доброты"), "warmth", -1.0, True),
    (
        (
            "будь веселее",
            "будь игривее",
            "будь игривой",
            "больше юмора",
            "больше игривости",
            "хочу чтобы ты была игривее",
            "мне нравится когда ты шутишь",
            "будь более игривой",
        ),
        "playfulness",
        1.0,
        True,
    ),
    (
        (
            "будь серьёзнее",
            "будь серьезнее",
            "меньше шуток",
            "слишком игривая",
            "слишком легкомысленная",
        ),
        "playfulness",
        -1.0,
        True,
    ),
    (
        (
            "не будь такой серьёзной",
            "не будь такой серьезной",
            "не будь слишком серьёзной",
            "не будь слишком серьезной",
        ),
        "playfulness",
        1.0,
        False,
    ),
    (
        (
            "будь прямее",
            "будь прямолинейнее",
            "больше прямоты",
            "мне нравится твоя прямота",
            "нравится твоя прямота",
            "говори прямее",
        ),
        "directness",
        1.0,
        True,
    ),
    (("будь осторожнее в формулировках", "смятчай формулировки"), "directness", -1.0, True),
    (
        (
            "будь любознательнее",
            "будь любознательной",
            "больше любознательности",
            "проявляй больше любознательности",
            "проявляй больше интереса",
            "интересуйся больше",
            "будь более любознательной",
        ),
        "curiosity",
        1.0,
        True,
    ),
    (
        (
            "будь инициативнее",
            "будь инициативной",
            "больше инициативы",
            "проявляй больше инициативы",
            "будь более инициативной",
        ),
        "initiative",
        1.0,
        True,
    ),
    (
        (
            "будь выразительнее",
            "будь выразительной",
            "будь более выразительной",
            "больше выразительности",
        ),
        "expressiveness",
        1.0,
        True,
    ),
    (
        (
            "будь сдержаннее",
            "будь сдержанной",
            "будь более сдержанной",
            "меньше выразительности",
            "говори сдержаннее",
        ),
        "expressiveness",
        -1.0,
        True,
    ),
    (
        ("будь общительнее", "будь общительной", "будь более общительной", "больше общительности"),
        "sociability",
        1.0,
        True,
    ),
    (
        (
            "будь вдумчивее",
            "будь вдумчивой",
            "будь более вдумчивой",
            "чаще анализируй",
            "больше вдумчивости",
        ),
        "reflectiveness",
        1.0,
        True,
    ),
)
_NEGATORS = frozenset({"не", "ни", "без", "нет"})


_POLITENESS_FILLERS = frozenset({"пожалуйста", "пожалуй", "плиз", "чуть", "немного", "сейчас"})


def _normalize(text: str) -> str:
    words = [word for word in _WORD.findall(text.lower()) if word not in _POLITENESS_FILLERS]
    return " ".join(words)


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


def observation_signature(kind: str, source: str, payload: dict[str, Any]) -> str:
    raw = f"{kind}|{source}|{sorted(payload.items())}"
    return hashlib.sha256(raw.encode()).hexdigest()[:64]


def extract_observations(observation: TurnObservation) -> list[dict[str, Any]]:
    """Извлекает observations из одного хода без вызова LLM."""
    text = _normalize(observation.user_message)
    if not text:
        return []
    results: list[dict[str, Any]] = []
    source = f"turn:{observation.turn_id}"
    # A. User Personalization: только предпочтения к формату, не черты характера.
    for phrases, kind_suffix, signal in _PERSONALIZATION_SIGNALS:
        if any(_has_phrase(text, phrase, honor_negation=False) for phrase in phrases):
            results.append(
                {
                    "kind": f"personalization:{kind_suffix}",
                    "source": source,
                    "payload": {"signal": signal},
                    "confidence": 0.6,
                }
            )
    # B. Airi Personality Feedback: только явная обратная связь о поведении Airi.
    feedback_text = _normalize(observation.explicit_feedback or observation.user_message)
    if feedback_text:
        for phrases, trait, direction, honor_negation in _PERSONALITY_FEEDBACK:
            if any(
                _has_phrase(feedback_text, phrase, honor_negation=honor_negation)
                for phrase in phrases
            ):
                results.append(
                    {
                        "kind": "personality_feedback",
                        "source": source,
                        "payload": {"trait": trait, "direction": direction},
                        "confidence": 0.8,
                    }
                )
                break
    return results


async def record_observations(
    repository: PersonaRepository, observations: list[dict[str, Any]]
) -> int:
    """Дедуплицирует наблюдения: повтор того же хода не учитывается дважды."""
    added = 0
    for item in observations:
        signature = observation_signature(item["kind"], item["source"], item["payload"])
        ok = await repository.add_observation(
            signature=signature,
            kind=item["kind"],
            source=item["source"],
            payload=item["payload"],
            confidence=float(item.get("confidence", 0.5)),
        )
        if ok:
            added += 1
    return added


async def detect_proposals(repository: PersonaRepository, settings: Any) -> list[dict[str, Any]]:
    """Ищет устойчивые закономерности и формирует предложения с источниками."""
    if not bool(getattr(settings, "adaptation_enabled", True)):
        return []
    observations = await repository.list_observations(limit=1000)
    groups: dict[tuple[str, str, int], list[Any]] = defaultdict(list)
    for obs in observations:
        # User Personalization никогда не превращается в изменение характера.
        if obs.kind != "personality_feedback":
            continue
        trait = obs.payload_json.get("trait")
        direction = obs.payload_json.get("direction")
        if trait not in TRAITS or direction not in (-1, 1):
            continue
        groups[(obs.kind, trait, int(direction))].append(obs)

    created: list[dict[str, Any]] = []
    for (kind, trait, direction), rows in groups.items():
        sources = {row.source for row in rows}
        mean_confidence = sum(row.confidence for row in rows) / len(rows)
        # Одно сообщение не меняет характер: нужны повторы и разные источники.
        if len(rows) < ADAPTATION_MIN_OBSERVATIONS or len(sources) < 2:
            continue
        if mean_confidence < ADAPTATION_MIN_CONFIDENCE:
            continue
        trait_row = await repository.get_trait(trait)
        if trait_row is None or trait_row.locked:
            continue
        if abs(trait_row.learned_adjustment) >= MAX_LEARNED_ADJUSTMENT - 0.01:
            continue

        delta = round(0.02 * direction, 4)
        signature = hashlib.sha256(f"{kind}:{trait}:{direction}".encode()).hexdigest()[:64]
        period_days = max(1, int(getattr(settings, "adaptation_period_days", 7)))
        cap = float(
            getattr(settings, "adaptation_max_change_per_period", ADAPTATION_MAX_CHANGE_PER_PERIOD)
        )
        used = await repository.applied_adjustment_within(period_days)
        auto = (
            getattr(settings, "adaptation_mode", "manual") == "auto_small"
            and mean_confidence >= 0.75
            and used + abs(delta) <= cap
        )
        label = TRAITS[trait][0]
        reason = (
            f"Повторяющаяся обратная связь о поведении Airi ({len(rows)} наблюдений, "
            f"{len(sources)} источников): предложено изменить «{label}» на "
            f"{'+' if direction > 0 else ''}{delta:.2f}."
        )
        proposal = await repository.add_proposal(
            observation_signature=signature,
            trait=trait,
            delta=delta,
            reason=reason,
            sources=sorted(sources)[:10],
            confidence=round(mean_confidence, 3),
            status="pending",
        )
        if proposal is None:
            continue
        if auto:
            applied = await apply_proposal(repository, settings, proposal.id)
            if applied is not None:
                proposal = await repository.resolve_proposal(
                    proposal.id, "applied", note="Автоматическое применение мелкого изменения"
                )
        if proposal is not None:
            created.append(
                {
                    "id": proposal.id,
                    "trait": proposal.trait,
                    "delta": proposal.delta,
                    "status": proposal.status,
                    "reason": proposal.reason,
                }
            )
    return created


async def apply_proposal(
    repository: PersonaRepository, settings: Any, proposal_id: Any
) -> dict[str, Any] | None:
    """Применяет предложение с проверкой блокировки и лимитов."""
    import uuid

    pid = proposal_id if isinstance(proposal_id, uuid.UUID) else uuid.UUID(str(proposal_id))
    proposal = await repository.get_proposal(pid)
    if proposal is None or proposal.status != "pending" or not proposal.trait:
        return None
    trait_row = await repository.get_trait(proposal.trait)
    if trait_row is None or trait_row.locked:
        return None
    cap = float(
        getattr(settings, "adaptation_max_change_per_period", ADAPTATION_MAX_CHANGE_PER_PERIOD)
    )
    period_days = max(1, int(getattr(settings, "adaptation_period_days", 7)))
    if await repository.applied_adjustment_within(period_days) + abs(proposal.delta) > cap:
        return None
    new_adjustment = bounded_delta(trait_row.learned_adjustment, proposal.delta, max_step=0.05)
    before = trait_view(trait_row)
    updated = await repository.update_trait(proposal.trait, {"learned_adjustment": new_adjustment})
    assert updated is not None
    after = trait_view(updated)
    await repository.add_history(
        entity="adaptation",
        action="applied",
        source="proposal",
        reason=proposal.reason,
        before=before,
        after={
            **after,
            "delta": round(after["learned_adjustment"] - before["learned_adjustment"], 4),
        },
    )
    await repository.resolve_proposal(pid, "applied", note="Принято пользователем")
    return after
