"""Эмоциональная окраска речи: состояние реплики → текстовая инструкция TTS."""

from typing import Literal

from companion.voice.speech.models import DELIVERY_INSTRUCTIONS, Delivery

Emotion = Literal[
    "neutral",
    "happy",
    "sad",
    "curious",
    "empathetic",
    "excited",
    "concerned",
    "confident",
]

EMOTIONS: tuple[Emotion, ...] = (
    "neutral",
    "happy",
    "sad",
    "curious",
    "empathetic",
    "excited",
    "concerned",
    "confident",
)

# LLMs may emit expressive labels instead of the internal emotion vocabulary.
# Normalize those labels before they reach the text or TTS pipeline.
EXPRESSION_TO_SPEECH: dict[str, tuple[Emotion, Delivery]] = {
    "neutral": ("neutral", "normal"),
    "happy": ("happy", "excited"),
    "sad": ("sad", "calm"),
    "curious": ("curious", "thoughtful"),
    "empathetic": ("empathetic", "warm"),
    "excited": ("excited", "excited"),
    "concerned": ("concerned", "hesitant"),
    "confident": ("confident", "calm"),
    "determined": ("confident", "calm"),
    "sassy": ("confident", "excited"),
    "thoughtful": ("curious", "thoughtful"),
    "playful": ("happy", "excited"),
    "gentle": ("empathetic", "warm"),
    "shy": ("concerned", "hesitant"),
}

EMOTION_INSTRUCTIONS: dict[Emotion, str] = {
    "neutral": "Говори естественно, ровно и спокойно, без лишней драматизации.",
    "happy": "Говори с лёгкой радостью и тёплой улыбкой в голосе.",
    "sad": "Говори мягко и чуть медленнее, с лёгкой грустью.",
    "curious": "Говори с живым любопытством и лёгким подъёмом интонации.",
    "empathetic": "Говори мягко, участливо и поддерживающе.",
    "excited": "Говори воодушевлённо и энергично, но без преувеличения.",
    "concerned": "Говори спокойно и внимательно, с лёгкой обеспокоенностью.",
    "confident": "Говори уверенно, ясно и без лишней тревоги.",
}

SYSTEM_EMOTION_INSTRUCTION = (
    "В голосовом режиме помечай каждую фразу одним невидимым тегом выражения "
    "непосредственно перед её текстом. Предпочтительный формат: "
    "[expression:neutral], [expression:determined], [expression:sassy], "
    "[expression:thoughtful], [expression:happy], [expression:sad], "
    "[expression:curious], [expression:empathetic], [expression:excited] или "
    "[expression:concerned]. Тег — только служебная метка: никогда не произноси его, "
    "не объясняй и не показывай в ответе. Backend удаляет его перед показом и озвучкой. "
    "Используй один тег на фразу и меняй его только при реальном изменении интонации. "
    "Старые теги [emotion:...] и [delivery:...] также поддерживаются. При необходимости "
    "[delivery:normal], [delivery:thoughtful], [delivery:hesitant], [delivery:warm], "
    "[delivery:excited] или [delivery:calm] может уточнять манеру произношения."
)


def build_voice_instruction(
    voice_description: str,
    emotion: Emotion,
    speed: float = 1.0,
    delivery: Delivery = "normal",
    delivery_instructions: bool = True,
) -> str:
    """Постоянный тембр + эмоция реплики + манера произношения + темп.

    Pacing задаётся текстовой инструкцией для модели, а не обработкой готового WAV.
    """
    parts: list[str] = []
    if voice_description.strip():
        parts.append(voice_description.strip())
    parts.append(EMOTION_INSTRUCTIONS.get(emotion, EMOTION_INSTRUCTIONS["neutral"]))
    if delivery_instructions:
        hint = DELIVERY_INSTRUCTIONS.get(delivery, "")
        if hint:
            parts.append(hint)
    if abs(speed - 1.0) > 0.01:
        parts.append(f"Темп речи: {speed:.1f} от обычного.")
    return "; ".join(parts)
