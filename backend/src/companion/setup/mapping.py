"""Детерминированное преобразование ответов опроса в настройки подсистем.

Никаких случайных значений и обязательных LLM-вызовов. Результат полностью
определён ответами и текущим состоянием; свободный текст не записывается
в Identity или Personality напрямую — только как проверенное пожелание
и детерминированные сигналы.
"""

from dataclasses import dataclass, field
from typing import Any

from companion.persona.adaptation import observation_signature
from companion.persona.policies import (
    DEFAULT_BASELINES,
    DEFAULT_INITIATIVE_CATEGORIES,
    PERSONA_CONTEXT_PREFERENCES_MAX_CHARS,
    TRAITS,
)
from companion.setup.capabilities import CAPABILITIES_BY_ID, STATUS_LABELS, capability_statuses
from companion.setup.catalog import (
    AUTONOMY_LABELS,
    BOUNDARY_LABELS,
    BOUNDARY_TO_CAPABILITY,
    COMMUNICATION_LABELS,
    EMOTION_LABELS,
    INITIATIVE_LABELS,
    MEMORY_CAPTURE_LABELS,
    MEMORY_CATEGORY_LABELS,
    ROLE_LABELS,
    TRAIT_LABELS,
)
from companion.setup.schemas import SetupAnswers

MIN_TRAIT = 0.10
MAX_TRAIT = 0.95
SETUP_SOURCE = "setup_wizard:v1"

# Детерминированные сдвиги относительно DEFAULT_BASELINES.
TRAIT_EFFECTS: dict[str, dict[str, float]] = {
    "warm": {"warmth": 0.18, "directness": -0.06, "sociability": 0.06},
    "curious": {"curiosity": 0.20, "reflectiveness": 0.06},
    "playful": {"playfulness": 0.32, "expressiveness": 0.10},
    "calm": {"reflectiveness": 0.12, "expressiveness": -0.16, "initiative": -0.12},
    "direct": {"directness": 0.28, "warmth": -0.06},
    "shy": {"sociability": -0.28, "initiative": -0.16, "expressiveness": -0.16},
    "energetic": {"sociability": 0.22, "expressiveness": 0.16, "initiative": 0.12},
    "thoughtful": {"reflectiveness": 0.28, "directness": -0.08, "playfulness": -0.10},
}

ROLE_EFFECTS: dict[str, dict[str, float]] = {
    "close_companion": {"warmth": 0.08, "sociability": 0.06},
    "smart_assistant": {"directness": 0.08, "reflectiveness": 0.06, "playfulness": -0.08},
    "creative_partner": {"curiosity": 0.08, "playfulness": 0.06},
    "interest_friend": {"sociability": 0.08, "playfulness": 0.06},
    "a_bit_of_everything": {},
    "other": {},
}

EMOTION_EXPRESSIVENESS: dict[str, float] = {
    "restrained": -0.22,
    "natural": 0.0,
    "expressive": 0.12,
    "vivid": 0.22,
}

AFFECT_DYNAMICS: dict[str, dict[str, float]] = {
    "restrained": {"transition_limit": 0.14, "decay_rate": 0.55},
    "natural": {"transition_limit": 0.25, "decay_rate": 0.40},
    "expressive": {"transition_limit": 0.40, "decay_rate": 0.32},
    "vivid": {"transition_limit": 0.55, "decay_rate": 0.26},
}

INITIATIVE_POLICY: dict[str, dict[str, int]] = {
    "reactive": {"cooldown_seconds": 900, "max_per_hour": 1},
    "balanced": {"cooldown_seconds": 600, "max_per_hour": 3},
    "proactive": {"cooldown_seconds": 420, "max_per_hour": 5},
}

