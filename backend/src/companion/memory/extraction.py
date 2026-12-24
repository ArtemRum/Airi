"""Извлечение значимых сведений из завершённого хода через существующий LLMProvider.

Результат LLM всегда проходит строгую валидацию. При любой ошибке возвращается
пустой результат: выдуманные воспоминания никогда не попадают в БД.
"""

import json
import logging
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from companion.llm.protocol import LLMProvider

logger = logging.getLogger(__name__)

FactCategory = Literal[
    "episodic", "semantic", "procedural", "prospective", "working", "core_suggestion"
]

EXPLICIT_PATTERNS = (
    ("remember", re.compile(r"\b(запомни|не забывай|запомнить|remember)\b", re.I)),
    ("forget", re.compile(r"\b(забудь|удали из памяти|забыть|forget)\b", re.I)),
    ("correct", re.compile(r"\b(исправь|неверно|на самом деле|я имел в виду|correct)\b", re.I)),
    ("negative", re.compile(r"\b(я больше не|я перестал|больше не буду)\b", re.I)),
)

SYSTEM_PROMPT = """Ты — модуль извлечения памяти локального ассистента Airi.
Проанализируй завершённый разговор и верни ТОЛЬКО валидный JSON без пояснений.

Правила:
- Извлекай только то, что явно сказано пользователем или подтверждено ходом разговора.
- Не выдумывай факты, не делай выводов из гипотетических сценариев иQuestions.
- Различай постоянные характеристики (semantic) и временное состояние (working).
- Не делай устойчивого вывода по одной случайной реплике: для неподтверждённого
  факта ставь confidence <= 0.6 и status="candidate".
- Отрицания и исправления пользователя имеют приоритет над прежними сведениями.
- Для важных сведений о пользователе, которые могут изменить Core Memory, используй
  category="core_suggestion" — они требуют подтверждения пользователя.
- Для будущих намерений используй category="prospective" и укажи due_at (ISO) если есть срок.
- Не извлекай пароли, токены, API-ключи и другую чувствительную информацию.
- Не более 10 фактов. Каждый факт — краткое самостоятельное утверждение.

Формат JSON:
{"facts": [{"category": "...", "content": "...", "title": "...", "confidence": 0.0,
"importance": 0.0, "entities": ["..."], "due_at": null, "status": "active",
"source_excerpt": "..."}], "summary": "краткое резюме хода"}

Допустимые category: episodic, semantic, procedural, prospective, working, core_suggestion.
Допустимые status: active, candidate."""


class ExtractedFact(BaseModel):
    model_config = ConfigDict(extra="forbid")

    category: FactCategory
    content: str = Field(min_length=3, max_length=2000)
    title: str | None = Field(default=None, max_length=200)
    confidence: float = Field(default=0.6, ge=0.0, le=1.0)
    importance: float = Field(default=0.5, ge=0.0, le=1.0)
    entities: list[str] = Field(default_factory=list, max_length=12)
    due_at: str | None = Field(default=None, max_length=40)
    status: Literal["active", "candidate"] = "candidate"
    source_excerpt: str | None = Field(default=None, max_length=1000)


class ExtractionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    facts: list[ExtractedFact] = Field(default_factory=list, max_length=10)
    summary: str | None = Field(default=None, max_length=2000)


class FactExtractor:
    def __init__(self, provider: LLMProvider) -> None:
        self._provider = provider

    @staticmethod
    def detect_explicit(text: str) -> str | None:
        for action, pattern in EXPLICIT_PATTERNS:
            if pattern.search(text):
                return action
        return None

    async def extract(
        self,
        *,
        user_content: str,
        assistant_content: str,
        model: str,
        explicit_action: str | None = None,
    ) -> ExtractionPayload:
        prompt = (
            f"Ход разговора.\nПользователь: {user_content[:4000]}\n"
            f"Airi: {assistant_content[:4000]}"
        )
        if explicit_action:
            prompt += (
                f"\nОбнаружена явная инструкция пользователя: {explicit_action}. "
                "Она имеет приоритет и должна быть отражена в фактах."
            )
        messages = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ]
        try:
            chunks: list[str] = []
            async for token in self._provider.stream_chat(messages, model):
                chunks.append(token)
            raw = "".join(chunks).strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw)
            start, end = raw.find("{"), raw.rfind("}")
            if start < 0 or end <= start:
                logger.warning("Извлечение вернуло не JSON, пропускаем ход")
                return ExtractionPayload()
            data: Any = json.loads(raw[start : end + 1])
            payload = ExtractionPayload.model_validate(data)
            # Пароли и ключи не сохраняем даже если модель их вернула.
            return ExtractionPayload(
                summary=payload.summary,
                facts=[fact for fact in payload.facts if not self._looks_secret(fact)],
            )
        except Exception:
            logger.warning("Ошибка извлечения памяти, ход пропущен", exc_info=True)
            return ExtractionPayload()

    @staticmethod
    def _looks_secret(fact: ExtractedFact) -> bool:
        text = f"{fact.title or ''} {fact.content}".lower()
        return any(
            marker in text
            for marker in ("api_key", "api key", "токен", "пароль", "password", "secret")
        )
