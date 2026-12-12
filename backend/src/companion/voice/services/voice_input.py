"""Приём аудио: валидация WAV и вызов STT."""

from companion.voice.audio.wav import decode_wav
from companion.voice.config import VoiceConfig
from companion.voice.errors import EmptyTranscriptionError
from companion.voice.providers.stt_protocol import STTProvider, TranscriptionResult


class VoiceInputService:
    def __init__(self, config: VoiceConfig, stt: STTProvider) -> None:
        self._config = config
        self._stt = stt

    async def transcribe_upload(self, data: bytes) -> TranscriptionResult:
        decoded = decode_wav(
            data,
            max_bytes=self._config.max_upload_bytes,
            max_seconds=self._config.max_recording_seconds,
        )
        result = await self._stt.transcribe(decoded.samples.tobytes(), decoded.sample_rate)
        if not result.text.strip():
            raise EmptyTranscriptionError("Речь не распознана. Попробуйте ещё раз.")
        return result
