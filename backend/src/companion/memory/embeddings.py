"""EmbeddingProvider: локальные embeddings через Ollama /api/embed.

Отдельный интерфейс: LLMProvider отвечает за генерацию текста, а не за вектора.
Отсутствие модели или Ollama не ломает память — поиск продолжается через FTS5.

Ошибки разделены на временные (стоит повторить задачу) и постоянные
(модель отсутствует или ответ некорректен — повтор бесполезен).
"""

import logging
import math
from typing import Protocol

import httpx

from companion.core.config import Settings

logger = logging.getLogger(__name__)


class EmbeddingError(RuntimeError):
    """Базовая ошибка получения embedding."""


class EmbeddingTemporaryError(EmbeddingError):
    """Ollama временно недоступна: задача индексации должна быть повторена."""


class EmbeddingPermanentError(EmbeddingError):
    """Модель или ответ некорректны: повторные попытки не помогут."""


class EmbeddingProvider(Protocol):
    model: str
    dimension: int

    async def embed(self, texts: list[str]) -> list[list[float]]: ...


class OllamaEmbeddingProvider:
    def __init__(self, settings: Settings, client: httpx.AsyncClient | None = None) -> None:
        self.model = settings.memory_embedding_model.strip()
        self.dimension = settings.memory_embedding_dimension
        self._timeout = settings.memory_embedding_timeout
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            base_url=settings.ollama_base_url, timeout=self._timeout
        )

    @property
    def enabled(self) -> bool:
        return bool(self.model)

    async def embed(self, texts: list[str]) -> list[list[float]]:
        if not self.enabled or not texts:
            return []
        try:
            response = await self._client.post(
                "/api/embed",
                json={"model": self.model, "input": [text[:8000] for text in texts]},
                timeout=self._timeout,
            )
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            raise EmbeddingTemporaryError(f"Ollama недоступна: {type(exc).__name__}") from exc
        except httpx.HTTPError as exc:
            raise EmbeddingTemporaryError(f"Ошибка HTTP-запроса к Ollama: {exc}") from exc

        if response.status_code == 404:
            raise EmbeddingPermanentError(f"Embedding-модель '{self.model}' не установлена")
        if response.status_code == 429 or response.status_code >= 500:
            raise EmbeddingTemporaryError(f"Ollama вернула {response.status_code}")
        if response.status_code >= 400:
            raise EmbeddingPermanentError(f"Ollama вернула {response.status_code}")

        try:
            data = response.json()
        except (ValueError, TypeError) as exc:
            raise EmbeddingPermanentError("Ollama вернула некорректный JSON") from exc
        vectors = data.get("embeddings") if isinstance(data, dict) else None
        if not isinstance(vectors, list):
            raise EmbeddingPermanentError("В ответе Ollama нет поля 'embeddings'")
        result = [vector for vector in vectors if isinstance(vector, list)]
        if len(result) != len(texts):
            raise EmbeddingPermanentError(
                f"Ollama вернула {len(result)} векторов вместо {len(texts)}"
            )
        for vector in result:
            if len(vector) != self.dimension:
                raise EmbeddingPermanentError(
                    f"Размерность embedding {len(vector)} не совпадает с {self.dimension}"
                )
            if not all(
                isinstance(value, (int, float)) and math.isfinite(value) for value in vector
            ):
                raise EmbeddingPermanentError("Embedding содержит нечисловые значения")
        return result

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
