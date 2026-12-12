"""Валидация и разбор WAV PCM16 mono, без сохранения аудио на диск."""

import io
import wave
from array import array
from dataclasses import dataclass

from companion.voice.errors import (
    AudioTooLargeError,
    AudioTooLongError,
    InvalidAudioFormatError,
)


@dataclass(frozen=True)
class DecodedAudio:
    samples: array
    sample_rate: int
    duration_ms: int


def decode_wav(data: bytes, *, max_bytes: int, max_seconds: int) -> DecodedAudio:
    """Разбирает PCM16 mono WAV и проверяет ограничения MVP."""
    if len(data) > max_bytes:
        raise AudioTooLargeError(
            f"Аудиофайл больше {max_bytes // (1024 * 1024)} МБ."
        )
    if len(data) < 44:
        raise InvalidAudioFormatError("Слишком короткий WAV-файл.")

    try:
        with wave.open(io.BytesIO(data), "rb") as wav:
            if wav.getcomptype() != "NONE" or wav.getsampwidth() != 2:
                raise InvalidAudioFormatError("Поддерживается только PCM16.")
            if wav.getnchannels() != 1:
                raise InvalidAudioFormatError("Поддерживается только mono.")
            sample_rate = wav.getframerate()
            frames = wav.getnframes()
            if sample_rate <= 0 or frames <= 0:
                raise InvalidAudioFormatError("Пустой или некорректный WAV.")
            duration_ms = int(frames / sample_rate * 1000)
            if duration_ms > max_seconds * 1000:
                raise AudioTooLongError(
                    f"Запись длиннее {max_seconds} секунд."
                )
            raw = wav.readframes(frames)
    except (wave.Error, EOFError) as exc:
        raise InvalidAudioFormatError("Не удалось прочитать WAV-заголовок.") from exc

    samples = array("h")
    samples.frombytes(raw[: frames * 2])
    return DecodedAudio(samples=samples, sample_rate=sample_rate, duration_ms=duration_ms)
