"""Тесты Speech Behavior: вставки, паузы, метрики и отмена."""

import asyncio
import io
import json
import uuid
import wave
from pathlib import Path

from companion.core.config import Settings
from companion.api.voice_routes import speech_metrics
from companion.voice.services.playback_tracker import PlaybackTracker
from companion.voice.config import VoiceConfig
from companion.voice.errors import TTSSynthesisError
from companion.voice.services.voice_output import EventWriter, VoiceOperation
from companion.voice.manager import VoiceManager
from companion.voice.speech.behavior import SpeechBehavior
from companion.voice.speech.library import DEFAULT_PHRASES_FILE, FillerLibrary, read_filler_phrases
from companion.voice.speech.metrics import SpeechMetrics
from tests.fakes import FakeTTS


class FakeWriter:
    def __init__(self):
        self.events = []
        self.binary_chunks = []

    async def event(self, event):
        self.events.append(
            event.model_dump(mode="json")
            if hasattr(event, "model_dump")
            else event
        )

    async def binary(self, data: bytes):
        self.binary_chunks.append(data)

    async def audio_packet(self, event, data: bytes):
        self.events.append(
            event.model_dump(mode="json")
            if hasattr(event, "model_dump")
            else event
        )
        self.binary_chunks.append(data)


def make_wav(path: Path, frames: int = 2400) -> None:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(24000)
        wav.writeframes(b"\x01\x00" * frames)
    path.write_bytes(buffer.getvalue())


def make_settings(tmp_path: Path, **overrides) -> Settings:
    filler_dir = tmp_path / "fillers"
    filler_dir.mkdir(exist_ok=True)
    for index in (1, 2):
        make_wav(filler_dir / f"thinking_loop_{index}.wav")
    make_wav(filler_dir / "hesitation_once_1.wav")
    values = {
        "database_url": f"sqlite+aiosqlite:///{tmp_path / 'speech.db'}",
        "speech_behavior_enabled": True,
        "speech_filler_threshold_ms": 40,
        "speech_filler_dir": str(filler_dir),
        "speech_max_fillers_per_response": 2,
        "speech_min_segments_between_fillers": 1,
        "tts_provider": "piper",
        "tts_model_path": "",
        "voice_enabled": False,
    }
    values.update(overrides)
    return Settings(**values)


def build_operation(settings: Settings, tts, sleep_s: float = 0.15):
    config = VoiceConfig.from_settings(settings)
    library = FillerLibrary(config.speech_filler_dir)
    metrics = SpeechMetrics(enabled=True)
    behavior = SpeechBehavior(config, library, metrics)
    tracker = PlaybackTracker()
    writer = FakeWriter()

    class SlowTTS:
        async def synthesize(self, text, meta):
            if not text.startswith("Первая") and sleep_s:
                await asyncio.sleep(sleep_s)
            async for chunk in tts.synthesize(text, meta):
                yield chunk

        async def health_check(self):
            return True

        async def aclose(self):
            pass

    async def progress(_text: str) -> None:
        return None

    operation = VoiceOperation(
        request_id=uuid.uuid4(),
        writer=writer,  # type: ignore[arg-type]
        tts=SlowTTS(),  # type: ignore[arg-type]
        tracker=tracker,
        config=config,
        behavior=behavior,
        on_progress=progress,
        settings={"speed": 1.0, "volume": 1.0, "voice_description": "Голос Airi"},
    )
    return operation, writer, tracker, behavior, metrics


async def wait_for(predicate, timeout: float = 1.0) -> None:
    for _ in range(int(timeout / 0.01)):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("условие не выполнено")


