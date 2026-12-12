"""Асинхронный конвейер TTS: сегменты -> аудиофрагменты -> WebSocket."""

import asyncio
import uuid
from collections.abc import Awaitable, Callable

from fastapi import WebSocket
from pydantic import BaseModel

from companion.schemas.events import (
    VoiceAudioChunkMeta,
    VoiceAudioChunkPayload,
    VoiceSegmentEnd,
    VoiceSegmentEndPayload,
    VoiceSegmentStarted,
    VoiceSegmentStartedPayload,
)
from companion.voice.config import VoiceConfig
from companion.voice.errors import TTSSynthesisError, VoiceError
from companion.voice.providers.tts_protocol import TTSProvider
from companion.voice.services.playback_tracker import PlaybackTracker


class EventWriter:
    """Единый writer: события разных задач не перемешиваются в WebSocket."""

    def __init__(self, websocket: WebSocket) -> None:
        self._websocket = websocket
        self._lock = asyncio.Lock()

    async def event(self, event: BaseModel | dict) -> None:
        payload = event if isinstance(event, dict) else event.model_dump(mode="json")
        async with self._lock:
            await self._websocket.send_json(payload)

    async def binary(self, data: bytes) -> None:
        async with self._lock:
            await self._websocket.send_bytes(data)


class VoiceOperation:
    def __init__(
        self,
        *,
        request_id: uuid.UUID,
        writer: EventWriter,
        tts: TTSProvider,
        tracker: PlaybackTracker,
        config: VoiceConfig,
        on_progress: Callable[[str], Awaitable[None]],
        settings: dict[str, float] | None = None,
    ) -> None:
        self._request_id = request_id
        self._writer = writer
        self._tts = tts
        self._tracker = tracker
        self._config = config
        self._on_progress = on_progress
        self._queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue(maxsize=8)
        self._worker: asyncio.Task | None = None
        self._stopped = asyncio.Event()
        self._complete = asyncio.Event()
        self._ack_event = asyncio.Event()
        self._generation_finished = False
        self._error: VoiceError | None = None
        self._in_flight = 0
        self._segment_bytes: dict[str, int] = {}
        self._settings = settings or {"speed": config.tts_speed, "volume": config.tts_volume}

    @property
    def spoken_text(self) -> str:
        return self._tracker.spoken_text

    @property
    def failed(self) -> bool:
        return self._error is not None

    def start(self) -> None:
        self._worker = asyncio.create_task(self._run())

    def on_segment(self, text: str) -> str:
        if self._error is not None:
            return ""

        segment = self._tracker.add(text)
        self._queue.put_nowait((segment.id, text))
        return segment.id

    async def ack(self, segment_id: str) -> None:
        if not self._tracker.acknowledge(segment_id):
            return
        self._in_flight = max(0, self._in_flight - self._segment_bytes.pop(segment_id, 0))
        self._ack_event.set()
        await self._on_progress(self.spoken_text)
        self._check_complete()

    async def finish_generation(self) -> None:
        self._generation_finished = True

        if self._worker is not None:
            if not self._worker.done() and self._error is None:
                self._queue.put_nowait(None)

            await self._worker

        self._check_complete()

        if self._error is not None:
            raise self._error

    async def wait_completion(self) -> None:
        await self._complete.wait()

    async def stop(self) -> None:
        self._stopped.set()
        self._complete.set()
        self._ack_event.set()
        while not self._queue.empty():
            self._queue.get_nowait()
        if self._worker is not None and not self._worker.done():
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)

    def _check_complete(self) -> None:
        if self._generation_finished and self._tracker.all_acknowledged:
            self._complete.set()

    async def _wait_for_capacity(self, size: int) -> None:
        while (
            self._in_flight + size > self._config.max_audio_queue_bytes
            and not self._stopped.is_set()
        ):
            self._ack_event.clear()
            await self._ack_event.wait()

    async def _run(self) -> None:
        while not self._stopped.is_set():
            item = await self._queue.get()
            if item is None:
                break
            segment_id, text = item
            await self._writer.event(
                VoiceSegmentStarted(
                    request_id=self._request_id,
                    payload=VoiceSegmentStartedPayload(segment_id=segment_id, text=text),
                )
            )
            chunk_index = 0
            try:
                async for chunk in self._tts.synthesize(text, self._settings):
                    if self._stopped.is_set():
                        break
                    await self._wait_for_capacity(len(chunk.data))
                    if self._stopped.is_set():
                        break
                    await self._writer.event(
                        VoiceAudioChunkMeta(
                            request_id=self._request_id,
                            payload=VoiceAudioChunkPayload(
                                segment_id=segment_id,
                                chunk_index=chunk_index,
                                sample_format=chunk.sample_format,
                                sample_rate=chunk.sample_rate,
                                channels=chunk.channels,
                            ),
                        )
                    )
                    await self._writer.binary(chunk.data)
                    self._segment_bytes[segment_id] = (
                        self._segment_bytes.get(segment_id, 0) + len(chunk.data)
                    )
                    self._in_flight += len(chunk.data)
                    chunk_index += 1
            except asyncio.CancelledError:
                raise
            except VoiceError as exc:
                self._error = exc
            except Exception:
                self._error = TTSSynthesisError(
                    "Не удалось синтезировать речь."
                )
            await self._writer.event(
                VoiceSegmentEnd(
                    request_id=self._request_id,
                    payload=VoiceSegmentEndPayload(
                        segment_id=segment_id,
                        chunk_count=chunk_index,
                    ),
                )
            )
            if self._error is not None:
                self._stopped.set()

                while not self._queue.empty():
                    try:
                        self._queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break

                break