# Словари детерминированных сигналов из свободного описания характера.
FREE_TEXT_TRAIT_SIGNALS: tuple[tuple[tuple[str, ...], dict[str, float]], ...] = (
    (("добр", "тепл", "забот", "мягк"), {"warmth": 0.10}),
    (("шут", "игрив", "весел", "юмор"), {"playfulness": 0.12}),
    (("спокой", "сдержан", "ровн"), {"expressiveness": -0.12, "reflectiveness": 0.04}),
    (("прям", "честн", "откровен"), {"directness": 0.10}),
    (("любопыт", "интерес", "исслед"), {"curiosity": 0.10}),
    (("вдумчив", "аналит", "размышл"), {"reflectiveness": 0.10}),
    (("общительн", "энергичн", "жив"), {"sociability": 0.10}),
    (("инициатив", "самостоятельн"), {"initiative": 0.10}),
)

# Только ограничения (запреты/подтверждения), копируемые в Identity как данные.
RESTRICTION_BOUNDARIES: dict[str, str] = {
    "local_confirm": "Изменять файлы только после подтверждения пользователя.",
    "apps_no_external": "Не выполнять внешние действия без разрешения пользователя.",
    "system_confirm_dangerous": "Запрашивать подтверждение перед потенциально опасными операциями.",
}


@dataclass
class SetupPlan:
    profile_values: dict[str, Any] = field(default_factory=dict)
    identity_values: dict[str, Any] = field(default_factory=dict)
    trait_baselines: dict[str, float] = field(default_factory=dict)
    settings_values: dict[str, Any] = field(default_factory=dict)
    personalization_observations: list[dict[str, Any]] = field(default_factory=list)
    desired_capabilities: list[dict[str, Any]] = field(default_factory=list)
    memory_preferences: dict[str, Any] = field(default_factory=dict)
    autonomy_preferences: dict[str, Any] = field(default_factory=dict)
    intro: str = ""
    sections: dict[str, list[str]] = field(default_factory=dict)
    changes: dict[str, Any] = field(default_factory=dict)
    limitations: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def safe_text(value: Any, limit: int) -> str:
    """Очищает пользовательский текст от управляющих символов и тегов контекста."""
    text = str(value or "")
    cleaned = "".join(char for char in text if char >= " " or char in "\n\t")
    cleaned = cleaned.replace("\n", " ").replace("\t", " ").strip()
    for tag in ("<persona_context>", "</persona_context>", "<memory_context>", "</memory_context>"):
        cleaned = cleaned.replace(tag, "")
    cleaned = " ".join(cleaned.split())
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    return cleaned


def _join_labels(ids: list[str], labels: dict[str, str], limit: int = 3) -> str:
    items = [labels[item].lower() for item in ids if item in labels]
    if not items:
        return ""
    head = items[:limit]
    tail = items[limit:]
    joined = ", ".join(head)
    if tail:
        joined += f" и ещё {len(tail)}"
    return joined


def build_trait_baselines(
    answers: SetupAnswers, current_traits: dict[str, dict[str, Any]]
) -> dict[str, float]:
    """Считает 8 baseline детерминированно; не трогает learned_adjustment.

    Полный ответ на вопрос о характере задаёт baseline от DEFAULT_BASELINES.
    Частичный ответ без выбранных качеств (например, только роль/эмоция или
    свободный текст) не сбрасывает ручную настройку: свободный текст лишь
    сдвигает текущие baseline детерминированными сигналами.
    """
    personality = answers.personality
    role = answers.role
    emotion = answers.emotion

    def apply(
        values: dict[str, float], effects: dict[str, float], weight: float = 1.0
    ) -> None:
        for trait, delta in effects.items():
            if trait in values:
                values[trait] += delta * weight

    if personality.selected:
        values = dict(DEFAULT_BASELINES)
        priority = set(personality.priority)
        if role.primary:
            apply(values, ROLE_EFFECTS.get(role.primary, {}))
        for trait_id in personality.selected:
            weight = 1.5 if trait_id in priority else 1.0
            apply(values, TRAIT_EFFECTS.get(trait_id, {}), weight=weight)
        description = personality.free_text.lower()
        for phrases, effects in FREE_TEXT_TRAIT_SIGNALS:
            if any(phrase in description for phrase in phrases):
                apply(values, effects)
        if emotion.style:
            values["expressiveness"] += EMOTION_EXPRESSIVENESS.get(emotion.style, 0.0)
    else:
        if not personality.free_text.strip():
            return {}
        values = {
            trait: float(current_traits.get(trait, {}).get("baseline", DEFAULT_BASELINES[trait]))
            for trait in TRAITS
        }
        description = personality.free_text.lower()
        for phrases, effects in FREE_TEXT_TRAIT_SIGNALS:
            if any(phrase in description for phrase in phrases):
                apply(values, effects)

    # Ограничения совместимости: крайние значения не вытесняют друг друга полностью.
    if values["warmth"] >= 0.85 and values["directness"] >= 0.85:
        values["directness"] = 0.80
    if values["playfulness"] >= 0.85 and values["reflectiveness"] >= 0.85:
        values["playfulness"] = 0.78

    result: dict[str, float] = {}
    for trait in TRAITS:
        value = round(max(MIN_TRAIT, min(MAX_TRAIT, values[trait])), 4)
        current = current_traits.get(trait, {}).get("baseline")
        if current is None or abs(float(current) - value) >= 0.0001:
            result[trait] = value
    return result