async def test_single_short_answer_has_no_filler(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    operation, writer, tracker, _, _ = build_operation(settings, FakeTTS(), sleep_s=0)
    operation.start()
    segment_id = await operation.on_segment("Привет!", "neutral")
    await operation.finish_generation()
    await operation.ack(segment_id)

    fillers = [event for event in writer.events if event.get("payload", {}).get("filler")]
    assert not fillers
    assert operation.spoken_text == "Привет!"


async def test_filler_is_played_when_next_segment_is_slow(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, speech_max_fillers_per_response=1)
    operation, writer, tracker, behavior, metrics = build_operation(
        settings, FakeTTS(chunks_per_segment=1), sleep_s=0.7
    )
    operation.start()
    first = await operation.on_segment("Первая мысль.", "neutral", "thoughtful")
    second = await operation.on_segment("Вторая мысль.", "neutral")

    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] == first
            for event in writer.events
        )
    )
    await operation.ack(first)
    await operation.wait_fillers()
    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] == second
            for event in writer.events
        )
    )
    finish_task = asyncio.create_task(operation.finish_generation())
    await operation.ack(second)
    await finish_task

    started = [event for event in writer.events if event["type"] == "voice.segment.started"]
    assert [event["payload"]["text"] for event in started] == [
        "Первая мысль.",
        "м-м-м…",
        "Вторая мысль.",
    ]
    assert [event["payload"]["filler"] for event in started] == [False, True, False]
    assert started[1]["payload"]["delivery"] == "thoughtful"
    assert metrics.counters.fillers_played == 1
    assert metrics.counters.tts_waits >= 1
    # Филлер не попадает в сохраняемый текст
    assert operation.spoken_text == "Первая мысль. Вторая мысль."


async def test_fast_next_segment_does_not_trigger_filler(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    operation, writer, tracker, behavior, metrics = build_operation(settings, FakeTTS(), sleep_s=0)
    operation.start()
    first = await operation.on_segment("Первая.", "neutral", "thoughtful")
    await operation.on_segment("Вторая.", "neutral")
    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] == first
            for event in writer.events
        )
    )
    await operation.ack(first)
    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] != first
            for event in writer.events
        )
    )
    await operation.wait_fillers()
    second_id = next(
        event["payload"]["segment_id"]
        for event in writer.events
        if event["type"] == "voice.segment.end"
        and event["payload"]["segment_id"] != first
    )
    finish_task = asyncio.create_task(operation.finish_generation())
    await operation.ack(second_id)
    await finish_task

    assert metrics.counters.fillers_played == 0


async def test_exactly_one_filler_is_used_for_each_long_gap(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, speech_max_fillers_per_response=1)
    operation, writer, tracker, behavior, metrics = build_operation(settings, FakeTTS(), sleep_s=0.7)
    operation.start()
    ids = []
    for index in range(3):
        ids.append(await operation.on_segment(f"Сегмент {index}.", "neutral", "thoughtful"))

    for segment_id in ids:
        await wait_for(
            lambda sid=segment_id: any(
                event["type"] == "voice.segment.end"
                and event["payload"]["segment_id"] == sid
                for event in writer.events
            )
        )
        await operation.ack(segment_id)
        await operation.wait_fillers()
    await operation.finish_generation()

    # Старый глобальный лимит не должен оставлять вторую долгую паузу пустой.
    assert metrics.counters.fillers_played == 2


async def test_each_long_gap_gets_one_filler_even_with_legacy_gap_limit(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path,
        speech_max_fillers_per_response=5,
        speech_min_segments_between_fillers=3,
    )
    # A one-second loop covers each synthetic 700 ms wait. The legacy gap limit
    # remains accepted in Settings but no longer blocks independent pauses.
    for path in Path(settings.speech_filler_dir).glob("*.wav"):
        make_wav(path, frames=24000)
    operation, writer, tracker, behavior, metrics = build_operation(
        settings, FakeTTS(chunks_per_segment=1), sleep_s=0.7
    )
    operation.start()
    ids = [
        await operation.on_segment(f"Сегмент {index}.", "neutral", "thoughtful")
        for index in range(5)
    ]

    for segment_id in ids:
        await wait_for(
            lambda sid=segment_id: any(
                event["type"] == "voice.segment.end"
                and event["payload"]["segment_id"] == sid
                for event in writer.events
            ),
            timeout=2.0,
        )
        finish_task = asyncio.create_task(operation.finish_generation()) if segment_id == ids[-1] else None
        await operation.ack(segment_id)
        await operation.wait_fillers()
        if finish_task is not None:
            await finish_task

    # Каждая из четырёх пауз получает максимум один filler; min-segment legacy
    # setting больше не запрещает заполнять независимые долгие ожидания.
    assert metrics.counters.fillers_played == 4
    assert len([item for item in tracker.segments if item.filler]) == 4


