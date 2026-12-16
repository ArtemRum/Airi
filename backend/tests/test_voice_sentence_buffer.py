"""Тесты SentenceBuffer."""

from companion.voice.services.sentence_buffer import SentenceBuffer


def test_splits_by_punctuation() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed("Привет! ") == ["Привет!"]
    assert buffer.feed("Как дела? ") == ["Как дела?"]
    assert buffer.feed("Отлично.\n") == ["Отлично."]


def test_handles_sequential_punctuation_and_quotes() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed('Ок!" ') == ['Ок!"']


def test_decimal_numbers_are_not_split() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed("Число 3") == []
    assert buffer.feed(".14 важно.") == ["Число 3.14 важно."]


def test_abbreviations_are_not_split() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed("И так т.д. и т.п. ") == []
    assert buffer.feed("Давайте продолжим!") == [
        "И так т.д. и т.п. Давайте продолжим!"
    ]


def test_single_initial_is_not_split() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed("Это А") == []
    assert buffer.feed(". Иванов пришёл.") == ["Это А. Иванов пришёл."]


def test_empty_and_whitespace_tokens() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed("") == []
    assert buffer.feed("   ") == []
    assert buffer.flush() == []


def test_flush_returns_unfinished_segment() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed("Нет знака") == []
    assert buffer.flush() == ["Нет знака"]


def test_long_segment_is_split() -> None:
    buffer = SentenceBuffer(max_chars=20)
    segments = buffer.feed("Очень длинное предложение без точки " * 3)
    assert len(segments) >= 2
    assert all(len(segment) <= 40 for segment in segments)


def test_preserves_order() -> None:
    buffer = SentenceBuffer()
    result = []
    for token in ["Раз. ", "Два! ", "Три?"]:
        result.extend(buffer.feed(token))
    result.extend(buffer.flush())
    assert result == ["Раз.", "Два!", "Три?"]


def test_ellipsis_before_lowercase_continuation_stays_in_same_sentence() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed("Нуу...") == []
    assert buffer.feed(" я бы здесь начала с причины. ") == [
        "Нуу... я бы здесь начала с причины."
    ]


def test_ellipsis_before_new_uppercase_sentence_is_a_boundary() -> None:
    buffer = SentenceBuffer()
    assert buffer.feed("Я не уверена... Может быть, позже. ") == [
        "Я не уверена...",
        "Может быть, позже.",
    ]
    assert buffer.flush() == []
