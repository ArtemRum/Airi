"""Интерфейс локального STT."""

from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class TranscriptionResult:
    text: str
    language: str
    duration_ms: int
    processing_time_ms: int


class STTProvider(Protocol):
    async def transcribe(self, audio: bytes, sample_rate: int) -> TranscriptionResult: ...

    async def health_check(self) -> bool: ...

    async def aclose(self) -> None: ...