def build_preferences(answers: SetupAnswers) -> tuple[str, list[dict[str, Any]]]:
    """Формат общения → profile.preferences и personalization:* наблюдения.

    Здесь никогда не формируются personality_feedback и не меняются черты.
    """
    comm = answers.communication
    lines: list[str] = []
    observations: list[dict[str, Any]] = []

    def observe(kind: str, signal: str) -> None:
        payload = {"signal": signal}
        observations.append(
            {
                "signature": observation_signature(kind, SETUP_SOURCE, payload),
                "kind": kind,
                "source": SETUP_SOURCE,
                "payload": payload,
                "confidence": 0.9,
            }
        )

    if "detailed" in comm.styles or comm.explanations == "more":
        lines.append("Отвечай подробнее, раскрывай детали и нюансы.")
        observe("personalization:detail", "prefers_detailed_explanations")
    if "brief" in comm.styles or comm.explanations == "just_answer":
        lines.append("Отвечай короче и по существу.")
        observe("personalization:brevity", "prefers_concise_answers")
    if "casual" in comm.styles:
        lines.append("Общайся непринуждённо, без лишней формальности.")
    if "direct" in comm.styles:
        lines.append("Говори прямо и честно, без лишних оговорок.")
    if "gentle" in comm.styles:
        lines.append("Используй мягкий и деликатный тон.")
    if "humorous" in comm.styles:
        lines.append("Допустим уместный лёгкий юмор.")
    if comm.question_frequency == "fewer":
        lines.append("Задавай меньше уточняющих вопросов.")
        observe("personalization:questions", "prefers_fewer_questions")
    elif comm.question_frequency == "more":
        lines.append("Можно чаще задавать уточняющие вопросы.")
    if comm.emoji == "never":
        lines.append("Не используй эмодзи.")
        observe("personalization:emoji", "emoji_preference")
    elif comm.emoji == "often":
        lines.append("Уместно использовать эмодзи.")
        observe("personalization:emoji", "emoji_preference")
    if comm.structure == "structured":
        lines.append("Структурируй ответы списками и короткими блоками.")
    elif comm.structure == "freeform":
        lines.append("Предпочитаю свободную форму без списков.")
    if comm.long_messages == "prefer_short":
        lines.append("Избегай длинных сообщений, разбивай мысль на части.")

    text = " ".join(lines)[:PERSONA_CONTEXT_PREFERENCES_MAX_CHARS]
    return text, observations