async def test_failed_segment_releases_the_next_segment(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)

    class FailingTTS:
        async def synthesize(self, text, meta):
            if text.startswith("Сломанная"):
                raise TTSSynthesisError("synthetic failure")
            async for chunk in FakeTTS(chunks_per_segment=1).synthesize(text, meta):
                yield chunk

        async def health_check(self):
            return True

        async def aclose(self):
            return None

    operation, writer, tracker, behavior, metrics = build_operation(
        settings, FailingTTS(), sleep_s=0
    )
    operation.start()
    failed_id = await operation.on_segment("Сломанная мысль.", "neutral", "thoughtful")
    next_id = await operation.on_segment("Следующая мысль.", "neutral")

    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] == next_id
            for event in writer.events
        )
    )
    finish_task = asyncio.create_task(operation.finish_generation())
    await operation.ack(next_id)
    await finish_task

    started_ids = [
        event["payload"]["segment_id"]
        for event in writer.events
        if event["type"] == "voice.segment.started"
    ]
    assert failed_id not in started_ids
    assert next_id in started_ids
    assert operation.spoken_text == "Следующая мысль."
    assert metrics.counters.failed_segments == 1


async def test_stop_cancels_pending_filler_and_clears_queue(tmp_path: Path) -> None:
    settings = make_settings(tmp_path)
    operation, writer, tracker, behavior, metrics = build_operation(settings, FakeTTS(), sleep_s=0.5)
    operation.start()
    first = await operation.on_segment("Первая.", "neutral", "thoughtful")
    await operation.on_segment("Вторая.", "neutral")
    await wait_for(
        lambda: any(event["type"] == "voice.segment.end" for event in writer.events)
    )
    await operation.ack(first)
    await operation.stop()

    assert operation.failed is False
    assert not any(
        event["type"] == "voice.segment.started"
        and event["payload"].get("filler")
        for event in writer.events
    )
    assert operation._queue.empty()
    assert metrics.counters.cancelled_segments == 1
    await operation.wait_fillers()


async def test_metrics_endpoint_payload(tmp_path: Path) -> None:
    manager = VoiceManager(make_settings(tmp_path))
    body = await speech_metrics(manager)

    assert body["enabled"] is True
    assert "fillers_played" in body["counters"]
    assert "thinking" in body["fillers"]
    await manager.aclose()


async def test_phrase_is_sent_only_after_all_internal_tts_chunks_are_ready(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, speech_behavior_enabled=False)
    base_tts = FakeTTS(chunks_per_segment=1)
    operation, writer, tracker, _, _ = build_operation(settings, base_tts, sleep_s=0)

    class DelayedChunks:
        async def synthesize(self, text, meta):
            from companion.voice.providers.tts_protocol import AudioChunk

            yield AudioChunk(data=b"\x01\x00", sample_rate=24000)
            await asyncio.sleep(0.06)
            assert not any(event["type"] == "voice.audio_segment" for event in writer.events)
            yield AudioChunk(data=b"\x02\x00", sample_rate=24000)

        async def health_check(self):
            return True

        async def aclose(self):
            return None

    # Заменяем TTS-обёртку после сборки операции, сохраняя writer/tracker и конфиг.
    operation._tts = DelayedChunks()  # type: ignore[assignment]
    operation.start()
    segment_id = await operation.on_segment("Первая законченная фраза.", "neutral")
    await asyncio.sleep(0.02)
    assert not any(event["type"] == "voice.segment.started" for event in writer.events)

    await operation.finish_generation()
    audio_events = [event for event in writer.events if event["type"] == "voice.audio_segment"]
    assert len(audio_events) == 1
    assert writer.binary_chunks == [b"\x01\x00\x02\x00"]
    assert audio_events[0]["payload"]["byte_length"] == 4
    await operation.ack(segment_id)


