"""Тесты разбора WAV и ресэмплинга."""

import io
import wave
from array import array

import pytest

from companion.voice.audio.processing import resample_pcm16, to_float32
from companion.voice.audio.wav import decode_wav
from companion.voice.errors import (
    AudioTooLargeError,
    AudioTooLongError,
    InvalidAudioFormatError,
)


def make_wav(samples: array, rate: int, channels: int = 1, width: int = 2) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(width)
        wav.setframerate(rate)
        wav.writeframes(samples.tobytes())
    return buffer.getvalue()


def test_decode_valid_wav() -> None:
    data = make_wav(array("h", [0, 1000, -1000, 500]), 16000)

    decoded = decode_wav(data, max_bytes=1024 * 1024, max_seconds=60)

    assert decoded.sample_rate == 16000
    assert decoded.duration_ms == 0
    assert list(decoded.samples) == [0, 1000, -1000, 500]


def test_decode_wav_rejects_bad_formats() -> None:
    with pytest.raises(InvalidAudioFormatError):
        decode_wav(b"short", max_bytes=1024, max_seconds=60)
    with pytest.raises(InvalidAudioFormatError):
        decode_wav(make_wav(array("h", [1, 2]), 16000, channels=2), max_bytes=1024, max_seconds=60)
    with pytest.raises(InvalidAudioFormatError):
        decode_wav(make_wav(array("b", [1, 2]), 16000, width=1), max_bytes=1024, max_seconds=60)


def test_decode_wav_limits() -> None:
    data = make_wav(array("h", [0] * 16100), 16000)
    with pytest.raises(AudioTooLongError):
        decode_wav(data, max_bytes=10 * 1024 * 1024, max_seconds=1)
    with pytest.raises(AudioTooLargeError):
        decode_wav(data, max_bytes=100, max_seconds=60)


def test_resample_pcm16_changes_signal_not_metadata() -> None:
    samples = array("h", [0, 10000])

    up = resample_pcm16(samples, 16000, 32000)
    down = resample_pcm16(array("h", [0, 5000, 10000, 5000]), 32000, 16000)

    assert len(up) == 4
    assert up[0] == 0
    assert up[-1] == 10000
    assert len(down) == 2
    assert resample_pcm16(samples, 16000, 16000) == samples


def test_to_float32_normalizes() -> None:
    assert to_float32(array("h", [0, 16384, -32768])) == [0.0, 0.5, -1.0]
