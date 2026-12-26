"""Библиотека готовых голосовых вставок отдельно для каждого профиля голоса."""

import hashlib
import json
import logging
import random
import re
import wave
from dataclasses import dataclass
from pathlib import Path

from companion.voice.speech.models import PauseKind

LOGGER = logging.getLogger(__name__)
DEFAULT_PHRASES_FILE = Path(__file__).with_name("filler_phrases.txt")
KIND_LABELS: dict[str, str] = {
    "thinking": "м-м-м…",
    "hesitation": "э-э…",
    "breath": "вдох",
}


@dataclass(frozen=True)
class FillerPhrase:
    phrase_id: str
    kind: str
    mode: str
    text: str

    @property
    def signature(self) -> str:
        value = "\0".join((self.phrase_id, self.kind, self.mode, self.text))
        return hashlib.sha256(value.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class FillerAudio:
    kind: str
    data: bytes
    sample_rate: int
    label: str
    name: str
    loop: bool = False
    phrase_id: str = ""


def read_filler_phrases(path: Path = DEFAULT_PHRASES_FILE) -> dict[str, FillerPhrase]:
    """Read the editable pipe-separated text catalog (id|kind|mode|text)."""
    phrases: dict[str, FillerPhrase] = {}
    if not path.is_file():
        return phrases
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|", 3)
        if len(parts) != 4:
            raise ValueError(f"Некорректная строка каталога заполнителей: {path}:{line_number}")
        phrase_id, kind, mode, text = (part.strip() for part in parts)
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", phrase_id)
            or kind not in {"thinking", "hesitation"}
            or mode not in {"once", "loop"}
            or not text
        ):
            raise ValueError(f"Некорректная запись каталога заполнителей: {path}:{line_number}")
        if phrase_id in phrases:
            raise ValueError(f"Повторяющийся ID заполнителя '{phrase_id}' в {path}:{line_number}")
        phrases[phrase_id] = FillerPhrase(phrase_id, kind, mode, text)
    return phrases


def _is_nonlexical_vocalization(text: str) -> bool:
    """Allow only the small, explicitly curated set of neutral vocal interjections."""
    normalized = re.sub(r"[\s….,!?;:—–-]+", "", text.lower()).replace("ё", "е")
    if not normalized or len(normalized) > 24:
        return False
    # Hmm/Uh are intentionally synthesized as whole interjections in English.
    # Допускаем протяжное написание из текущего каталога (Hmmmm./Uuh.), а также
    # повторения кириллических вокализаций из ручных legacy-каталогов.
    if re.fullmatch(r"h+m+|u+h+|u+m+", normalized):
        return True
    return bool(re.fullmatch(r"(?:м+|э+|е+|а+|хм+)+", normalized))


class FillerLibrary:
    def __init__(
        self,
        directory: Path,
        phrases_file: Path = DEFAULT_PHRASES_FILE,
        fallback_directory: Path | None = None,
        require_manifest: bool = False,
    ) -> None:
        self._directory = directory
        self._phrases_file = phrases_file
        self._fallback_directory = fallback_directory
        self._require_manifest = require_manifest
        self._variants: dict[str, list[FillerAudio]] = {}
        self._last_used: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        """Refresh assets so newly generated idle-time WAVs become available."""
        self._variants.clear()
        self._last_used.clear()
        try:
            phrases = read_filler_phrases(self._phrases_file)
        except (OSError, UnicodeError, ValueError):
            LOGGER.exception(
                "Не удалось прочитать каталог голосовых заполнителей: %s", self._phrases_file
            )
            return
        manifest: dict[str, str] = {}
        if self._require_manifest:
            manifest_path = self._directory / ".filler-manifest.json"
            try:
                payload = json.loads(manifest_path.read_text(encoding="utf-8"))
                raw_phrases = payload.get("phrases", {}) if isinstance(payload, dict) else {}
                if isinstance(raw_phrases, dict):
                    manifest = {str(key): str(value) for key, value in raw_phrases.items()}
            except (OSError, UnicodeError, ValueError, TypeError):
                LOGGER.debug("Filler manifest is missing or invalid: %s", manifest_path)
                return

        directories = [self._directory]
        if self._fallback_directory is not None:
            directories.append(self._fallback_directory)
        seen_files: set[str] = set()
        for directory in directories:
            if not directory.is_dir():
                continue
            for path in sorted(directory.glob("*.wav")):
                if path.name in seen_files:
                    continue
                seen_files.add(path.name)
                self._load_file(path, phrases, manifest)

    def _load_file(
        self,
        path: Path,
        phrases: dict[str, FillerPhrase],
        manifest: dict[str, str],
    ) -> None:
        phrase = phrases.get(path.stem)
        if phrase is None:
            if self._require_manifest:
                return
            # Only accept the explicit legacy naming scheme. Unknown IDs from an
            # edited catalog must not silently keep playing after being removed.
            legacy = re.fullmatch(r"(thinking|hesitation|breath)_(loop|once)_\d+", path.stem)
            if legacy is None:
                return
            kind, mode = legacy.groups()
            phrase = FillerPhrase(
                phrase_id=path.stem,
                kind=kind,
                mode=mode,
                text=("м-м-м-м-м…" if mode == "loop" else KIND_LABELS[kind]),
            )
        elif self._require_manifest and manifest.get(phrase.phrase_id) != phrase.signature:
            return

        # Pre-recorded assets are strictly technical gap sounds, not semantic utterances.
        # Conversational phrases must be generated by the LLM in the context of its own
        # sentence; replaying a canned clause while waiting sounds disconnected.
        if phrase.mode != "loop" or not _is_nonlexical_vocalization(phrase.text):
            return
        try:
            with wave.open(str(path), "rb") as wav:
                if (
                    wav.getcomptype() != "NONE"
                    or wav.getsampwidth() != 2
                    or wav.getnchannels() != 1
                ):
                    return
                sample_rate = wav.getframerate()
                data = wav.readframes(wav.getnframes())
        except (wave.Error, EOFError, OSError):
            return
        if sample_rate < 8000 or not data:
            return
        self._variants.setdefault(phrase.kind, []).append(
            FillerAudio(
                kind=phrase.kind,
                data=data,
                sample_rate=sample_rate,
                label=KIND_LABELS[phrase.kind],
                name=path.name,
                loop=phrase.mode == "loop",
                phrase_id=phrase.phrase_id,
            )
        )

    def available(self, kind: PauseKind | str) -> bool:
        return bool(self._variants.get(kind))

    def pick(self, kind: PauseKind | str) -> FillerAudio | None:
        variants = self._variants.get(kind)
        if not variants:
            return None
        candidates = [item for item in variants if item.name != self._last_used.get(kind)]
        chosen = random.choice(candidates or variants)
        self._last_used[kind] = chosen.name
        return chosen

    @property
    def stats(self) -> dict[str, int]:
        return {kind: len(self._variants.get(kind, ())) for kind in KIND_LABELS}

    @property
    def directory(self) -> Path:
        return self._directory
