"""Каталог вопросов и вариантов ответов Airi Setup Wizard.

Frontend получает каталог из `GET /api/v1/setup`, а не хранит статические
значения: реестр возможностей и формулировки живут в одном месте.
"""

from dataclasses import dataclass
from typing import Any

from companion.setup.capabilities import CAPABILITIES_BY_ID, capability_views


@dataclass(frozen=True)
class Option:
    id: str
    label: str
    description: str = ""
    group: str = ""
    capability_id: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "label": self.label,
            "description": self.description,
            "group": self.group,
            "capability_id": self.capability_id,
        }


ROLE_OPTIONS: tuple[Option, ...] = (
    Option(
        "close_companion",
        "Близкий компаньон",
        "Собеседник, с которым можно обсуждать повседневную жизнь, "
        "делиться мыслями и просто проводить время.",
    ),
    Option(
        "smart_assistant",
        "Умный помощник",
        "Помощь с задачами, информацией, решениями и практическими вопросами.",
    ),
    Option(
        "creative_partner",
        "Партнёр по творчеству",
        "Совместная работа над идеями, проектами, историями и другими творческими задачами.",
    ),
    Option(
        "interest_friend",
        "Друг по интересам",
        "Общие темы, увлечения, игры, музыка, обсуждения и новые открытия.",
    ),
    Option(
        "a_bit_of_everything",
        "Всего понемногу",
        "Сочетание перечисленных ролей.",
    ),
    Option("other", "Другое", "Опиши роль своими словами."),
)

TRAIT_OPTIONS: tuple[Option, ...] = (
    Option("warm", "Тёплая и заботливая", "Внимательная, поддерживающая, мягкая по тону."),
    Option(
        "curious",
        "Любознательная и увлечённая",
        "Искренне интересуется идеями и задаёт уместные вопросы.",
    ),
    Option(
        "playful", "Игривая и с чувством юмора", "Лёгкость, шутки и живость, когда это уместно."
    ),
    Option("calm", "Спокойная и рассудительная", "Не торопится с выводами, сохраняет ровный тон."),
    Option("direct", "Прямая и честная", "Переходит к сути, открыто говорит о сложном."),
    Option(
        "shy", "Застенчивая и немного сдержанная", "Мягче входит в разговор, не навязывает темы."
    ),
    Option("energetic", "Энергичная и общительная", "Живо поддерживает диалог и развивает тему."),
    Option(
        "thoughtful",
        "Задумчивая и склонная к размышлениям",
        "Анализирует предпосылки, связи и последствия.",
    ),
)

COMMUNICATION_OPTIONS: tuple[Option, ...] = (
    Option(
        "detailed",
        "Подробно и обстоятельно",
        "Нравится разбирать темы, объяснять детали и обсуждать нюансы.",
    ),
    Option(
        "brief",
        "Кратко и по существу",
        "Предпочитаю быстрые ответы без лишних отступлений.",
    ),
    Option(
        "casual",
        "Непринуждённо",
        "Естественный разговорный стиль, без чрезмерной формальности.",
    ),
    Option(
        "direct",
        "Прямо и честно",
        "Лучше говорить открыто, даже когда ответ может быть неприятным.",
    ),
    Option(
        "gentle",
        "Мягко и деликатно",
        "Аккуратная подача и бережный тон.",
    ),
    Option(
        "humorous",
        "С юмором",
        "Лёгкость, шутки и уместная игривость.",
    ),
)

EMOTION_OPTIONS: tuple[Option, ...] = (
    Option("restrained", "Сдержанно", "Эмоции присутствуют, но проявляются ненавязчиво."),
    Option(
        "natural", "Естественно", "Реакция соответствует ситуации, без искусственного усиления."
    ),
    Option(
        "expressive",
        "Выразительно",
        "Не бойся проявлять заинтересованность, радость, удивление и другие реакции.",
    ),
    Option("vivid", "Очень эмоционально", "Яркая и живая манера общения."),
)

INITIATIVE_OPTIONS: tuple[Option, ...] = (
    Option("reactive", "Реактивная", "В основном жди моих обращений и не навязывай разговор."),
    Option(
        "balanced",
        "Сбалансированная",
        "Можешь сама поддерживать интересные темы и предлагать идеи, когда это уместно.",
    ),
    Option(
        "proactive",
        "Инициативная",
        "Активно участвуй в обсуждениях, предлагай планы и находи возможности помочь.",
    ),
)

INITIATIVE_CATEGORY_OPTIONS: tuple[Option, ...] = (
    Option(
        "conversational", "Темы для разговора", "Предлагать содержательную тему в активном диалоге."
    ),
    Option(
        "contextual",
        "Подсказки по контексту",
        "Предлагать следующий шаг, когда в сообщении есть вопрос или задача.",
    ),
    Option(
        "memory", "Связи с памятью", "Напоминать релевантную запись из памяти, когда она уместна."
    ),
    Option(
        "task",
        "Задачи и планы",
        "Предлагать шаг без внешних действий. Категория пока отключена в runtime.",
    ),
)

