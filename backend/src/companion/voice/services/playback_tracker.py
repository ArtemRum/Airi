"""Учёт фактически воспроизведённых (подтверждённых) сегментов."""

import uuid
from dataclasses import dataclass


@dataclass
class VoiceSegment:
    id: str
    text: str
    acknowledged: bool = False


class PlaybackTracker:
    def __init__(self) -> None:
        self._segments: list[VoiceSegment] = []

    def add(self, text: str, segment_id: str | None = None) -> VoiceSegment:
        segment = VoiceSegment(id=segment_id or str(uuid.uuid4()), text=text)
        self._segments.append(segment)
        return segment

    def get(self, segment_id: str) -> VoiceSegment | None:
        return next((item for item in self._segments if item.id == segment_id), None)

    def acknowledge(self, segment_id: str) -> bool:
        segment = self.get(segment_id)
        if segment is None or segment.acknowledged:
            return False
        segment.acknowledged = True
        return True

    @property
    def segments(self) -> list[VoiceSegment]:
        return list(self._segments)

    @property
    def spoken_text(self) -> str:
        return " ".join(item.text for item in self._segments if item.acknowledged)

    @property
    def all_acknowledged(self) -> bool:
        return bool(self._segments) and all(item.acknowledged for item in self._segments)
