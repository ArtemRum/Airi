"""Планировщик речевого поведения для одного ответа Airi."""

from companion.voice.config import VoiceConfig
from companion.voice.speech.library import FillerLibrary
from companion.voice.speech.metrics import SpeechMetrics
from companion.voice.speech.models import PauseKind, SegmentSpeech, plan_speech


class SpeechBehavior:
    """Планировщик манеры речи и выбора одного заполнителя на долгую паузу."""

    def __init__(
        self,
        config: VoiceConfig,
        library: FillerLibrary,
        metrics: SpeechMetrics,
    ) -> None:
        self._config = config
        self._library = library
        self._metrics = metrics

    @property
    def enabled(self) -> bool:
        return self._config.speech_behavior_enabled

    @property
    def library(self) -> FillerLibrary:
        return self._library

    @property
    def metrics(self) -> SpeechMetrics:
        return self._metrics

    def plan(
        self,
        *,
        emotion: str = "neutral",
        delivery: object = None,
        pause_kind: object = None,
        pause_after_ms: object = None,
    ) -> SegmentSpeech:
        if not self.enabled:
            return SegmentSpeech()
        return plan_speech(
            emotion=emotion,
            delivery=delivery,
            pause_kind=pause_kind,
            pause_after_ms=pause_after_ms,
        )

    def filler_kind(self, speech: SegmentSpeech) -> PauseKind:
        """Выбирает подходящую запись; при обычной интонации использует thinking fallback."""
        preferred = speech.filler_after
        if preferred != "none" and self._library.available(preferred):
            return preferred
        # Долгое ожидание следующей фразы — само по себе повод заполнить тишину.
        # Это особенно важно для neutral/normal, у которых нет семантической паузы.
        for fallback in ("thinking", "hesitation"):
            if self._library.available(fallback):
                return fallback  # type: ignore[return-value]
        return "none"

    def can_fill(
        self,
        speech: SegmentSpeech,
        *,
        fillers_sent: int = 0,
        segments_since_filler: int | None = None,
    ) -> bool:
        """Можно ли добавить filler с учётом лимитов ответа и паузы между вставками."""
        if not self.enabled or not self._config.speech_fillers_enabled:
            return False
        if fillers_sent >= self._config.speech_max_fillers_per_response:
            return False
        if (
            segments_since_filler is not None
            and segments_since_filler < self._config.speech_min_segments_between_fillers
        ):
            return False
        return self.filler_kind(speech) != "none"

    def note_filler(self) -> None:
        self._metrics.counters.fillers_played += 1

    def note_skip(self) -> None:
        self._metrics.counters.fillers_skipped += 1

    def note_wait(self) -> None:
        self._metrics.counters.tts_waits += 1
