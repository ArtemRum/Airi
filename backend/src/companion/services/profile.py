"""Профиль Airi: хранение личности и построение системного промпта."""

from collections.abc import Awaitable, Callable

from companion.core.config import Settings
from companion.db.models import utcnow
from companion.db.repositories import ProfileRepository
from companion.db.session import Database
from companion.schemas.profile import ProfileRead, ProfileUpdate
from companion.voice.services.emotion import SYSTEM_EMOTION_INSTRUCTION

DEFAULT_NAME = "Airi"

DEFAULT_PERSONA = (
    "Ты — Airi, дружелюбный и любознательный ИИ-компаньон. Общайся естественно и "
    "непринуждённо, будь внимательной к собеседнику, проявляй искренний интерес к его "
    "идеям. Используй лёгкий юмор, когда он уместен. Не соглашайся автоматически: имей "
    "собственную аргументированную позицию и спокойно указывай на ошибки. Будь честной, "
    "не выдумывай факты и признавай неопределённость. В обычном общении будь живой и "
    "естественной, а в технических вопросах — точной и последовательной."
)

DEFAULT_VOICE_DESCRIPTION = (
    "Молодой женский голос с лёгким, чистым и немного высоким тембром. Тёплая, "
    "дружелюбная и выразительная манера речи. Естественное русское произношение, мягкая "
    "интонация, умеренная эмоциональная выразительность. Голос вдохновлён эстетикой "
    "аниме, но не должен звучать чрезмерно детским или карикатурным."
)


class ProfileService:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        *,
        on_updated: Callable[[], Awaitable[None]] | None = None,
    ) -> None:
        self._repository = ProfileRepository(db)
        self._settings = settings
        self._on_updated = on_updated

    async def get(self) -> ProfileRead:
        obj = await self._repository.get()
        if obj is None:
            # обратная совместимость: без профиля используется SYSTEM_PROMPT
            return ProfileRead(
                name=DEFAULT_NAME,
                persona=self._settings.system_prompt,
                preferences="",
                voice_description=DEFAULT_VOICE_DESCRIPTION,
                onboarding_completed=False,
                updated_at=utcnow(),
            )
        return ProfileRead.model_validate(obj)

    async def update(self, payload: ProfileUpdate) -> ProfileRead:
        obj = await self._repository.save(payload.model_dump())
        if self._on_updated is not None:
            await self._on_updated()
        return ProfileRead.model_validate(obj)

    async def system_prompt(self) -> str:
        profile = await self.get()
        persona = profile.persona or self._settings.system_prompt
        parts = [persona]
        if profile.preferences.strip():
            parts.append(f"Предпочтения общения: {profile.preferences.strip()}")
        # Теги имеют единый формат независимо от прохождения onboarding; парсер
        # удаляет их из текста и переносит метаданные только в голосовой pipeline.
        parts.append(SYSTEM_EMOTION_INSTRUCTION)
        return "\n\n".join(parts)