async def test_event_writer_keeps_audio_metadata_and_binary_atomic() -> None:
    class SlowWebSocket:
        def __init__(self):
            self.calls = []

        async def send_json(self, payload):
            self.calls.append(("json", payload["payload"]["segment_id"]))
            await asyncio.sleep(0.01)

        async def send_bytes(self, data):
            self.calls.append(("binary", data.decode()))
            await asyncio.sleep(0.01)

    websocket = SlowWebSocket()
    writer = EventWriter(websocket)  # type: ignore[arg-type]
    await asyncio.gather(
        writer.audio_packet(
            {"type": "voice.audio_segment", "payload": {"segment_id": "first"}}, b"first"
        ),
        writer.audio_packet(
            {"type": "voice.audio_segment", "payload": {"segment_id": "second"}}, b"second"
        ),
    )
    calls = websocket.calls
    assert calls in (
        [("json", "first"), ("binary", "first"), ("json", "second"), ("binary", "second")],
        [("json", "second"), ("binary", "second"), ("json", "first"), ("binary", "first")],
    )


async def test_neutral_long_wait_uses_thinking_fallback(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, speech_max_fillers_per_response=1)
    operation, writer, tracker, behavior, metrics = build_operation(
        settings, FakeTTS(chunks_per_segment=1), sleep_s=0.7
    )
    operation.start()
    first = await operation.on_segment("Обычная фраза.", "neutral")
    second = await operation.on_segment("Следующая фраза.", "neutral")

    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] == first
            for event in writer.events
        )
    )
    await operation.ack(first)
    await operation.wait_fillers()
    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] == second
            for event in writer.events
        )
    )
    finish_task = asyncio.create_task(operation.finish_generation())
    await operation.ack(second)
    await finish_task

    fillers = [
        event for event in writer.events
        if event["type"] == "voice.segment.started" and event["payload"].get("filler")
    ]
    assert len(fillers) == 1
    assert fillers[0]["payload"]["text"] == "м-м-м…"


async def test_one_loop_filler_covers_a_very_long_wait(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path, speech_max_fillers_per_response=3, speech_min_segments_between_fillers=1
    )
    operation, writer, tracker, behavior, metrics = build_operation(
        settings, FakeTTS(chunks_per_segment=1), sleep_s=1.0
    )
    operation.start()
    first = await operation.on_segment("Первая фраза.", "neutral")
    second = await operation.on_segment("Вторая фраза.", "neutral")

    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] == first
            for event in writer.events
        )
    )
    await operation.ack(first)
    await operation.wait_fillers()
    await wait_for(
        lambda: any(
            event["type"] == "voice.segment.end"
            and event["payload"]["segment_id"] == second
            for event in writer.events
        ),
        timeout=2.0,
    )
    finish_task = asyncio.create_task(operation.finish_generation())
    await operation.ack(second)
    await finish_task

    fillers = [
        event for event in writer.events
        if event["type"] == "voice.segment.started" and event["payload"].get("filler")
    ]
    assert len(fillers) == 1
    audio_meta = next(
        event for event in writer.events
        if event["type"] == "voice.audio_segment"
        and event["payload"]["segment_id"].startswith("filler-")
    )
    assert audio_meta["payload"]["loop"] is True
    assert audio_meta["payload"]["fade_in_ms"] == 180
    assert audio_meta["payload"]["fade_out_ms"] == 220
    assert audio_meta["payload"]["volume"] == 0.35
    # Loop остаётся открытым до готовности следующей фразы.
    filler_id = fillers[0]["payload"]["segment_id"]
    end = next(
        event for event in writer.events
        if event["type"] == "voice.segment.end" and event["payload"]["segment_id"] == filler_id
    )
    next_audio = next(
        event for event in writer.events
        if event["type"] == "voice.segment.started" and event["payload"].get("filler") is False
        and event["payload"]["segment_id"] == second
    )
    assert writer.events.index(end) < writer.events.index(next_audio)
    assert metrics.counters.fillers_played == 1


