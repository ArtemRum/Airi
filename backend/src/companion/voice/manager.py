"""Жизненный цикл голосовых провайдеров: создаются один раз на процесс."""

from companion.core.config import Settings
from companion.voice.config import VoiceConfig
from companion.voice.errors import VoiceError
from companion.voice.providers.piper_tts import PiperTTS
from companion.voice.providers.sherpa_stt import SherpaOnnxSTT
from companion.voice.providers.stt_protocol import STTProvider
from companion.voice.providers.tts_protocol import TTSProvider


class VoiceManager:
    def __init__(self, settings: Settings) -> None:
        self.config = VoiceConfig.from_settings(settings)
        self.stt: STTProvider | None = None
        self.tts: TTSProvider | None = None
        self.stt_error: str | None = None
        self.tts_error: str | None = None

        if not self.config.enabled:
            self.stt_error = "Голосовой режим выключен (VOICE_ENABLED=false)."
            self.tts_error = self.stt_error
            return

        try:
            self.stt = SherpaOnnxSTT(self.config)
        except VoiceError as exc:
            self.stt_error = str(exc)

        try:
            self.tts = PiperTTS(self.config)
        except VoiceError as exc:
            self.tts_error = str(exc)

    @property
    def stt_ready(self) -> bool:
        return self.stt is not None

    @property
    def tts_ready(self) -> bool:
        return self.tts is not None

    async def aclose(self) -> None:
        if self.stt is not None:
            await self.stt.aclose()
        if self.tts is not None:
            await self.tts.aclose()
        self.stt = None
        self.tts = None