def build_identity_values(
    answers: SetupAnswers, current_identity: dict[str, Any]
) -> dict[str, Any]:
    """Роль, самоописание и явные ограничения пользователя."""
    role = answers.role
    role_ids = ([role.primary] if role.primary else []) + role.secondary
    role_labels = [ROLE_LABELS[item].lower() for item in role_ids if item in ROLE_LABELS]
    if role.primary in ROLE_LABELS and role_labels:
        role_labels[0] = ROLE_LABELS[role.primary]
    custom_role = safe_text(role.custom_description, 160)
    if custom_role:
        role_labels.append(custom_role)
    role_text = "; ".join(role_labels) if role_labels else ""
    result: dict[str, Any] = {}
    if role_text:
        result["role"] = safe_text(role_text, 200)

    # Самоописание — структурированное резюме подтверждённых ответов, а не сырой ввод.
    # При полностью пропущенном опросе существующее самоописание не перезаписывается.
    parts: list[str] = []
    if role_text:
        parts.append(f"Ты — Airi, {role_text}.")
    traits = _join_labels(answers.personality.selected, TRAIT_LABELS)
    if traits:
        parts.append(f"Характер: {traits}.")
    # Свободное описание — пользовательское пожелание, а не системная инструкция:
    # сохраняется в setup_state/предпросмотре и влияет на черты только через
    # детерминированные сигналы, не попадая в profile.persona.
    if parts and (role_text or answers.personality.selected):
        result["self_description"] = " ".join(parts)[:4000]

    # Добавляем только явные ограничения, не удаляя базовые ценности и границы.
    existing = [str(item) for item in (current_identity.get("boundaries") or [])]
    added: list[str] = []
    for choice in answers.boundaries.choices:
        restriction = RESTRICTION_BOUNDARIES.get(choice)
        if restriction and restriction not in existing and restriction not in added:
            added.append(restriction)
    if added:
        result["boundaries"] = (existing + added)[:20]
    return result


def build_settings_values(
    answers: SetupAnswers, current_initiative: dict[str, Any]
) -> dict[str, Any]:
    """Динамика аффекта и политика инициативы, без смены эмоционального состояния."""
    values: dict[str, Any] = {}
    if answers.emotion.style:
        for key, value in AFFECT_DYNAMICS[answers.emotion.style].items():
            values[f"affect_{key}"] = value
        # affect_baseline_json и persona_affective_state не меняются.

    ini = answers.initiative
    if ini.level or ini.categories is not None:
        level = ini.level or current_initiative.get("level", "balanced")
        policy = INITIATIVE_POLICY.get(level, INITIATIVE_POLICY["balanced"])
        categories = dict(DEFAULT_INITIATIVE_CATEGORIES)
        current_categories = current_initiative.get("categories") or {}
        if ini.categories is not None:
            for name in ("conversational", "contextual", "memory"):
                picked = getattr(ini.categories, name)
                if picked is not None:
                    categories[name] = picked
                elif current_categories.get(name) is not None:
                    categories[name] = bool(current_categories[name])
        # Activity Engine не реализован: wizard никогда не включает category=task.
        categories["task"] = False
        values.update(
            {
                "initiative_level": level,
                "initiative_cooldown_seconds": policy["cooldown_seconds"],
                "initiative_max_per_hour": policy["max_per_hour"],
                "initiative_paused": not any(categories.values()),
                "initiative_categories_json": categories,
            }
        )
    return values


def build_desired_capabilities(
    answers: SetupAnswers,
) -> tuple[list[dict[str, Any]], list[str]]:
    requested: list[tuple[str, str, bool]] = []
    limitations: list[str] = []
    priority = set(answers.capabilities.priority_ids)
    for cap_id in answers.capabilities.desired_ids:
        requested.append((cap_id, "capabilities", cap_id in priority))
    for choice in answers.boundaries.choices:
        cap_id = BOUNDARY_TO_CAPABILITY.get(choice)
        if cap_id:
            requested.append((cap_id, "boundaries", False))
    if answers.initiative.categories and answers.initiative.categories.task:
        limitations.append(
            "Категория задач инициативы пока отключена в runtime (Activity Engine не реализован); "
            "пожелание сохранено, внешние действия не разрешаются."
        )

    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    statuses = capability_statuses([cap_id for cap_id, _, _ in requested])
    for cap_id, source, is_priority in requested:
        status = statuses.get(cap_id)
        if cap_id in seen or status is None:
            continue
        seen.add(cap_id)
        cap = CAPABILITIES_BY_ID[cap_id]
        result.append(
            {
                "id": cap.id,
                "name": cap.name,
                "status": status,
                "status_label": STATUS_LABELS[status],
                "priority": is_priority,
                "source": source,
                "grants_permission": False,
            }
        )
        if status != "available":
            limitations.append(
                f"«{cap.name}»: {cap.availability} (пожелание сохранено, не активировано)."
            )
    return result, limitations