MEMORY_CATEGORY_OPTIONS: tuple[Option, ...] = (
    Option("important_events", "Важные события и разговоры", "Эпизодическая память.", "episodic"),
    Option("interests", "Твои интересы и увлечения", "Семантические факты.", "semantic"),
    Option("preferences", "Твои предпочтения", "Семантические факты.", "semantic"),
    Option(
        "projects",
        "Твои проекты и рабочий процесс",
        "Семантические и процедурные сведения.",
        "semantic",
    ),
    Option("tasks", "Незавершённые задачи и планы", "Проспективная память.", "prospective"),
    Option("decisions", "Принятые решения и договорённости", "Факты и договорённости.", "semantic"),
    Option(
        "discussion_details",
        "Важные подробности предыдущих обсуждений",
        "Эпизодические и семантические записи.",
        "episodic",
    ),
)

MEMORY_CAPTURE_OPTIONS: tuple[Option, ...] = (
    Option("auto", "Да, автоматически", "Запоминать полезную информацию из разговоров."),
    Option(
        "auto_confirm_important",
        "Да, но особенно важные сведения требуют подтверждения",
        "Обычные факты — автоматически, важное — только после твоего решения.",
    ),
    Option("on_request", "Только по моей просьбе", "Запоминать, когда я прямо попрошу."),
    Option("undecided", "Пока не уверен(а)", "Оставить текущее поведение без изменений."),
)

BOUNDARY_TO_CAPABILITY: dict[str, str] = {
    "local_read": "local_file_read",
    "system_safe_actions": "system_operations",
    "apps_open": "app_interaction",
    "apps_control": "app_interaction",
    "preapproved_tasks": "preapproved_task_execution",
    "info_analyze": "info_analysis",
    "info_propose": "plan_drafting",
    "local_propose": "file_change_proposals",
    "system_propose_commands": "command_suggestions",
}

BOUNDARY_OPTIONS: tuple[Option, ...] = (
    Option(
        "info_analyze",
        "Самостоятельно искать и анализировать доступную информацию",
        "В рамках диалога и локальной памяти, без внешних источников.",
        "Информация",
        BOUNDARY_TO_CAPABILITY["info_analyze"],
    ),
    Option(
        "info_propose",
        "Самостоятельно готовить предложения и планы",
        "",
        "Информация",
        BOUNDARY_TO_CAPABILITY["info_propose"],
    ),
    Option(
        "local_read",
        "Читать выбранные мной файлы",
        "Пока не поддерживается: Activity Engine не реализован.",
        "Локальные ресурсы",
        BOUNDARY_TO_CAPABILITY["local_read"],
    ),
    Option(
        "local_propose",
        "Предлагать изменения",
        "",
        "Локальные ресурсы",
        BOUNDARY_TO_CAPABILITY["local_propose"],
    ),
    Option("local_confirm", "Изменять файлы только после подтверждения", "", "Локальные ресурсы"),
    Option(
        "system_propose_commands",
        "Предлагать команды",
        "",
        "Системные действия",
        BOUNDARY_TO_CAPABILITY["system_propose_commands"],
    ),
    Option(
        "system_safe_actions",
        "Выполнять безопасные разрешённые действия",
        "Пока не поддерживается: Activity Engine не реализован.",
        "Системные действия",
        BOUNDARY_TO_CAPABILITY["system_safe_actions"],
    ),
    Option(
        "system_confirm_dangerous",
        "Запрашивать подтверждение перед потенциально опасными операциями",
        "",
        "Системные действия",
    ),
    Option(
        "apps_open",
        "Открывать приложения",
        "Пока не поддерживается: Activity Engine не реализован.",
        "Взаимодействие с приложениями",
        BOUNDARY_TO_CAPABILITY["apps_open"],
    ),
    Option(
        "apps_control",
        "Управлять разрешёнными функциями приложений",
        "Пока не поддерживается: Activity Engine не реализован.",
        "Взаимодействие с приложениями",
        BOUNDARY_TO_CAPABILITY["apps_control"],
    ),
    Option(
        "apps_no_external",
        "Не выполнять внешние действия без разрешения",
        "",
        "Взаимодействие с приложениями",
    ),
    Option("reactive_only", "Только реагировать на обращения", "", "Автономность"),
    Option("plan_suggestions", "Самостоятельно планировать предложения", "", "Автономность"),
    Option(
        "preapproved_tasks",
        "Самостоятельно выполнять заранее разрешённые задачи",
        "Пока не поддерживается: нужны Activity Engine и планировщик.",
        "Автономность",
        BOUNDARY_TO_CAPABILITY["preapproved_tasks"],
    ),
)

AUTONOMY_OPTIONS: tuple[Option, ...] = (
    Option("reactive_only", "Только отвечать на обращения"),
    Option("plan_suggestions", "Предлагать планы и идеи по ходу разговора"),
    Option("preapproved_tasks", "Выполнять заранее разрешённые задачи (будущая возможность)"),
)

