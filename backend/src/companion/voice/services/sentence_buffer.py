"""Разделение потокового текста на законченные смысловые фрагменты."""

_ABBREVIATIONS = (
    "т.д.",
    "т.е.",
    "т.п.",
    "др.",
    "напр.",
    "в.т.",
    "г.",
    "ул.",
    "об.",
    "им.",
    "рис.",
    "e.g.",
    "i.e.",
    "u.s.",
    "mr.",
    "mrs.",
    "dr.",
    "ок.",
)
_CLOSING = "\"'”’)]}"


class SentenceBuffer:
    """Накапливает токены и отдаёт предложения по границам . ! ? и переводу строки."""

    def __init__(self, max_chars: int = 300) -> None:
        self._max_chars = max_chars
        self._buffer = ""

    @property
    def pending(self) -> str:
        return self._buffer

    def feed(self, token: str) -> list[str]:
        if not token:
            return []
        self._buffer += token
        return self._extract(final=False)

    def flush(self) -> list[str]:
        segments = self._extract(final=True)
        remainder = self._buffer.strip()
        self._buffer = ""
        if not remainder:
            return segments
        segments.append(remainder)
        return segments

    def _extract(self, *, final: bool) -> list[str]:
        segments: list[str] = []
        while self._buffer:
            end = self._find_boundary(final=final)
            if end is None:
                break
            segment = self._buffer[:end].strip()
            self._buffer = self._buffer[end:].lstrip()
            if segment:
                segments.append(segment)

        while len(self._buffer) > self._max_chars:
            # защита от бесконечно растущего фрагмента без пунктуации
            split_at = self._buffer.rfind(" ", 0, self._max_chars)
            if split_at <= 0:
                split_at = self._max_chars
            segment = self._buffer[:split_at].strip()
            self._buffer = self._buffer[split_at:].lstrip()
            if segment:
                segments.append(segment)
        return segments

    def _find_boundary(self, *, final: bool) -> int | None:
        text = self._buffer
        for index, char in enumerate(text):
            if char == "\n":
                return index + 1

            if char in "!?":
                end = index + 1
                while end < len(text) and text[end] in _CLOSING:
                    end += 1
                if final or end == len(text) or text[end].isspace():
                    return end
                continue

            if char != ".":
                continue
            if index > 0 and text[index - 1] == ".":
                # The first dot in a run already handled the full ellipsis.
                continue

            # An ellipsis often marks hesitation inside one spoken thought:
            # «Нуу... я бы выбрала другой вариант». Do not turn the vocal
            # hesitation into a separate TTS segment when the continuation is lowercase.
            if index + 1 < len(text) and text[index + 1] == ".":
                run_end = index + 1
                while run_end < len(text) and text[run_end] == ".":
                    run_end += 1
                if run_end == len(text) and not final:
                    return None  # wait for the continuation after the ellipsis
                next_word = run_end
                while next_word < len(text) and text[next_word].isspace():
                    next_word += 1
                if next_word >= len(text) and not final:
                    return None
                if next_word < len(text) and text[next_word].islower():
                    continue
                if final or next_word < len(text):
                    end = run_end
                    while end < len(text) and text[end] in _CLOSING:
                        end += 1
                    return end
                continue

            preceding = text[index - 1] if index > 0 else ""
            following = text[index + 1] if index + 1 < len(text) else None
            lowered = text[: index + 1].lower()

            if any(
                lowered.endswith(abbr)
                and (len(lowered) == len(abbr) or not lowered[-len(abbr) - 1].isalpha())
                for abbr in _ABBREVIATIONS
            ):
                continue
            if preceding.isdigit() and following is not None and following.isdigit():
                continue
            if preceding.isdigit() and following is None and not final:
                continue  # возможно десятичное число, ждём следующий токен
            if (
                preceding.isalpha()
                and index >= 2
                and text[index - 2].isspace()
                and not final
            ):
                continue  # инициал / сокращение из одной буквы

            end = index + 1
            while end < len(text) and text[end] in _CLOSING:
                end += 1
            if final or end == len(text) or text[end].isspace():
                return end
        return None
