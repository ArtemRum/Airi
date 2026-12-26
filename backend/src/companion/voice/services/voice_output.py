"""Асинхронный конвейер TTS + Speech Behavior: сегменты -> аудио -> WebSocket."""

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from fastapi import WebSocket
from pydantic import BaseModel

from companion.schemas.events import (
    VoiceAudioSegmentMeta,
    VoiceAudioSegmentPayload,
    VoiceSegmentEnd,
    VoiceSegmentEndPayload,
    VoiceSegmentStarted,
    VoiceSegmentStartedPayload,
)
from companion.voice.config import VoiceConfig
from companion.voice.errors import TTSSynthesisError, VoiceError
from companion.voice.providers.tts_protocol import AudioChunk, TTSProvider
from companion.voice.services.emotion import EMOTIONS, build_voice_instruction
from companion.voice.services.playback_tracker import PlaybackTracker
from companion.voice.speech.behavior import SpeechBehavior
from companion.voice.speech.library import FillerAudio
from companion.voice.speech.models import SegmentSpeech

logger = logging.getLogger(__name__)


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

    async def audio_packet(self, event: BaseModel | dict, data: bytes) -> None:
        """Отправляет метаданные и бинарный звук как неделимую пару WS-сообщений.

        Без общей блокировки другой сегмент (например, филлер) мог бы вклиниться
        между metadata и binary, из-за чего Frontend связал бы звук не с тем сегментом.
        """
        payload = event if isinstance(event, dict) else event.model_dump(mode="json")
        async with self._lock:
            await self._websocket.send_json(payload)
            await self._websocket.send_bytes(data)


@dataclass
class _SegmentGate:
    """Удерживает аудио следующей мысли до ACK предыдущей и разрешения паузы."""

    previous_id: str | None
    previous_speech: SegmentSpeech | None
    previous_text: str = ""
    ready: asyncio.Event = field(default_factory=asyncio.Event)
    release: asyncio.Event = field(default_factory=asyncio.Event)
    task: asyncio.Task | None = None


