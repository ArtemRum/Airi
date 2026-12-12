"""Ресэмплинг PCM16 и подготовка float-сэмплов для STT."""

from array import array


def resample_pcm16(samples: array, source_rate: int, target_rate: int) -> array:
    """Линейная интерполяция; изменение только метаданных не используется."""
    if source_rate == target_rate or not samples:
        return array("h", samples)

    ratio = target_rate / source_rate
    out_length = max(1, int(len(samples) * ratio))
    result = array("h", [0]) * out_length
    for index in range(out_length):
        position = index / ratio
        left = int(position)
        right = min(left + 1, len(samples) - 1)
        fraction = position - left
        value = samples[left] * (1.0 - fraction) + samples[right] * fraction
        result[index] = int(max(-32768, min(32767, value)))
    return result


def to_float32(samples: array) -> list[float]:
    """Нормализация int16 в диапазон [-1, 1], как требует sherpa-onnx."""
    return [sample / 32768.0 for sample in samples]