def build_intro(answers: SetupAnswers, desired_capabilities: list[dict[str, Any]]) -> str:
    """Небольшое вступление от лица Airi строго по подтверждённым ответам."""
    role = answers.role
    role_ids = ([role.primary] if role.primary else []) + role.secondary
    role_text = _join_labels(role_ids, ROLE_LABELS, limit=2)
    parts: list[str] = []
    if role_text:
        parts.append(f"Похоже, тебе нужен компаньон: {role_text}.")
    else:
        parts.append("Похоже, мы только начинаем знакомиться.")

    traits = _join_labels(answers.personality.selected, TRAIT_LABELS, limit=3)
    initiative = INITIATIVE_LABELS.get(answers.initiative.level or "", "")
    if traits or initiative:
        character = []
        if traits:
            character.append(f"стараться быть {traits}")
        if initiative == INITIATIVE_LABELS["reactive"]:
            character.append("в основном ждать твоих обращений")
        elif initiative == INITIATIVE_LABELS["balanced"]:
            character.append("поддерживать темы, когда это уместно")
        elif initiative == INITIATIVE_LABELS["proactive"]:
            character.append("чаще предлагать идеи и следующий шаг")
        parts.append("Я буду " + " и ".join(character) + ".")

    styles = _join_labels(answers.communication.styles, COMMUNICATION_LABELS, limit=2)
    if styles:
        parts.append(f"В общении ориентируюсь на стиль: {styles}.")

    if answers.memory.categories:
        parts.append("Буду учитывать выбранные тобой темы для памяти в наших разговорах.")

    unavailable = [item for item in desired_capabilities if item["status"] != "available"]
    if unavailable:
        parts.append(
            "Твои пожелания на будущее я сохранила отдельно — "
            "пока не буду обещать их как готовые возможности."
        )
    else:
        parts.append("Кажется, нам будет о чём поговорить!")
    return " ".join(parts)


