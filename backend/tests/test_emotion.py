"""Тесты эмоциональных инструкций и разбора тегов Speech Behavior."""

from companion.voice.services.emotion import (
    EMOTION_INSTRUCTIONS,
    build_voice_instruction,
)
from companion.voice.services.tagged_text import TaggedSentenceBuffer
from companion.voice.speech.models import DEFAULT_PAUSES, SegmentSpeech, plan_speech


def test_emotion_instruction_keeps_voice_description() -> None:
    result = build_voice_instruction("Тёплый женский голос", "happy", 1.2)

    assert "Тёплый женский голос" in result
    assert EMOTION_INSTRUCTIONS["happy"] in result
    assert "1.2" in result


def test_neutral_instruction_is_natural() -> None:
    result = build_voice_instruction("", "neutral")
    assert EMOTION_INSTRUCTIONS["neutral"] in result
    assert "радость" not in result


def test_delivery_instruction_is_joined() -> None:
    result = build_voice_instruction("Голос Airi", "curious", delivery="thoughtful")

    assert "Голос Airi" in result
    assert "задумчиво" in result.lower()


def test_tags_are_hidden_and_attached_to_segments() -> None:
    buffer = TaggedSentenceBuffer()
    visible_1, first = buffer.consume("[emotion:happy]Привет! ")
    visible_2, second = buffer.consume("Как дела?")

    assert visible_1 == "Привет! "
    assert visible_2 == "Как дела?"
    assert [text for text, _, _ in first + second + buffer.flush()] == [
        "Привет!",
        "Как дела?",
    ]
    assert [emotion for _, emotion, _ in first + second] == ["happy", "happy"]


def test_delivery_tag_is_parsed() -> None:
    buffer = TaggedSentenceBuffer()
    _, segments = buffer.consume("[delivery:hesitant]Наверное, стоит подумать.")
    result = segments + buffer.flush()

    assert result == [("Наверное, стоит подумать.", "neutral", "hesitant")]



def test_multiple_tags_in_one_llm_token_keep_segment_metadata() -> None:
    buffer = TaggedSentenceBuffer()
    visible, segments = buffer.consume(
        "[emotion:happy]Первая мысль. [emotion:sad]Вторая мысль."
    )

    assert visible == "Первая мысль. Вторая мысль."
    assert segments == [
        ("Первая мысль.", "happy", None),
        ("Вторая мысль.", "sad", None),
    ]


def test_delivery_tag_is_associated_with_its_following_segment() -> None:
    buffer = TaggedSentenceBuffer()
    _, segments = buffer.consume(
        "[delivery:thoughtful]Сначала подумаю. [delivery:normal]Теперь отвечу."
    )

    assert segments == [
        ("Сначала подумаю.", "neutral", "thoughtful"),
        ("Теперь отвечу.", "neutral", "normal"),
    ]

def test_split_tag_and_emotion_change() -> None:
    buffer = TaggedSentenceBuffer()
    first_visible, first = buffer.consume("Обычный текст. [emo")
    second_visible, second = buffer.consume("tion:sad]Грустная новость.")

    assert first_visible == "Обычный текст. "
    assert second_visible == "Грустная новость."
    assert [(text, emotion) for text, emotion, _ in first] == [
        ("Обычный текст.", "neutral")
    ]
    assert [(text, emotion) for text, emotion, _ in second] == [
        ("Грустная новость.", "sad")
    ]


def test_unknown_tag_is_ignored() -> None:
    buffer = TaggedSentenceBuffer()
    visible, emitted = buffer.consume("[emotion:unknown]Привет!")

    assert visible == "Привет!"
    assert emitted == [("Привет!", "neutral", None)]


def test_speech_plan_is_validated_and_clamped() -> None:
    plan = plan_speech(emotion="curious", delivery="bogus", pause_after_ms=99999)

    assert plan.delivery == "thoughtful"
    assert plan.pause_after_ms == 1500
    assert plan.pause_kind == "thinking"
    assert plan.filler_after == "thinking"
    assert isinstance(plan, SegmentSpeech)


def test_delivery_pauses_are_bounded() -> None:
    for delivery, (kind, ms) in DEFAULT_PAUSES.items():
        plan = plan_speech(delivery=delivery)
        assert plan.delivery == delivery
        assert plan.pause_kind == kind
        assert 0 <= plan.pause_after_ms <= 1500


def test_expression_tags_are_removed_and_mapped_to_voice_metadata() -> None:
    buffer = TaggedSentenceBuffer()
    visible, segments = buffer.consume(
        "[expression:determined]Я готова к тесту. "
        "[expression:sassy]Это немного избыточно. "
        "[expression:thoughtful]Давай подумаем."
    )

    assert visible == "Я готова к тесту. Это немного избыточно. Давай подумаем."
    result = segments + buffer.flush()
    assert result == [
        ("Я готова к тесту.", "confident", "calm"),
        ("Это немного избыточно.", "confident", "excited"),
        ("Давай подумаем.", "curious", "thoughtful"),
    ]


def test_expression_tag_can_be_split_across_llm_tokens() -> None:
    buffer = TaggedSentenceBuffer()
    first_visible, first = buffer.consume("[expres")
    second_visible, second = buffer.consume("sion:sassy]Ого, вот это тест!")

    assert first_visible == ""
    assert second_visible == "Ого, вот это тест!"
    assert first + second + buffer.flush() == [
        ("Ого, вот это тест!", "confident", "excited")
    ]


def test_unknown_expression_tag_is_hidden_and_falls_back_to_neutral() -> None:
    buffer = TaggedSentenceBuffer()
    visible, segments = buffer.consume("[expression:very_specific]Окей.")

    assert visible == "Окей."
    assert segments + buffer.flush() == [("Окей.", "neutral", "normal")]


def test_spoken_hesitation_with_ellipsis_stays_attached_to_following_thought() -> None:
    buffer = TaggedSentenceBuffer()
    visible_parts = []
    segments = []
    for token in (
        "[expression:thoughtful]Нуу...",
        " я бы здесь сначала",
        " посмотрела на причину.",
    ):
        visible, ready = buffer.consume(token)
        visible_parts.append(visible)
        segments.extend(ready)
    segments.extend(buffer.flush())

    assert "".join(visible_parts) == "Нуу... я бы здесь сначала посмотрела на причину."
    assert [text for text, _, _ in segments] == [
        "Нуу... я бы здесь сначала посмотрела на причину."
    ]
