"""Подменяемый провайдер LLM для тестов (без реальной Ollama)."""

from collections.abc import AsyncIterator
from typing import Any


def _pcm16(label: str) -> bytes:
    """PCM16 всегда чётной длины."""
    data = label.encode()
    return data + b"\0" * (len(data) % 2)


class FakeSTT:
    def __init__(self, text: str = "Привет, как дела?", error: Exception | None = None) -> None:
        self.text = text
        self.error = error
        self.closed = False
        self.calls: list[tuple[bytes, int]] = []

    async def transcribe(self, audio: bytes, sample_rate: int):
        from companion.voice.providers.stt_protocol import TranscriptionResult

        self.calls.append((audio, sample_rate))
        if self.error is not None:
            raise self.error
        return TranscriptionResult(
            text=self.text,
            language="ru",
            duration_ms=1000,
            processing_time_ms=5,
        )

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        self.closed = True


class FakeTTS:
    def __init__(
        self,
        *,
        chunks_per_segment: int = 2,
        error: Exception | None = None,
        sample_rate: int = 22050,
    ) -> None:
        self.chunks_per_segment = chunks_per_segment
        self.error = error
        self.sample_rate = sample_rate
        self.closed = False
        self.calls: list[str] = []

    async def synthesize(self, text: str, settings: dict):
        from companion.voice.providers.tts_protocol import AudioChunk

        self.calls.append(text)
        if self.error is not None:
            raise self.error
        for index in range(self.chunks_per_segment):
            yield AudioChunk(
                data=_pcm16(f"{index}:{text[:4]}"),
                sample_rate=self.sample_rate,
            )

    async def health_check(self) -> bool:
        return True

    async def aclose(self) -> None:
        self.closed = True


class FakeProvider:
    def __init__(
        self,
        *,
        tokens: list[str] | None = None,
        error: Exception | None = None,
        available: bool = True,
        models: list[dict[str, Any]] | None = None,
    ) -> None:
        self.tokens = tokens if tokens is not None else ["Привет", ", ", "мир!"]
        self.error = error
        self.available = available
        self.models = models if models is not None else [
            {"name": "fake-model:latest", "size": 1000, "modified_at": None}
        ]
        self.calls: list[dict[str, Any]] = []

    async def list_models(self) -> list[dict[str, Any]]:
        return self.models

    async def health_check(self) -> bool:
        return self.available

    async def stream_chat(
        self,
        messages: list[dict[str, str]],
        model: str,
    ) -> AsyncIterator[str]:
        self.calls.append({"messages": messages, "model": model})
        if self.error is not None:
            raise self.error
        for token in self.tokens:
            yield token

    async def aclose(self) -> None:
        pass