def build_plan(answers: SetupAnswers, current: dict[str, Any]) -> SetupPlan:
    """Собирает полный план применяемых изменений и человекочитаемое превью."""
    plan = SetupPlan()
    preferences, plan.personalization_observations = build_preferences(answers)
    if preferences:
        plan.profile_values["preferences"] = preferences
    plan.identity_values = build_identity_values(answers, current.get("identity") or {})
    if plan.identity_values.get("self_description"):
        plan.profile_values["persona"] = plan.identity_values["self_description"]
    plan.trait_baselines = build_trait_baselines(answers, current.get("traits") or {})
    plan.settings_values = build_settings_values(answers, current.get("initiative") or {})

    desired, limitations = build_desired_capabilities(answers)
    plan.desired_capabilities = desired
    plan.limitations.extend(limitations)

    plan.memory_preferences = {
        "categories": list(answers.memory.categories),
        "capture_mode": answers.memory.capture_mode,
        "desired_only": True,
        "note": (
            "Пожелания пользователя; параметры автозахвата и политика "
            "подтверждения Core Memory не меняются."
        ),
    }
    if answers.memory.capture_mode and answers.memory.capture_mode != "undecided":
        plan.limitations.append(
            "Режим запоминания сохранён как предпочтение: параметры автозахвата памяти "
            "пока задаются только в конфигурации backend; подтверждение Core Memory сохраняется."
        )
    if "tasks" in answers.memory.categories or any(
        item["id"] == "task_reminders" for item in desired
    ):
        plan.limitations.append(
            "Автоматические напоминания о задачах пока не работают (нет планировщика); "
            "записи Prospective Memory сохраняются."
        )

    plan.autonomy_preferences = {
        "choices": list(answers.boundaries.choices),
        "autonomy": answers.boundaries.autonomy,
        "require_confirmation": answers.boundaries.require_confirmation,
        "desired_only": True,
        "grants_permissions": False,
        "note": (
            "Предпочтения пользователя; Activity Engine остаётся "
            "источником фактических разрешений."
        ),
    }
    if answers.emotion.voice_visual_importance == "important":
        plan.limitations.append(
            "Выразительность в голосе и визуальном образе пока ограничена: Qwen3-TTS Base "
            "использует эмоции для пауз/вставок, а аватара ещё нет."
        )
    if answers.emotion.style:
        plan.limitations.append(
            "Конкретное эмоциональное состояние Airi продолжает формироваться динамически "
            "по ходам, а не фиксируется по выбранному стилю."
        )

    free_description = safe_text(answers.free_description, 2000)
    if free_description:
        plan.warnings.append(
            "Свободное описание сохранено как пожелание пользователя; "
            "оно не записано напрямую в системные правила или черты характера."
        )
    character_wish = safe_text(answers.personality.free_text, 400)
    if character_wish:
        plan.warnings.append(
            "Пожелание о характере сохранено как пользовательский ввод; "
            "в Identity и системные правила оно напрямую не записывается."
        )

    plan.intro = build_intro(answers, desired)

    # Человекочитаемые разделы.preview (без внутренних числовых параметров).
    identity_lines: list[str] = []
    if plan.identity_values.get("role"):
        identity_lines.append(f"Роль: {plan.identity_values['role']}.")
    if plan.profile_values.get("persona"):
        identity_lines.append(f"Самоописание: {plan.profile_values['persona']}")
    if plan.trait_baselines:
        changed = [TRAITS[name][0] for name in plan.trait_baselines if name in TRAITS]
        identity_lines.append("Особенности характера: " + ", ".join(changed) + ".")
    if preferences:
        identity_lines.append("Стиль общения: " + preferences)

    emotion_lines: list[str] = []
    if answers.emotion.style:
        emotion_lines.append(f"Эмоциональность: {EMOTION_LABELS[answers.emotion.style]}.")
    if answers.initiative.level:
        emotion_lines.append(f"Инициативность: {INITIATIVE_LABELS[answers.initiative.level]}.")

    memory_lines = [MEMORY_CATEGORY_LABELS[item] for item in answers.memory.categories]
    if answers.memory.capture_mode:
        memory_lines.append(MEMORY_CAPTURE_LABELS[answers.memory.capture_mode])

    boundary_lines = [BOUNDARY_LABELS[item] for item in answers.boundaries.choices]
    if answers.boundaries.autonomy:
        boundary_lines.append(AUTONOMY_LABELS[answers.boundaries.autonomy])

    plan.sections = {
        "identity": identity_lines,
        "emotion_and_initiative": emotion_lines,
        "memory": memory_lines,
        "capabilities": [f"{item['name']} — {item['status_label']}" for item in desired],
        "boundaries": boundary_lines,
        "character_wishes": [character_wish] if character_wish else [],
        "free_description": [free_description] if free_description else [],
    }
    plan.changes = {
        "identity": {
            "role": plan.identity_values.get("role"),
            "self_description": plan.profile_values.get("persona"),
            "additional_boundaries": plan.identity_values.get("boundaries", []),
        },
        "traits": [TRAITS[name][0] for name in plan.trait_baselines if name in TRAITS],
        "communication_preferences": preferences,
        "character_wishes": character_wish,
        "affect_dynamics": {
            key.removeprefix("affect_"): value
            for key, value in plan.settings_values.items()
            if key in ("affect_transition_limit", "affect_decay_rate")
        },
        "initiative": {
            key: value
            for key, value in plan.settings_values.items()
            if key.startswith("initiative_")
        },
        "memory_preferences": plan.memory_preferences,
        "desired_capabilities": desired,
        "autonomy_preferences": plan.autonomy_preferences,
        "free_description": free_description,
        "preserved": [
            "learned_adjustment и история адаптации",
            "базовые ценности и системные ограничения",
            "голосовой профиль и голосовые настройки",
            "существующие воспоминания",
        ],
    }
    return plan