def test_relative_filler_directory_resolves_from_backend_root(tmp_path: Path) -> None:
    settings = make_settings(
        tmp_path, speech_filler_dir="./data/models/voice/fillers"
    )
    config = VoiceConfig.from_settings(settings)
    assert config.speech_filler_dir.is_absolute()
    assert config.speech_filler_dir.name == "fillers"
    assert config.speech_filler_dir.parent.name == "voice"
    assert config.speech_filler_dir.parent.parent.name == "models"


def test_filler_library_uses_only_loop_assets_for_technical_gaps(tmp_path: Path) -> None:
    make_wav(tmp_path / "thinking_loop_1.wav")
    make_wav(tmp_path / "thinking_once_1.wav")
    library = FillerLibrary(tmp_path)
    assert library.available("thinking")
    assert {item.loop for item in library._variants["thinking"]} == {True}
    assert [item.name for item in library._variants["thinking"]] == ["thinking_loop_1.wav"]


def test_default_delivery_pauses_leave_space_between_phrases() -> None:
    from companion.voice.speech.models import plan_speech

    assert plan_speech(emotion="neutral").pause_after_ms >= 150
    assert plan_speech(emotion="excited").pause_after_ms >= 100
    assert plan_speech(emotion="empathetic").pause_after_ms >= 200


def test_filler_threshold_defaults_to_one_point_two_seconds() -> None:
    assert Settings.model_fields["speech_filler_threshold_ms"].default == 1200


def test_punctuation_adds_natural_pause_variation() -> None:
    assert VoiceOperation._punctuation_pause_ms("Ты уверен?") > VoiceOperation._punctuation_pause_ms("Привет!")
    assert VoiceOperation._punctuation_pause_ms("Не спеши…") > VoiceOperation._punctuation_pause_ms("Привет!")



def test_filler_catalog_keeps_text_and_modes(tmp_path: Path) -> None:
    from companion.voice.speech.library import read_filler_phrases

    catalog = tmp_path / "phrases.txt"
    catalog.write_text(
        "# id|kind|mode|text\n"
        "thinking_loop|thinking|loop|М-м-м-м-м…\n"
        "thinking_hm|thinking|once|Хм, дай подумать…\n",
        encoding="utf-8",
    )
    phrases = read_filler_phrases(catalog)
    assert phrases["thinking_loop"].mode == "loop"
    assert phrases["thinking_hm"].text == "Хм, дай подумать…"


def test_custom_voice_filler_libraries_are_isolated(tmp_path: Path) -> None:
    settings = make_settings(tmp_path, speech_filler_dir=str(tmp_path / "filler-root"))
    manager = VoiceManager(settings)
    standard_dir = settings.speech_filler_dir + "/standard"
    custom_dir = settings.speech_filler_dir + "/custom-voice"
    Path(standard_dir).mkdir(parents=True, exist_ok=True)
    Path(custom_dir).mkdir(parents=True, exist_ok=True)
    make_wav(Path(standard_dir) / "thinking_murmur_loop.wav")
    make_wav(Path(custom_dir) / "thinking_murmur_loop.wav")
    phrases = read_filler_phrases(DEFAULT_PHRASES_FILE)
    signature = phrases["thinking_murmur_loop"].signature
    (Path(standard_dir) / ".filler-manifest.json").write_text(
        json.dumps({"version": 1, "phrases": {"thinking_murmur_loop": signature}}),
        encoding="utf-8",
    )
    (Path(custom_dir) / ".filler-manifest.json").write_text(
        json.dumps({"version": 1, "phrases": {"thinking_murmur_loop": signature}}),
        encoding="utf-8",
    )

    standard = manager.get_filler_library("standard")
    custom = manager.get_filler_library("custom-voice")
    assert standard.stats["thinking"] == 1
    assert custom.stats["thinking"] == 1
    assert standard.pick("thinking").phrase_id == "thinking_murmur_loop"
    assert custom.pick("thinking").phrase_id == "thinking_murmur_loop"
    assert standard._directory != custom._directory


