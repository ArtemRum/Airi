"""Реестр возможностей Airi.

Единственный источник истины о том, что реализовано, что в разработке
и что пока не поддерживается. Wizard не активирует возможности сам:
выбор пользователя сохраняется как `desired_capabilities`.
"""

from dataclasses import dataclass
from typing import Any, Literal

CapabilityStatus = Literal["available", "in_development", "unsupported"]

STATUS_LABELS: dict[CapabilityStatus, str] = {
    "available": "Доступно сейчас",
    "in_development": "В разработке",
    "unsupported": "Пока не поддерживается",
}


@dataclass(frozen=True)
class Capability:
    id: str
    name: str
    description: str
    status: CapabilityStatus
    related_components: tuple[str, ...]
    availability: str
    requirements: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "description": self.description,
            "status": self.status,
            "status_label": STATUS_LABELS[self.status],
            "related_components": list(self.related_components),
            "availability": self.availability,
            "requirements": list(self.requirements),
        }


CAPABILITIES: tuple[Capability, ...] = (
    # --- Общение и досуг ---
    Capability(
        id="voice_chat",
        name="Общаться голосом",
        description="Голосовой ввод (STT) и потоковый ответ (TTS) через тот же ChatService.",
        status="available",
        related_components=("VoiceManager", "ChatService", "SpeechBehavior"),
        availability="При настроенных локальных моделях STT и TTS; текстовый чат работает без них.",
        requirements=("STT_MODEL_DIR", "TTS_PROVIDER / QWEN_TTS_SERVICE_URL"),
    ),
    Capability(
        id="conversation_topics",
        name="Поддерживать интересные темы",
        description="Свободный разговор и развитие тем в рамках текущего разговора.",
        status="available",
        related_components=("ChatService", "LLMProvider", "PersonaEngine"),
        availability="Требуется локальная модель Ollama.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    Capability(
        id="media_discussion",
        name="Обсуждать фильмы, музыку, книги и игры",
        description="Обсуждение культурных тем в диалоге с учётом памяти о предпочтениях.",
        status="available",
        related_components=("ChatService", "MemoryEngine"),
        availability="Требуется локальная модель Ollama.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    # --- Работа и творчество ---
    Capability(
        id="coding_assistance",
        name="Помогать программировать",
        description="Объяснения, идеи и код в ответе; без доступа к файлам и выполнению команд.",
        status="available",
        related_components=("ChatService", "LLMProvider"),
        availability="Только как текстовые/голосовые ответы, без инструментов.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    Capability(
        id="project_work",
        name="Работать с проектами",
        description="Обсуждение архитектуры, планов и решений в диалоге.",
        status="available",
        related_components=("ChatService", "MemoryEngine"),
        availability="В рамках диалога и сохранённых воспоминаний.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    Capability(
        id="writing_and_ideas",
        name="Помогать писать тексты и создавать идеи",
        description="Черновики, редактирование текстов и генерация идей.",
        status="available",
        related_components=("ChatService", "LLMProvider"),
        availability="Требуется локальная модель Ollama.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    Capability(
        id="complex_problem_solving",
        name="Разбираться в сложных задачах",
        description="Пошаговый разбор задач, гипотез и компромиссов в разговоре.",
        status="available",
        related_components=("ChatService", "LLMProvider"),
        availability="Требуется локальная модель Ollama.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    # --- Организация и память ---
    Capability(
        id="memory_facts",
        name="Запоминать важные сведения",
        description=(
            "Извлечение фактов из ходов, гибридный поиск и использование в новых разговорах."
        ),
        status="available",
        related_components=("MemoryEngine", "FactExtractor", "HybridRetriever"),
        availability="При MEMORY_ENABLED=true; без embedding-модели работает FTS5.",
        requirements=("MEMORY_ENABLED",),
    ),
    Capability(
        id="memory_plans",
        name="Помнить планы и договорённости",
        description="Сохранение планов и договорённостей в памяти и их поиск по запросу.",
        status="available",
        related_components=("MemoryEngine", "ProspectiveMemory"),
        availability="Хранение и поиск работают; автоматические напоминания пока нет.",
        requirements=("MEMORY_ENABLED",),
    ),
    Capability(
        id="work_planning",
        name="Помогать планировать работу",
        description="Совместное составление планов в диалоге.",
        status="available",
        related_components=("ChatService", "LLMProvider"),
        availability="Требуется локальная модель Ollama.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    Capability(
        id="task_reminders",
        name="Напоминать о задачах",
        description="Проактивные напоминания по срокам без обращения пользователя.",
        status="in_development",
        related_components=("ProspectiveMemory", "Scheduler"),
        availability=(
            "Prospective Memory хранит сроки и состояния, "
            "но планировщик уведомлений не реализован."
        ),
        requirements=("Scheduler",),
    ),
    Capability(
        id="project_progress_tracking",
        name="Отслеживать прогресс проектов",
        description="Автоматический учёт этапов и прогресса по проектам.",
        status="in_development",
        related_components=("MemoryEngine", "Scheduler"),
        availability="Возможны ручные записи в память; отдельного трекера прогресса нет.",
        requirements=("ProjectTracker",),
    ),
    # --- Инструменты и окружение ---
    Capability(
        id="local_file_read",
        name="Работать с локальными файлами",
        description="Чтение выбранных пользователем файлов и предложение правок.",
        status="unsupported",
        related_components=("ActivityEngine",),
        availability="Airi видит только текст, который пользователь сам отправил в чат.",
        requirements=("ActivityEngine", "ExplicitFileAccess"),
    ),
    Capability(
        id="app_interaction",
        name="Взаимодействовать с приложениями",
        description="Открытие приложений и управление разрешёнными функциями.",
        status="unsupported",
        related_components=("ActivityEngine",),
        availability="Внешние действия не выполняются; может обсуждать шаги в тексте.",
        requirements=("ActivityEngine", "PermissionModel"),
    ),
    Capability(
        id="tool_use",
        name="Использовать доступные инструменты",
        description="Вызов локальных инструментов и навыков с подтверждением.",
        status="unsupported",
        related_components=("SkillsEngine",),
        availability="Skills Engine не реализован.",
        requirements=("SkillsEngine",),
    ),
    Capability(
        id="system_operations",
        name="Выполнять разрешённые системные операции",
        description="Выполнение безопасных команд на компьютере пользователя.",
        status="unsupported",
        related_components=("ActivityEngine",),
        availability="Команды и их последствия не выполняются.",
        requirements=("ActivityEngine", "PermissionModel"),
    ),
    # --- Визуальное воплощение ---
    Capability(
        id="animated_avatar",
        name="Иметь анимированный аватар",
        description="Визуальное воплощение Airi с анимацией.",
        status="unsupported",
        related_components=("AvatarEngine",),
        availability="Avatar Engine не реализован; интерфейс оставляет место для аватара.",
        requirements=("AvatarEngine",),
    ),
    Capability(
        id="visual_emotions",
        name="Выражать эмоции визуально",
        description="Мимика и эмоциональные состояния аватара.",
        status="unsupported",
        related_components=("AvatarEngine", "TurnExpression"),
        availability="TurnExpression формируется, но контроллера аватара нет.",
        requirements=("AvatarEngine",),
    ),
    Capability(
        id="speech_motion_sync",
        name="Синхронизировать речь и движения",
        description="Синхронизация губ и движений с аудиосегментами.",
        status="unsupported",
        related_components=("AvatarEngine", "AudioPlayer"),
        availability="Lip-sync не реализован.",
        requirements=("AvatarEngine", "LipSync"),
    ),
    # --- Инициатива и автономность ---
    Capability(
        id="initiative_suggestions",
        name="Предлагать темы и идеи в разговоре",
        description="Необязательный <initiative_hint> внутри активного хода с cooldown и лимитами.",
        status="available",
        related_components=("PersonaEngine", "InitiativePolicy"),
        availability=(
            "Только во время активного разговора, "
            "без самостоятельных сообщений и внешних действий."
        ),
        requirements=(),
    ),
    Capability(
        id="autonomous_messages",
        name="Самостоятельно писать первой",
        description="Инициативные сообщения без входа пользователя.",
        status="in_development",
        related_components=("Scheduler", "InitiativePolicy"),
        availability="Планировщик не реализован; инициатива работает только в ответ на сообщение.",
        requirements=("Scheduler",),
    ),
    Capability(
        id="info_analysis",
        name="Анализировать доступную информацию",
        description="Анализ текста разговора и релевантных воспоминаний.",
        status="available",
        related_components=("ChatService", "MemoryEngine"),
        availability="Без доступа к интернету и внешним базам.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    Capability(
        id="plan_drafting",
        name="Готовить предложения и планы",
        description="Черновики планов и вариантов действий в ответе.",
        status="available",
        related_components=("ChatService", "LLMProvider"),
        availability="Только как предложение пользователю, без выполнения.",
        requirements=("OLLAMA_BASE_URL",),
    ),
    Capability(
        id="file_change_proposals",
        name="Предлагать изменения файлов",
        description=(
            "Текстовые предложения правок на основе присланного пользователем кода или текста."
        ),
        status="available",
        related_components=("ChatService",),
        availability="Предложение в чате, без записи на диск.",
        requirements=(),
    ),
    Capability(
        id="command_suggestions",
        name="Предлагать команды",
        description="Текстовые подсказки команд с пояснениями.",
        status="available",
        related_components=("ChatService",),
        availability="Команда не выполняется.",
        requirements=(),
    ),
    Capability(
        id="preapproved_task_execution",
        name="Самостоятельно выполнять заранее разрешённые задачи",
        description="Автономное выполнение задач по заранее данному разрешению.",
        status="unsupported",
        related_components=("ActivityEngine", "Scheduler", "PermissionModel"),
        availability=(
            "Опрос сохраняет пожелание, но не выдаёт разрешений; "
            "Activity Engine не реализован."
        ),
        requirements=("ActivityEngine", "PermissionModel"),
    ),
)

CAPABILITIES_BY_ID: dict[str, Capability] = {item.id: item for item in CAPABILITIES}


def capability_views() -> list[dict[str, Any]]:
    return [item.as_dict() for item in CAPABILITIES]


def capability_statuses(ids: list[str]) -> dict[str, CapabilityStatus]:
    return {
        cap_id: CAPABILITIES_BY_ID[cap_id].status for cap_id in ids if cap_id in CAPABILITIES_BY_ID
    }