CAPABILITY_GROUPS: tuple[dict[str, Any], ...] = (
    {
        "id": "communication_leisure",
        "label": "Общение и досуг",
        "capabilities": ["voice_chat", "conversation_topics", "media_discussion"],
    },
    {
        "id": "work_creativity",
        "label": "Работа и творчество",
        "capabilities": [
            "coding_assistance",
            "project_work",
            "writing_and_ideas",
            "complex_problem_solving",
        ],
    },
    {
        "id": "organization",
        "label": "Организация",
        "capabilities": [
            "memory_plans",
            "task_reminders",
            "work_planning",
            "project_progress_tracking",
        ],
    },
    {
        "id": "tools_environment",
        "label": "Инструменты и окружение",
        "capabilities": ["local_file_read", "app_interaction", "tool_use", "system_operations"],
    },
    {
        "id": "visual_embodiment",
        "label": "Визуальное воплощение",
        "capabilities": ["animated_avatar", "visual_emotions", "speech_motion_sync"],
    },
)

# Допустимые значения перечислений, проверяемые Pydantic-схемами.
OPTION_IDS: dict[str, frozenset[str]] = {
    "role": frozenset(opt.id for opt in ROLE_OPTIONS),
    "trait": frozenset(opt.id for opt in TRAIT_OPTIONS),
    "communication": frozenset(opt.id for opt in COMMUNICATION_OPTIONS),
    "emotion": frozenset(opt.id for opt in EMOTION_OPTIONS),
    "initiative": frozenset(opt.id for opt in INITIATIVE_OPTIONS),
    "initiative_category": frozenset(opt.id for opt in INITIATIVE_CATEGORY_OPTIONS),
    "memory_category": frozenset(opt.id for opt in MEMORY_CATEGORY_OPTIONS),
    "memory_capture": frozenset(opt.id for opt in MEMORY_CAPTURE_OPTIONS),
    "boundary": frozenset(opt.id for opt in BOUNDARY_OPTIONS),
    "autonomy": frozenset(opt.id for opt in AUTONOMY_OPTIONS),
    "capability": frozenset(CAPABILITIES_BY_ID),
    "question_frequency": frozenset({"fewer", "balanced", "more"}),
    "emoji": frozenset({"never", "rarely", "often"}),
    "structure": frozenset({"structured", "freeform", "mixed"}),
    "explanations": frozenset({"more", "balanced", "just_answer"}),
    "long_messages": frozenset({"fine", "prefer_short", "depends"}),
    "voice_visual_importance": frozenset({"not_important", "somewhat", "important"}),
}


def _options(options: tuple[Option, ...]) -> list[dict[str, Any]]:
    return [opt.as_dict() for opt in options]


def catalog_view() -> dict[str, Any]:
    """Все варианты ответов и реестр возможностей для frontend."""
    return {
        "roles": _options(ROLE_OPTIONS),
        "traits": _options(TRAIT_OPTIONS),
        "communication_styles": _options(COMMUNICATION_OPTIONS),
        "emotion_styles": _options(EMOTION_OPTIONS),
        "initiative_levels": _options(INITIATIVE_OPTIONS),
        "initiative_categories": _options(INITIATIVE_CATEGORY_OPTIONS),
        "memory_categories": _options(MEMORY_CATEGORY_OPTIONS),
        "memory_capture_modes": _options(MEMORY_CAPTURE_OPTIONS),
        "boundary_options": _options(BOUNDARY_OPTIONS),
        "autonomy_options": _options(AUTONOMY_OPTIONS),
        "capability_groups": list(CAPABILITY_GROUPS),
        "capabilities": capability_views(),
        "preferences": {
            "question_frequency": list(sorted(OPTION_IDS["question_frequency"])),
            "emoji": list(sorted(OPTION_IDS["emoji"])),
            "structure": list(sorted(OPTION_IDS["structure"])),
            "explanations": list(sorted(OPTION_IDS["explanations"])),
            "long_messages": list(sorted(OPTION_IDS["long_messages"])),
            "voice_visual_importance": list(sorted(OPTION_IDS["voice_visual_importance"])),
        },
    }


ROLE_LABELS: dict[str, str] = {opt.id: opt.label for opt in ROLE_OPTIONS}
TRAIT_LABELS: dict[str, str] = {opt.id: opt.label for opt in TRAIT_OPTIONS}
COMMUNICATION_LABELS: dict[str, str] = {opt.id: opt.label for opt in COMMUNICATION_OPTIONS}
EMOTION_LABELS: dict[str, str] = {opt.id: opt.label for opt in EMOTION_OPTIONS}
INITIATIVE_LABELS: dict[str, str] = {opt.id: opt.label for opt in INITIATIVE_OPTIONS}
MEMORY_CATEGORY_LABELS: dict[str, str] = {opt.id: opt.label for opt in MEMORY_CATEGORY_OPTIONS}
MEMORY_CAPTURE_LABELS: dict[str, str] = {opt.id: opt.label for opt in MEMORY_CAPTURE_OPTIONS}
BOUNDARY_LABELS: dict[str, str] = {opt.id: opt.label for opt in BOUNDARY_OPTIONS}
AUTONOMY_LABELS: dict[str, str] = {opt.id: opt.label for opt in AUTONOMY_OPTIONS}