def test_manager_idle_clock_tracks_active_chat_operations(tmp_path: Path) -> None:
    manager = VoiceManager(make_settings(tmp_path))
    assert not manager.idle_for(60)
    manager.begin_activity()
    assert not manager.idle_for(0)
    manager.end_activity()
    assert not manager.idle_for(60)


def test_malformed_filler_catalog_does_not_break_library(tmp_path: Path) -> None:
    audio_dir = tmp_path / "audio"
    audio_dir.mkdir()
    make_wav(audio_dir / "thinking_loop_1.wav")
    catalog = tmp_path / "phrases.txt"
    catalog.write_text("this is not a valid catalog line\n", encoding="utf-8")

    library = FillerLibrary(audio_dir, phrases_file=catalog)

    assert not library.available("thinking")


def test_custom_filler_library_ignores_wav_with_stale_phrase_signature(tmp_path: Path) -> None:
    from companion.voice.speech.library import FillerPhrase

    directory = tmp_path / "custom-profile"
    directory.mkdir()
    make_wav(directory / "thinking_custom.wav")
    catalog = tmp_path / "phrases.txt"
    catalog.write_text(
        "thinking_custom|thinking|loop|М-м-м-м…\n",
        encoding="utf-8",
    )
    old_signature = FillerPhrase(
        "thinking_custom", "thinking", "loop", "Старый текст…"
    ).signature
    (directory / ".filler-manifest.json").write_text(
        json.dumps({"version": 1, "phrases": {"thinking_custom": old_signature}}),
        encoding="utf-8",
    )

    library = FillerLibrary(directory, phrases_file=catalog, require_manifest=True)

    assert not library.available("thinking")


def test_default_filler_catalog_contains_only_context_free_vocal_loops() -> None:
    from companion.voice.speech.library import DEFAULT_PHRASES_FILE, FillerLibrary, read_filler_phrases

    phrases = read_filler_phrases(DEFAULT_PHRASES_FILE)
    assert set(phrases) == {"thinking_murmur_loop", "hesitation_vocal_loop"}
    assert all(phrase.mode == "loop" for phrase in phrases.values())
    assert {phrase.text for phrase in phrases.values()} == {"Hmmmm.", "Uuh."}


def test_semantic_prerecorded_clauses_are_rejected(tmp_path: Path) -> None:
    from companion.voice.speech.library import FillerPhrase

    make_wav(tmp_path / "thinking_canned_once.wav")
    catalog = tmp_path / "phrases.txt"
    catalog.write_text(
        "thinking_canned_once|thinking|once|Сейчас я подумаю…\n",
        encoding="utf-8",
    )
    phrases = read_filler_phrases(catalog)
    library = FillerLibrary(tmp_path, phrases_file=catalog)
    assert not library.available("thinking")


def test_semantic_loop_phrase_is_rejected_from_technical_library(tmp_path: Path) -> None:
    make_wav(tmp_path / "thinking_canned_loop.wav")
    make_wav(tmp_path / "thinking_murmur_loop.wav")
    catalog = tmp_path / "phrases.txt"
    catalog.write_text(
        "thinking_canned_loop|thinking|loop|Сейчас подумаю и отвечу…\n"
        "thinking_murmur_loop|thinking|loop|М-м-м-м…\n",
        encoding="utf-8",
    )

    library = FillerLibrary(tmp_path, phrases_file=catalog)

    assert library.stats["thinking"] == 1
    assert library.pick("thinking").phrase_id == "thinking_murmur_loop"


def test_filler_library_localizes_generated_interjection_labels(tmp_path: Path) -> None:
    make_wav(tmp_path / "thinking_murmur_loop.wav")
    catalog = tmp_path / "phrases.txt"
    catalog.write_text(
        "thinking_murmur_loop|thinking|loop|Hmm.\n",
        encoding="utf-8",
    )
    library = FillerLibrary(tmp_path, phrases_file=catalog)
    filler = library.pick("thinking")
    assert filler is not None
    assert filler.label == "м-м-м…"
