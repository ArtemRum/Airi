"""Исходящие WebSocket-события чата."""

import uuid
from typing import Annotated, Literal

from pydantic import BaseModel, Field


class ChatStartedPayload(BaseModel):
    user_message_id: uuid.UUID
    assistant_message_id: uuid.UUID


class ChatStarted(BaseModel):
    type: Literal["chat.started"] = "chat.started"
    request_id: uuid.UUID
    payload: ChatStartedPayload


class ChatDeltaPayload(BaseModel):
    content: str


class ChatDelta(BaseModel):
    type: Literal["chat.delta"] = "chat.delta"
    request_id: uuid.UUID
    payload: ChatDeltaPayload


class ChatCompletedPayload(BaseModel):
    message_id: uuid.UUID
    content: str


class ChatCompleted(BaseModel):
    type: Literal["chat.completed"] = "chat.completed"
    request_id: uuid.UUID
    payload: ChatCompletedPayload


class ChatErrorPayload(BaseModel):
    code: str
    message: str


class ChatError(BaseModel):
    type: Literal["chat.error"] = "chat.error"
    request_id: uuid.UUID
    payload: ChatErrorPayload


class VoiceSegmentStartedPayload(BaseModel):
    segment_id: str
    text: str


class VoiceSegmentStarted(BaseModel):
    type: Literal["voice.segment.started"] = "voice.segment.started"
    request_id: uuid.UUID
    payload: VoiceSegmentStartedPayload


class VoiceAudioChunkPayload(BaseModel):
    segment_id: str
    chunk_index: int
    sample_format: str
    sample_rate: int
    channels: int


class VoiceAudioChunkMeta(BaseModel):
    type: Literal["voice.audio_chunk"] = "voice.audio_chunk"
    request_id: uuid.UUID
    payload: VoiceAudioChunkPayload


class VoiceSegmentEndPayload(BaseModel):
    segment_id: str
    chunk_count: int


class VoiceSegmentEnd(BaseModel):
    type: Literal["voice.segment.end"] = "voice.segment.end"
    request_id: uuid.UUID
    payload: VoiceSegmentEndPayload


class VoicePlaybackFinishedPayload(BaseModel):
    message_id: uuid.UUID
    spoken_text: str
    status: Literal["completed"] = "completed"


class VoicePlaybackFinished(BaseModel):
    type: Literal["voice.playback.finished"] = "voice.playback.finished"
    request_id: uuid.UUID
    payload: VoicePlaybackFinishedPayload


class ChatInterruptedPayload(BaseModel):
    message_id: uuid.UUID
    spoken_text: str
    status: Literal["interrupted"] = "interrupted"


class ChatInterrupted(BaseModel):
    type: Literal["chat.interrupted"] = "chat.interrupted"
    request_id: uuid.UUID
    payload: ChatInterruptedPayload


class VoiceUnavailablePayload(BaseModel):
    code: str
    message: str


class VoiceUnavailable(BaseModel):
    type: Literal["voice.unavailable"] = "voice.unavailable"
    request_id: uuid.UUID
    payload: VoiceUnavailablePayload


class ChatInterruptRequest(BaseModel):
    type: Literal["chat.interrupt"] = "chat.interrupt"
    request_id: uuid.UUID


class PlaybackAckPayload(BaseModel):
    segment_id: str


class PlaybackAckRequest(BaseModel):
    type: Literal["voice.playback.ack"] = "voice.playback.ack"
    request_id: uuid.UUID
    payload: PlaybackAckPayload


ChatEvent = Annotated[
    ChatStarted
    | ChatDelta
    | ChatCompleted
    | ChatError
    | VoiceSegmentStarted
    | VoiceAudioChunkMeta
    | VoiceSegmentEnd
    | VoicePlaybackFinished
    | ChatInterrupted
    | VoiceUnavailable,
    Field(discriminator="type"),
]