class VoiceOperation:
    """Одна голосовая генерация с упорядоченными паузами и вставками."""

    def __init__(
        self,
        *,
        request_id: uuid.UUID,
        writer: EventWriter,
        tts: TTSProvider,
        tracker: PlaybackTracker,
        config: VoiceConfig,
        behavior: SpeechBehavior,
        on_progress: Callable[[str], Awaitable[None]],
        settings: dict[str, object] | None = None,
    ) -> None:
        self._request_id = request_id
        self._writer = writer
        self._tts = tts
        self._tracker = tracker
        self._config = config
        self._behavior = behavior
        self._on_progress = on_progress
        self._queue: asyncio.Queue[tuple[str, str, str, SegmentSpeech] | None] = asyncio.Queue(
            maxsize=8
        )
        self._worker: asyncio.Task | None = None
        self._gate_tasks: set[asyncio.Task] = set()
        self._gates: dict[str, _SegmentGate] = {}
        self._behavior_speech: dict[str, SegmentSpeech] = {}
        self._segment_text: dict[str, str] = {}
        self._segment_order: dict[str, int] = {}
        self._next_segment_order = 0
        self._fillers_sent = 0
        self._last_filler_order: int | None = None
        self._next_segment: dict[str, str] = {}
        self._last_main_segment_id: str | None = None
        self._stopped = asyncio.Event()
        self._complete = asyncio.Event()
        self._ack_event = asyncio.Event()
        self._generation_finished = False
        self._error: VoiceError | None = None
        self._stop_recorded = False
        self._sent_segments = 0
        self._skipped_error: VoiceError | None = None
        self._in_flight = 0
        self._segment_bytes: dict[str, int] = {}
        self._settings = settings or {
            "speed": config.tts_speed,
            "volume": config.tts_volume,
            "voice_description": "",
        }
        self._persona_snapshot: object | None = None

    async def set_persona(self, snapshot: object) -> None:
        """Привязывает снимок Personality к этому голосовому ходу."""
        self._persona_snapshot = snapshot

    @property
    def persona_snapshot(self) -> object | None:
        return self._persona_snapshot

    @property
    def spoken_text(self) -> str:
        return self._tracker.spoken_text

    @property
    def failed(self) -> bool:
        return self._error is not None

    def start(self) -> None:
        self._behavior.metrics.reset_operation()
        self._worker = asyncio.create_task(self._run())

    async def on_segment(
        self,
        text: str,
        emotion: str = "neutral",
        delivery: str | None = None,
    ) -> str:
        """Добавляет завершённую мысль; ожидание очереди создаёт backpressure к LLM."""
        if self._error is not None or self._stopped.is_set():
            return ""

        speech = self._behavior.plan(emotion=emotion, delivery=delivery)
        previous_id = self._last_main_segment_id
        previous_speech = self._behavior_speech.get(previous_id) if previous_id else None
        previous_text = self._segment_text.get(previous_id, "") if previous_id else ""
        segment = self._tracker.add(
            text,
            metadata={"emotion": emotion, "speech": speech.as_dict()},
        )
        self._behavior_speech[segment.id] = speech
        self._segment_text[segment.id] = text
        self._segment_order[segment.id] = self._next_segment_order
        self._next_segment_order += 1
        self._behavior.metrics.counters.segments += 1

        gate = _SegmentGate(
            previous_id=previous_id,
            previous_speech=previous_speech,
            previous_text=previous_text,
        )
        if previous_id is None or not self._behavior.enabled:
            gate.release.set()
        self._gates[segment.id] = gate
        if previous_id is not None:
            self._next_segment[previous_id] = segment.id

        self._last_main_segment_id = segment.id
        await self._queue.put((segment.id, text, emotion, speech))
        self._behavior.metrics.first_segment()

        if previous_id is not None:
            previous = self._tracker.get(previous_id)
            if previous is not None and previous.acknowledged:
                self._schedule_gate(segment.id)
        return segment.id

    async def ack(self, segment_id: str) -> None:
        segment = self._tracker.get(segment_id)
        if segment is None or not self._tracker.acknowledge(segment_id):
            return

        self._in_flight = max(0, self._in_flight - self._segment_bytes.pop(segment_id, 0))
        self._ack_event.set()
        await self._on_progress(self.spoken_text)

        # Fillers are playback-only items. Their ACK must not schedule another filler.
        if not segment.filler:
            next_id = self._next_segment.get(segment_id)
            if next_id is not None:
                self._schedule_gate(next_id)
        self._check_complete()

    async def finish_generation(self) -> None:
        self._generation_finished = True
        if self._worker is not None:
            if not self._worker.done() and self._error is None:
                await self._queue.put(None)
            await self._worker
        # Отдельную фразу можно пропустить, но полностью немой ответ — это ошибка.
        if self._error is None and not self._sent_segments:
            self._error = self._skipped_error
        self._check_complete()
        if self._error is not None:
            raise self._error

    async def wait_completion(self) -> None:
        await self._complete.wait()

    async def wait_fillers(self) -> None:
        """Дождаться запланированных пауз (полезно для тестов и штатной остановки)."""
        tasks = list(self._gate_tasks)
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)

    def finish_metrics(self, *, interrupted: bool) -> None:
        self._behavior.metrics.finish_operation(interrupted=interrupted)

    async def stop(self) -> None:
        if not self._stop_recorded:
            self._stop_recorded = True
            self._behavior.metrics.counters.cancelled_segments += sum(
                1 for item in self._tracker.pending if not item.filler
            )
        self._stopped.set()
        self._complete.set()
        self._ack_event.set()
        while not self._queue.empty():
            self._queue.get_nowait()
        for gate in self._gates.values():
            gate.ready.set()
            gate.release.set()
        for task in list(self._gate_tasks):
            task.cancel()
        if self._gate_tasks:
            await asyncio.gather(*self._gate_tasks, return_exceptions=True)
        if self._worker is not None and not self._worker.done():
            self._worker.cancel()
            await asyncio.gather(self._worker, return_exceptions=True)

    def _schedule_gate(self, segment_id: str) -> None:
        gate = self._gates.get(segment_id)
        if gate is None or gate.task is not None or gate.release.is_set():
            return
        gate.task = asyncio.create_task(self._resolve_gate(segment_id, gate))
        self._gate_tasks.add(gate.task)
        gate.task.add_done_callback(self._gate_tasks.discard)

    async def _resolve_gate(self, segment_id: str, gate: _SegmentGate) -> None:
        """Учитывает естественную паузу и заполняет длительное ожидание следующей фразы."""
        previous_speech = gate.previous_speech
        try:
            if self._stopped.is_set():
                return
            if previous_speech is None or not self._behavior.enabled:
                return

            pause_ms = max(
                0,
                previous_speech.pause_after_ms,
                self._punctuation_pause_ms(gate.previous_text),
            )
            if pause_ms:
                # Это намеренная речевая пауза: сохраняем её даже если TTS успел раньше.
                await asyncio.sleep(pause_ms / 1000)

            if self._stopped.is_set() or gate.ready.is_set():
                return

            threshold_ms = max(pause_ms, self._config.speech_filler_threshold_ms)
            remaining_ms = max(0, threshold_ms - pause_ms)
            if remaining_ms:
                try:
                    await asyncio.wait_for(gate.ready.wait(), timeout=remaining_ms / 1000)
                    return
                except TimeoutError:
                    pass

            if self._stopped.is_set() or gate.ready.is_set():
                return

            filler_kind = self._behavior.filler_kind(previous_speech)
            previous_order = (
                self._segment_order.get(gate.previous_id)
                if gate.previous_id is not None
                else None
            )
            segments_since_filler = (
                previous_order - self._last_filler_order
                if previous_order is not None and self._last_filler_order is not None
                else None
            )
            if filler_kind == "none" or not self._behavior.can_fill(
                previous_speech,
                fillers_sent=self._fillers_sent,
                segments_since_filler=segments_since_filler,
            ):
                self._behavior.note_skip()
                await gate.ready.wait()
                return

            # За одну паузу выбирается ровно один вариант: либо короткая реплика,
            # либо удерживаемое «м-м-м». Никогда не выдаём цепочку разных междометий.
            filler = self._behavior.library.pick(filler_kind)
            if filler is None:
                self._behavior.note_skip()
                await gate.ready.wait()
                return

            self._behavior.note_wait()
            loop_segment_id = await self._send_filler(filler, previous_speech)
            if loop_segment_id is not None:
                self._fillers_sent += 1
                self._last_filler_order = previous_order
            if loop_segment_id is not None and filler.loop:
                # Клиент зацикливает один PCM-образец. Закрываем сегмент только тогда,
                # когда следующая фраза целиком готова и можно мягко остановить loop.
                await gate.ready.wait()
                if not self._stopped.is_set():
                    await self._end_filler(loop_segment_id)
            else:
                # Одноразовый «Подумаем…» играет один раз; следующая фраза встанет
                # следом за ним, если синтез ещё не завершён.
                await gate.ready.wait()
        except asyncio.CancelledError:
            raise
        except Exception:
            self._behavior.metrics.counters.queue_errors += 1
            logger.exception("Speech Behavior: failed to resolve inter-segment gate %s", segment_id)
        finally:
            gate.release.set()

    @staticmethod
    def _punctuation_pause_ms(text: str) -> int:
        """Небольшая вариативность паузы по знаку завершения мысли."""
        stripped = text.rstrip()
        if not stripped:
            return 180
        if stripped.endswith(("…", "...")):
            return 420
        if stripped.endswith(("?", "؟")):
            return 320
        if stripped.endswith(("!", "！")):
            return 180
        if stripped.endswith((".", "。", ";", ":")):
            return 240
        return 180

    def _release_successor(self, segment_id: str) -> None:
        """Не блокировать последующие мысли, если предыдущая не дала аудио."""
        next_id = self._next_segment.get(segment_id)
        gate = self._gates.get(next_id) if next_id is not None else None
        if gate is not None:
            gate.release.set()
            if gate.task is not None and not gate.task.done():
                gate.task.cancel()

    def _check_complete(self) -> None:
        if self._generation_finished and self._tracker.all_acknowledged:
            self._complete.set()

    async def _wait_for_capacity(self, size: int) -> None:
        """Ограничивает объём звука, ожидающего ACK; один большой сегмент допускается."""
        while not self._stopped.is_set():
            if self._in_flight == 0 or self._in_flight + size <= self._config.max_audio_queue_bytes:
                return
            self._ack_event.clear()
            # Повторная проверка исключает потерю ACK между проверкой и clear().
            if self._in_flight == 0 or self._in_flight + size <= self._config.max_audio_queue_bytes:
                continue
            await self._ack_event.wait()

    async def _send_segment_started(
        self,
        segment_id: str,
        text: str,
        emotion: str,
        speech: SegmentSpeech,
        *,
        filler: bool = False,
    ) -> None:
        await self._writer.event(
            VoiceSegmentStarted(
                request_id=self._request_id,
                payload=VoiceSegmentStartedPayload(
                    segment_id=segment_id,
                    text=text,
                    emotion=emotion,
                    delivery=speech.delivery,
                    filler=filler,
                ),
            )
        )

    async def _send_audio_segment(
        self,
        segment_id: str,
        data: bytes,
        *,
        sample_rate: int,
        channels: int,
        sample_format: str,
        loop: bool = False,
        fade_in_ms: int = 0,
        fade_out_ms: int = 0,
        volume: float = 1.0,
    ) -> bool:
        """Отправляет целую фразу одним бинарным WS-фреймом."""
        if not data or self._stopped.is_set():
            return False
        if sample_format != "pcm_s16le":
            raise TTSSynthesisError(f"Неподдерживаемый аудиоформат: {sample_format}")
        if sample_rate < 8000 or channels < 1 or len(data) % (2 * channels):
            raise TTSSynthesisError("TTS вернул некорректный PCM-аудиосегмент.")

        await self._wait_for_capacity(len(data))
        if self._stopped.is_set():
            return False

        event = VoiceAudioSegmentMeta(
            request_id=self._request_id,
            payload=VoiceAudioSegmentPayload(
                segment_id=segment_id,
                sample_format=sample_format,
                sample_rate=sample_rate,
                channels=channels,
                byte_length=len(data),
                loop=loop,
                fade_in_ms=fade_in_ms,
                fade_out_ms=fade_out_ms,
                volume=volume,
            ),
        )

        # Зарегистрировать in-flight до отправки: клиент может успеть прислать ACK
        # сразу после получения бинарного сообщения.
        self._segment_bytes[segment_id] = len(data)
        self._in_flight += len(data)
        try:
            await self._writer.audio_packet(event, data)
        except BaseException:
            self._segment_bytes.pop(segment_id, None)
            self._in_flight = max(0, self._in_flight - len(data))
            raise
        return True

    async def _send_filler(
        self,
        filler: FillerAudio,
        speech: SegmentSpeech,
    ) -> str | None:
        """Отправляет один filler: одноразовый закрывается сразу, loop остаётся открытым."""
        segment_id = f"filler-{uuid.uuid4()}"
        self._tracker.add(filler.label, segment_id=segment_id, filler=True)
        try:
            await self._send_segment_started(
                segment_id,
                filler.label,
                "neutral",
                speech,
                filler=True,
            )
            sent = await self._send_audio_segment(
                segment_id,
                filler.data,
                sample_rate=filler.sample_rate,
                channels=1,
                sample_format="pcm_s16le",
                loop=filler.loop,
                fade_in_ms=self._config.speech_filler_fade_in_ms if filler.loop else 0,
                fade_out_ms=self._config.speech_filler_fade_out_ms if filler.loop else 0,
                volume=self._config.speech_filler_volume if filler.loop else 1.0,
            )
            if not sent:
                self._tracker.discard(segment_id)
                return None
            if not filler.loop:
                await self._end_filler(segment_id)
            self._behavior.note_filler()
            return segment_id
        except BaseException:
            self._tracker.discard(segment_id)
            self._segment_bytes.pop(segment_id, None)
            raise

    async def _end_filler(self, segment_id: str) -> None:
        await self._writer.event(
            VoiceSegmentEnd(
                request_id=self._request_id,
                payload=VoiceSegmentEndPayload(segment_id=segment_id, chunk_count=1),
            )
        )

    async def _run(self) -> None:
        while not self._stopped.is_set():
            item = await self._queue.get()
            if item is None:
                break
            segment_id, text, emotion, speech = item
            gate = self._gates[segment_id]
            self._behavior.metrics.segment(segment_id, "synthesize_start")
            audio = bytearray()
            audio_meta: AudioChunk | None = None
            instruction = ""
            if self._config.speech_delivery_instructions_enabled:
                instruction = build_voice_instruction(
                    str(self._settings.get("voice_description") or ""),
                    emotion if emotion in EMOTIONS else "neutral",
                    speed=float(self._settings.get("speed", self._config.tts_speed)),
                    delivery=speech.delivery,
                )
            settings = {
                **self._settings,
                "emotion": emotion,
                "delivery": speech.delivery,
                "instruction": instruction,
            }

            try:
                # Весь PCM одной фразы собирается до отправки. Frontend получает
                # один аудиоблок и не зависит от неровного ритма TTS/network chunks.
                async for chunk in self._tts.synthesize(text, settings):
                    if self._stopped.is_set():
                        break
                    if not chunk.data:
                        continue
                    if audio_meta is None:
                        audio_meta = chunk
                    elif (
                        chunk.sample_rate != audio_meta.sample_rate
                        or chunk.channels != audio_meta.channels
                        or chunk.sample_format != audio_meta.sample_format
                    ):
                        raise TTSSynthesisError(
                            "Параметры аудио изменились внутри одной речевой фразы."
                        )
                    audio.extend(chunk.data)

                if self._stopped.is_set():
                    break

                # ready означает теперь именно «вся фраза уже синтезирована».
                gate.ready.set()
                self._behavior.metrics.segment(segment_id, "audio_ready")

                if not audio or audio_meta is None:
                    self._tracker.discard(segment_id)
                    self._release_successor(segment_id)
                    continue

                if len(audio) % (2 * audio_meta.channels):
                    raise TTSSynthesisError("TTS вернул неполный PCM-сэмпл в конце фразы.")

                if not gate.release.is_set():
                    await gate.release.wait()
                if self._stopped.is_set():
                    break

                await self._send_segment_started(segment_id, text, emotion, speech)
                sent = await self._send_audio_segment(
                    segment_id,
                    bytes(audio),
                    sample_rate=audio_meta.sample_rate,
                    channels=audio_meta.channels,
                    sample_format=audio_meta.sample_format,
                )
                if not sent:
                    self._tracker.discard(segment_id)
                    self._release_successor(segment_id)
                    continue

                self._sent_segments += 1
                await self._writer.event(
                    VoiceSegmentEnd(
                        request_id=self._request_id,
                        payload=VoiceSegmentEndPayload(segment_id=segment_id, chunk_count=1),
                    )
                )
            except asyncio.CancelledError:
                raise
            except VoiceError as exc:
                logger.warning("Фраза не озвучена: %s", exc)
                self._skipped_error = exc
                self._behavior.metrics.counters.failed_segments += 1
                self._tracker.discard(segment_id)
                self._release_successor(segment_id)
                if exc.code != "TTS_SYNTHESIS_FAILED":
                    # Инфраструктурная ошибка провайдера завершает озвученный ответ
                    # ошибкой; ошибка синтеза отдельного сегмента лишь пропускает его.
                    self._error = exc
            except Exception as exc:
                self._behavior.metrics.counters.failed_segments += 1
                logger.exception("TTS synthesis failed for segment %s", segment_id)
                self._error = TTSSynthesisError(f"Не удалось синтезировать речь: {exc}")
            finally:
                # Разблокировать преемника при отсутствии звука/ошибке/остановке.
                gate.ready.set()
                gate.release.set()
                self._behavior.metrics.segment(segment_id, "sent")

            if self._error is not None:
                self._stopped.set()
                while not self._queue.empty():
                    try:
                        self._queue.get_nowait()
                    except asyncio.QueueEmpty:
                        break
                break
