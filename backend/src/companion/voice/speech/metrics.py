"""Диагностика Speech Behavior: счётчики и тайминги последнего ответа."""

import time
from dataclasses import asdict, dataclass, field


@dataclass
class SpeechCounters:
    responses: int = 0
    segments: int = 0
    failed_segments: int = 0
    cancelled_segments: int = 0
    fillers_played: int = 0
    fillers_skipped: int = 0
    tts_waits: int = 0
    interruptions: int = 0
    queue_errors: int = 0


@dataclass
class SpeechTimings:
    first_text_segment_s: float | None = None
    segments: list[dict[str, object]] = field(default_factory=list)


class SpeechMetrics:
    def __init__(self, enabled: bool = True) -> None:
        self.enabled = enabled
        self.counters = SpeechCounters()
        self.last: dict[str, object] = {}
        self._operation_start: float | None = None
        self._timings = SpeechTimings()

    def reset_operation(self) -> None:
        if not self.enabled:
            return
        self._operation_start = time.perf_counter()
        self._timings = SpeechTimings()

    def first_segment(self) -> None:
        if not self.enabled or self._operation_start is None:
            return
        if self._timings.first_text_segment_s is None:
            self._timings.first_text_segment_s = round(
                time.perf_counter() - self._operation_start, 3
            )

    def segment(self, segment_id: str, event: str) -> None:
        if not self.enabled or self._operation_start is None:
            return
        entry = next(
            (item for item in self._timings.segments if item["segment_id"] == segment_id),
            None,
        )
        if entry is None:
            entry = {"segment_id": segment_id}
            self._timings.segments.append(entry)
        entry[event] = round(time.perf_counter() - self._operation_start, 3)

    def finish_operation(self, *, interrupted: bool) -> None:
        if not self.enabled or self._operation_start is None:
            return
        self.counters.responses += 1
        if interrupted:
            self.counters.interruptions += 1
        self.last = {
            **asdict(self._timings),
            "interrupted": interrupted,
            "total_s": round(time.perf_counter() - self._operation_start, 3),
        }
        self._operation_start = None

    def get(self) -> dict[str, object]:
        return {
            "enabled": self.enabled,
            "counters": asdict(self.counters),
            "last": self.last,
        }
