"""Интерфейс локального TTS и единый формат аудиофрагментов."""

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol


@dataclass(frozen=True)
class AudioChunk:
    data: bytes
    sample_rate: int
    channels: int = 1
    sample_format: str = "pcm_s16le"
    metadata: dict[str, object] = field(default_factory=dict)


class TTSProvider(Protocol):
    async def synthesize(
        self,
        text: str,
        settings: dict[str, object],
    ) -> AsyncIterator[AudioChunk]: ...

    async def health_check(self) -> bool: ...

    async def aclose(self) -> None: ...
