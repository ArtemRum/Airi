"""HTTP bridge to qwentts.cpp GGUF runtimes.

`/stream` uses Base + a persisted VoiceRef for consistent speaker identity.
`/design` switches to VoiceDesign for creating/editing reference samples.
Only one native model context is kept loaded at a time to limit memory use.
"""

from __future__ import annotations

import gc
import base64
import hashlib
import io
import json
import logging
import os
import re
import shutil
import threading
import tempfile
import time
import wave
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import numpy as np

LOGGER = logging.getLogger("airi.qwen_ggml")
RUNTIME_DIR = Path(__file__).resolve().parent
PROJECT_DIR = RUNTIME_DIR.parent
DEFAULT_MODEL_DIR = PROJECT_DIR / "backend/data/models/voice/qwen3-tts-gguf"
DEFAULT_PROFILE_DIR = PROJECT_DIR / "backend/data/models/voice/profiles"
DEFAULT_FILLER_DIR = PROJECT_DIR / "backend/data/models/voice/fillers"
DEFAULT_FILLER_PHRASES_FILE = (
    PROJECT_DIR / "backend/src/companion/voice/speech/filler_phrases.txt"
)


def _runtime_path(value: str | Path) -> Path:
    """Resolve relative paths against this script, not the current directory."""
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = RUNTIME_DIR / path
    return path.resolve()


MODEL_DIR = _runtime_path(os.environ.get("QWEN_TTS_MODEL_DIR", str(DEFAULT_MODEL_DIR)))
PROFILE_DIR = _runtime_path(
    os.environ.get("QWEN_TTS_VOICE_PROFILES_DIR", str(DEFAULT_PROFILE_DIR))
)
FILLER_DIR = _runtime_path(os.environ.get("QWEN_TTS_FILLERS_DIR", str(DEFAULT_FILLER_DIR)))
FILLER_PHRASES_FILE = _runtime_path(
    os.environ.get("QWEN_TTS_FILLER_PHRASES_FILE", str(DEFAULT_FILLER_PHRASES_FILE))
)
FILLER_RUNTIME_IDLE_SECONDS = max(0.0, float(os.environ.get("QWEN_TTS_FILLER_IDLE_SECONDS", "10")))
BACKEND = os.environ.get("QWEN_TTS_BACKEND", "vulkan").strip().lower()
LIBRARY_PATH = _runtime_path(
    os.environ.get("QWEN_TTS_LIBRARY_PATH", str(RUNTIME_DIR / "libqwen-abi5-vulkan.so"))
)
USE_FA = os.environ.get("QWEN_TTS_USE_FA", "true").strip().lower() in {
    "1", "true", "yes", "on"
}
CPU_THREADS = max(1, int(os.environ.get("QWEN_TTS_CPU_THREADS", "6")))
MAX_NEW_TOKENS = max(16, int(os.environ.get("QWEN_TTS_MAX_NEW_TOKENS", "256")))
DEFAULT_PROFILE_ID = os.environ.get("QWEN_TTS_DEFAULT_VOICE_PROFILE", "standard").strip()
HOST = os.environ.get("QWEN_TTS_HOST", "127.0.0.1")
PORT = int(os.environ.get("QWEN_TTS_PORT", "8765"))
MAX_REQUEST_BYTES = 128 * 1024
MAX_PROFILE_REQUEST_BYTES = 17 * 1024 * 1024

_tts: Any | None = None
_runtime_mode: str | None = None
_talker_path: Path | None = None
_codec_path: Path | None = None
_QwenTTS: Any | None = None
_load_voice_ref: Any | None = None
_save_voice_ref: Any | None = None
_voice_refs: dict[str, tuple[Any, str, str]] = {}
_synthesis_lock = threading.Lock()
_request_state_lock = threading.Lock()
_user_requests_pending = 0
_last_user_activity = time.monotonic()


def _find_model(filename: str, explicit_env: str) -> Path:
    explicit = os.environ.get(explicit_env)
    if explicit:
        path = _runtime_path(explicit)
        if not path.is_file():
            raise FileNotFoundError(f"{explicit_env} points to a missing file: {path}")
        return path
    matches = sorted(MODEL_DIR.rglob(filename)) if MODEL_DIR.is_dir() else []
    if not matches:
        raise FileNotFoundError(f"Не найдена модель {filename} внутри {MODEL_DIR}")
    if len(matches) > 1:
        LOGGER.warning("Found multiple copies of %s; using %s", filename, matches[0])
    return matches[0]


def _load_binding() -> None:
    global _QwenTTS, _load_voice_ref, _save_voice_ref
    if _QwenTTS is not None and _load_voice_ref is not None and _save_voice_ref is not None:
        return
    try:
        from qwentts_cpp_cpu import QwenTTS, load_voice_ref, save_voice_ref
    except ImportError:
        try:
            from qwentts_cpp import QwenTTS, load_voice_ref, save_voice_ref
        except ImportError as exc:
            raise RuntimeError(
                "Не найден qwentts.cpp Python binding. Запустите сервис через окружение, "
                "в котором доступны QwenTTS и load_voice_ref."
            ) from exc
    _QwenTTS = QwenTTS
    _load_voice_ref = load_voice_ref
    _save_voice_ref = save_voice_ref


def _profile_id(value: object) -> str:
    profile_id = str(value or DEFAULT_PROFILE_ID).strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", profile_id):
        raise ValueError("invalid_voice_profile_id")
    return profile_id


def _load_voice_profile(profile_id: str) -> tuple[Any, str]:
    profile_path = PROFILE_DIR / profile_id
    metadata_path = profile_path / "metadata.json"
    speaker_path = profile_path / "speaker.spk"
    rvq_path = profile_path / "speaker.rvq"
    for required in (metadata_path, speaker_path, rvq_path):
        if not required.is_file():
            raise FileNotFoundError(
                f"Профиль голоса '{profile_id}' неполный: отсутствует {required}"
            )

    # The same profile ID can be overwritten with a newly designed voice.
    # Validate the on-disk signature before returning a cached VoiceRef.
    signature = _voice_profile_signature(profile_id)
    cached = _voice_refs.get(profile_id)
    if cached is not None and cached[2] == signature:
        return cached[0], cached[1]

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    num_codebooks = int(metadata.get("num_codebooks", 0))
    reference_text = str(metadata.get("reference_text", "")).strip()
    if num_codebooks <= 0 or not reference_text:
        raise ValueError(f"Некорректный metadata.json в профиле '{profile_id}'")

    _load_binding()
    voice_ref = _load_voice_ref(
        str(speaker_path), str(rvq_path), num_codebooks
    )
    cached = (voice_ref, reference_text, signature)
    _voice_refs[profile_id] = cached
    return voice_ref, reference_text


def _load_runtime(mode: str) -> None:
    """Switch the single loaded native context between Base and VoiceDesign."""
    global _tts, _runtime_mode, _talker_path, _codec_path
    if mode not in {"base", "design"}:
        raise ValueError(f"Unsupported Qwen runtime mode: {mode}")
    if _tts is not None and _runtime_mode == mode:
        return

    _load_binding()
    previous = _tts
    _tts = None
    _runtime_mode = None
    _talker_path = None
    _voice_refs.clear()
    if previous is not None:
        previous.close()
        del previous
        gc.collect()

    filename = (
        "qwen-talker-1.7b-base-Q4_K_M.gguf"
        if mode == "base"
        else "qwen-talker-1.7b-voicedesign-Q4_K_M.gguf"
    )
    talker_env = (
        "QWEN_TTS_TALKER_PATH"
        if mode == "base"
        else "QWEN_TTS_DESIGN_TALKER_PATH"
    )
    _talker_path = _find_model(filename, talker_env)
    _codec_path = _find_model("qwen-tokenizer-12hz-Q4_K_M.gguf", "QWEN_TTS_CODEC_PATH")

    kwargs: dict[str, object] = {
        "talker_path": str(_talker_path),
        "codec_path": str(_codec_path),
        "use_fa": USE_FA,
    }
    if BACKEND == "vulkan":
        if not LIBRARY_PATH.is_file():
            raise FileNotFoundError(f"Vulkan library not found: {LIBRARY_PATH}")
        kwargs["library_path"] = str(LIBRARY_PATH)
    elif BACKEND == "cpu":
        kwargs["cpu_threads"] = CPU_THREADS
    else:
        raise ValueError("QWEN_TTS_BACKEND must be 'vulkan' or 'cpu'")

    candidate = _QwenTTS(**kwargs)
    _tts = candidate
    _runtime_mode = mode
    LOGGER.info(
        "Qwen GGUF ready: mode=%s backend=%s fa=%s talker=%s codec=%s",
        mode, BACKEND, USE_FA, _talker_path, _codec_path,
    )


def load_runtime(mode: str = "base") -> None:
    """Load Base by default and validate the default speaker profile."""
    with _synthesis_lock:
        _load_runtime(mode)
        if mode == "base":
            _load_voice_profile(_profile_id(DEFAULT_PROFILE_ID))


def _unload_runtime() -> None:
    """Release the single native context; the next request loads it again."""
    global _tts, _runtime_mode, _talker_path, _codec_path
    previous = _tts
    _tts = None
    _runtime_mode = None
    _talker_path = None
    _codec_path = None
    _voice_refs.clear()
    if previous is not None:
        previous.close()
        del previous
    gc.collect()



def _mark_user_request_started() -> None:
    global _user_requests_pending, _last_user_activity
    with _request_state_lock:
        _user_requests_pending += 1
        _last_user_activity = time.monotonic()


def _mark_user_request_finished() -> None:
    global _user_requests_pending, _last_user_activity
    with _request_state_lock:
        _user_requests_pending = max(0, _user_requests_pending - 1)
        _last_user_activity = time.monotonic()


def _runtime_is_idle() -> bool:
    with _request_state_lock:
        return (
            _user_requests_pending == 0
            and time.monotonic() - _last_user_activity >= FILLER_RUNTIME_IDLE_SECONDS
        )


def _read_filler_catalog() -> list[dict[str, str]]:
    if not FILLER_PHRASES_FILE.is_file():
        raise FileNotFoundError(f"Не найден каталог фраз заполнителей: {FILLER_PHRASES_FILE}")
    phrases: list[dict[str, str]] = []
    seen: set[str] = set()
    for line_number, raw in enumerate(FILLER_PHRASES_FILE.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|", 3)
        if len(parts) != 4:
            raise ValueError(f"Некорректная строка каталога фраз: {FILLER_PHRASES_FILE}:{line_number}")
        phrase_id, kind, mode, text = (part.strip() for part in parts)
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", phrase_id)
            or phrase_id in seen
            or kind not in {"thinking", "hesitation"}
            or mode not in {"once", "loop"}
            or not text
        ):
            raise ValueError(f"Некорректная запись каталога фраз: {FILLER_PHRASES_FILE}:{line_number}")
        seen.add(phrase_id)
        phrases.append({"id": phrase_id, "kind": kind, "mode": mode, "text": text})
    return phrases


def _valid_voice_profiles() -> list[tuple[str, dict[str, Any]]]:
    profiles: list[tuple[str, dict[str, Any]]] = []
    if not PROFILE_DIR.is_dir():
        return profiles
    for directory in sorted(PROFILE_DIR.iterdir()):
        if not directory.is_dir() or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", directory.name):
            continue
        try:
            metadata = json.loads((directory / "metadata.json").read_text(encoding="utf-8"))
            if not all((directory / name).is_file() for name in ("speaker.spk", "speaker.rvq")):
                continue
            if int(metadata.get("num_codebooks", 0)) <= 0 or not str(metadata.get("reference_text", "")).strip():
                continue
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            LOGGER.warning("Skipping invalid voice profile directory: %s", directory)
            continue
        profiles.append((directory.name, metadata))
    return profiles


def _decode_reference_wav(reference_wav: bytes) -> np.ndarray:
    """Decode and validate the exact mono PCM16/24 kHz VoiceDesign sample."""
    try:
        with wave.open(io.BytesIO(reference_wav), "rb") as wav:
            channels = wav.getnchannels()
            sample_rate = wav.getframerate()
            sample_width = wav.getsampwidth()
            compression = wav.getcomptype()
            frame_count = wav.getnframes()
            if (
                channels != 1
                or sample_rate != 24000
                or sample_width != 2
                or compression != "NONE"
            ):
                raise ValueError(
                    "Ожидается PCM16 WAV mono 24000 Hz; "
                    f"получено channels={channels}, rate={sample_rate}, "
                    f"sample_width={sample_width}, compression={compression}."
                )
            duration = frame_count / sample_rate
            if not 2.0 <= duration <= 20.0:
                raise ValueError(
                    f"Эталонная запись должна длиться от 2 до 20 секунд; получено {duration:.2f}."
                )
            raw = wav.readframes(frame_count)
    except (wave.Error, EOFError) as exc:
        raise ValueError(f"Некорректный WAV-файл: {exc}") from exc

    audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if audio.size != frame_count:
        raise ValueError("Эталонная WAV-запись обрезана.")
    if not audio.size or float(np.max(np.abs(audio))) < 0.005:
        raise ValueError("Эталонная запись пустая или практически бесшумная.")
    return np.ascontiguousarray(audio, dtype=np.float32)


def _create_voice_profile_from_wav(
    *,
    profile_id: str,
    name: str,
    description: str,
    reference_text: str,
    reference_wav: bytes,
) -> dict[str, str]:
    """Extract and atomically persist a Base VoiceRef from an approved WAV.

    Caller must hold ``_synthesis_lock`` and have loaded the Base runtime.
    """
    profile_id = _profile_id(profile_id)
    name = name.strip()
    description = description.strip()
    reference_text = reference_text.strip()
    if not name or len(name) > 80:
        raise ValueError("Имя профиля должно содержать от 1 до 80 символов.")
    if len(description) < 3 or len(description) > 2000:
        raise ValueError("Описание голоса должно содержать от 3 до 2000 символов.")
    if not reference_text or len(reference_text) > 500:
        raise ValueError("Текст эталонной записи должен содержать от 1 до 500 символов.")
    if _tts is None or _runtime_mode != "base":
        raise RuntimeError("Base runtime is not loaded.")
    if _save_voice_ref is None:
        _load_binding()
    if _save_voice_ref is None:
        raise RuntimeError("qwentts.cpp save_voice_ref binding is unavailable.")

    PROFILE_DIR.mkdir(parents=True, exist_ok=True)
    destination = PROFILE_DIR / profile_id
    if destination.exists():
        raise FileExistsError(f"Профиль с ID '{profile_id}' уже существует.")

    audio = _decode_reference_wav(reference_wav)
    voice_ref = _tts.extract_voice_ref(audio)
    staging = Path(tempfile.mkdtemp(prefix=f".{profile_id}-", dir=PROFILE_DIR))
    try:
        (staging / "reference.wav").write_bytes(reference_wav)
        (staging / "reference.txt").write_text(reference_text + "\n", encoding="utf-8")
        _save_voice_ref(
            voice_ref,
            staging / "speaker.spk",
            staging / "speaker.rvq",
        )
        metadata = {
            "profile_id": profile_id,
            "name": name,
            "description": description,
            "reference_text": reference_text,
            "sample_rate": 24000,
            "num_codebooks": int(voice_ref.num_codebooks),
            "speaker_embedding_shape": list(voice_ref.ref_spk_emb.shape),
            "ref_codes_shape": list(voice_ref.ref_codes.shape),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "runtime": "qwentts.cpp",
            "talker": _talker_path.name if _talker_path else "qwen-talker-1.7b-base-Q4_K_M.gguf",
        }
        (staging / "metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        staging.rename(destination)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    _voice_refs.pop(profile_id, None)
    LOGGER.info("Created Base voice profile '%s' (%s)", profile_id, name)
    return {"id": profile_id, "name": name}


def _voice_profile_signature(profile_id: str) -> str:
    profile_dir = PROFILE_DIR / profile_id
    digest = hashlib.sha256()
    for filename in ("metadata.json", "speaker.spk", "speaker.rvq"):
        path = profile_dir / filename
        digest.update(filename.encode("utf-8"))
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _phrase_signature(phrase: dict[str, str]) -> str:
    value = "\0".join((phrase["id"], phrase["kind"], phrase["mode"], phrase["text"]))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _write_json_atomic(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def _prepare_profile_filler_dir(
    profile_id: str,
    phrases: list[dict[str, str]],
) -> Path:
    """Keep only phrase WAVs matching this profile and each phrase's current text."""
    directory = FILLER_DIR / profile_id
    directory.mkdir(parents=True, exist_ok=True)

    # Profile replacement invalidates every WAV because the speaker identity changed.
    profile_signature = _voice_profile_signature(profile_id)
    profile_marker = directory / ".voice-profile-signature"
    existing_profile_signature = (
        profile_marker.read_text(encoding="ascii").strip()
        if profile_marker.is_file()
        else ""
    )
    if existing_profile_signature != profile_signature:
        for path in directory.glob("*.wav"):
            path.unlink(missing_ok=True)
        (directory / ".filler-manifest.json").unlink(missing_ok=True)
        profile_marker.write_text(profile_signature + "\n", encoding="ascii")

    # Catalog edits are tracked per phrase. Adding one new phrase must not force
    # every existing profile to regenerate its entire library.
    current_signatures = {phrase["id"]: _phrase_signature(phrase) for phrase in phrases}
    manifest_path = directory / ".filler-manifest.json"
    try:
        manifest_payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        previous = manifest_payload.get("phrases", {}) if isinstance(manifest_payload, dict) else {}
        if not isinstance(previous, dict):
            previous = {}
        previous_signatures = {str(key): str(value) for key, value in previous.items()}
    except (OSError, UnicodeError, ValueError, TypeError):
        previous_signatures = {}

    for path in directory.glob("*.wav"):
        expected = current_signatures.get(path.stem)
        if expected is None or previous_signatures.get(path.stem) != expected:
            path.unlink(missing_ok=True)

    _write_json_atomic(
        manifest_path,
        {"version": 1, "phrases": current_signatures},
    )
    return directory


def _make_loopable(samples: object, sample_rate: int, crossfade_ms: int = 120) -> np.ndarray:
    """Trim attacks/releases, keep a stable voiced region, then crossfade its seam.

    Repeating a whole TTS utterance repeats its consonant/onset every cycle. A loop
    should instead contain the sustained middle of the vocalization, with the seam
    blended before it reaches the browser's AudioBufferSourceNode.loop boundary.
    """
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    audio = np.nan_to_num(audio, nan=0.0, posinf=1.0, neginf=-1.0)
    if sample_rate < 8000 or audio.size < int(sample_rate * 0.18):
        raise ValueError("Голосовая вставка слишком короткая для зацикливания")
    peak = float(np.max(np.abs(audio)))
    if peak < 1e-4:
        raise ValueError("Qwen сгенерировал практически тишину")

    frame = max(1, int(sample_rate * 0.02))  # 20 ms energy windows

    def frame_rms(values: np.ndarray) -> np.ndarray:
        count = int(np.ceil(values.size / frame))
        padded = np.pad(values, (0, count * frame - values.size))
        blocks = padded.reshape(count, frame)
        return np.sqrt(np.mean(np.square(blocks), axis=1) + 1e-12)

    # First remove silence and breath noise around the actual voiced material.
    rms = frame_rms(audio)
    active = np.flatnonzero(rms >= max(float(rms.max()) * 0.08, 0.0015))
    if active.size:
        start = max(0, int(active[0]) * frame - frame)
        end = min(audio.size, (int(active[-1]) + 1) * frame + frame)
        audio = audio[start:end]

    # Then prefer the longest sustained/high-energy region, excluding the attack
    # and release where the voice usually changes level or closes the sound.
    rms = frame_rms(audio)
    stable = rms >= max(float(rms.max()) * 0.48, 0.003)
    runs: list[tuple[int, int]] = []
    run_start: int | None = None
    for index, is_stable in enumerate(stable.tolist() + [False]):
        if is_stable and run_start is None:
            run_start = index
        elif not is_stable and run_start is not None:
            runs.append((run_start, index))
            run_start = None
    if runs:
        stable_start, stable_end = max(runs, key=lambda item: item[1] - item[0])
        stable_start = max(0, stable_start * frame - frame // 2)
        stable_end = min(audio.size, stable_end * frame + frame // 2)
        candidate = audio[stable_start:stable_end]
        if candidate.size >= int(sample_rate * 0.20):
            audio = candidate

    # A long phrase is unnecessary for an idle sound; keep a compact steady loop.
    max_frames = int(sample_rate * 0.95)
    if audio.size > max_frames:
        center = audio.size // 2
        half = max_frames // 2
        audio = audio[center - half : center + (max_frames - half)]

    # Remove a small DC offset before matching the tail to the head.
    audio = audio - float(np.mean(audio))
    fade = min(int(sample_rate * crossfade_ms / 1000), audio.size // 4)
    if fade < 8:
        raise ValueError(
            "Устойчивый участок голоса слишком короткий для плавной петли"
        )
    alpha = np.linspace(0.0, 1.0, fade, dtype=np.float32)
    seam = audio[-fade:] * (1.0 - alpha) + audio[:fade] * alpha
    loop = np.concatenate((audio[fade:-fade], seam)).astype(np.float32, copy=False)
    if loop.size < int(sample_rate * 0.15):
        raise ValueError("После подготовки петля стала слишком короткой")
    return loop


def _write_filler_wav(path: Path, samples: object, sample_rate: int) -> None:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not audio.size or sample_rate < 8000:
        raise ValueError("Qwen вернул некорректное аудио для заполнителя")
    audio = np.nan_to_num(audio, nan=0.0, posinf=1.0, neginf=-1.0)
    pcm = (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
    temporary = path.with_suffix(".wav.tmp")
    with wave.open(str(temporary), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm)
    temporary.replace(path)


def _is_valid_filler_wav(path: Path) -> bool:
    try:
        with wave.open(str(path), "rb") as wav:
            return (
                wav.getcomptype() == "NONE"
                and wav.getnchannels() == 1
                and wav.getsampwidth() == 2
                and wav.getframerate() >= 8000
                and wav.getnframes() > 0
            )
    except (wave.Error, EOFError, OSError):
        return False


def _generate_next_filler() -> dict[str, object]:
    """Generate exactly one missing phrase for one profile during a genuinely idle gap."""
    if not _runtime_is_idle():
        return {"status": "busy"}
    if not _synthesis_lock.acquire(blocking=False):
        return {"status": "busy"}
    try:
        if not _runtime_is_idle():
            return {"status": "busy"}
        _load_runtime("base")
        phrases = _read_filler_catalog()
        profiles = _valid_voice_profiles()
        if not phrases or not profiles:
            return {"status": "complete", "completed": 0, "total": 0}
        total = len(phrases) * len(profiles)
        candidates: list[tuple[int, str, Path, dict[str, str]]] = []
        completed = 0

        # Fill every voice profile fairly. Without this, a large standard bank
        # could starve a newly-created custom voice for dozens of generations.
        for profile_id, _metadata in profiles:
            directory = _prepare_profile_filler_dir(profile_id, phrases)
            valid_files = {
                path.stem
                for path in directory.glob("*.wav")
                if path.is_file() and _is_valid_filler_wav(path)
            }
            valid_phrase_ids = {
                phrase["id"] for phrase in phrases if phrase["id"] in valid_files
            }
            completed += len(valid_phrase_ids)
            missing = next(
                (phrase for phrase in phrases if phrase["id"] not in valid_phrase_ids),
                None,
            )
            if missing is not None:
                candidates.append((len(valid_phrase_ids), profile_id, directory, missing))

        if not candidates:
            return {"status": "complete", "completed": completed, "total": total}

        _completed_for_profile, profile_id, directory, phrase = min(
            candidates, key=lambda item: (item[0], item[1])
        )
        voice_ref, reference_text = _load_voice_profile(profile_id)
        # Stable seed per profile + phrase; retries produce the same rendition.
        seed_raw = hashlib.sha256(f"{profile_id}:{phrase['id']}".encode("utf-8")).digest()
        seed = int.from_bytes(seed_raw[:4], "little") & 0x7FFFFFFF
        audio, sample_rate = _tts.synthesize(
            text=phrase["text"],
            # Hmm / Uh are common neutral English disfluencies. The Base VoiceRef
            # still supplies the timbre of the selected Russian-described profile.
            lang="English",
            ref_spk_emb=voice_ref.ref_spk_emb,
            ref_codes=voice_ref.ref_codes,
            ref_text=reference_text,
            seed=seed,
            max_new_tokens=128,
        )
        if phrase["mode"] == "loop":
            audio = _make_loopable(audio, int(sample_rate))
        _write_filler_wav(directory / f"{phrase['id']}.wav", audio, int(sample_rate))
        completed += 1
        LOGGER.info(
            "Generated voice filler: profile=%s phrase=%s (%s/%s)",
            profile_id, phrase["id"], completed, total,
        )
        return {
            "status": "generated",
            "profile_id": profile_id,
            "phrase_id": phrase["id"],
            "completed": completed,
            "total": total,
        }
    finally:
        _synthesis_lock.release()


def _to_pcm16(samples: object, volume: float) -> bytes:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    if not audio.size:
        return b""
    audio = np.nan_to_num(audio, nan=0.0, posinf=1.0, neginf=-1.0)
    if volume != 1.0:
        audio = audio * volume
    return (np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


class QwenHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "AiriQwenGGUF/0.2"

    def log_message(self, fmt: str, *args: object) -> None:
        LOGGER.info("%s - %s", self.address_string(), fmt % args)

    def _json(self, status: int, payload: dict[str, object]) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Connection", "close")
        self.close_connection = True
        self.end_headers()
        self.wfile.write(raw)

    def _is_trusted(self) -> bool:
        """Сервис вызывает только backend: браузерные запросы и чужой Host отклоняются."""
        host = urlsplit(f"//{self.headers.get('Host', '')}").hostname
        return host in {"127.0.0.1", "localhost", "::1", HOST} and "Origin" not in self.headers

    def do_GET(self) -> None:  # noqa: N802
        if not self._is_trusted():
            self._json(403, {"error": "forbidden"})
            return
        if self.path == "/profiles":
            valid_profiles = _valid_voice_profiles()
            # Opening voice settings also reconciles each profile's filler cache. If
            # a custom profile was replaced under the same ID, stale audio is removed
            # before the next chat can pick it from the backend's in-memory library.
            profiles = []
            try:
                catalog = _read_filler_catalog()
            except (OSError, UnicodeError, ValueError) as exc:
                LOGGER.warning("Cannot reconcile filler catalog while listing profiles: %s", exc)
                catalog = None
            for profile_id, metadata in valid_profiles:
                if catalog is not None:
                    _prepare_profile_filler_dir(profile_id, catalog)
                profiles.append(
                    {"id": profile_id, "name": str(metadata.get("name") or profile_id)}
                )
            self._json(200, {"profiles": profiles, "default_profile": DEFAULT_PROFILE_ID})
            return
        if self.path != "/health":
            self._json(404, {"error": "not_found"})
            return
        self._json(
            200,
            {
                "status": "ok",
                "model_loaded": _tts is not None,
                "backend": BACKEND,
                "use_fa": USE_FA,
                "mode": _runtime_mode,
                "talker": str(_talker_path) if _talker_path else None,
                "codec": str(_codec_path) if _codec_path else None,
                "library": str(LIBRARY_PATH) if BACKEND == "vulkan" else None,
                "default_voice_profile": DEFAULT_PROFILE_ID,
                "voice_profiles_dir": str(PROFILE_DIR),
                "fillers_dir": str(FILLER_DIR),
            },
        )

    def do_POST(self) -> None:  # noqa: N802
        content_type = self.headers.get("Content-Type", "").split(";")[0].strip().lower()
        if not self._is_trusted() or content_type != "application/json":
            self._json(403, {"error": "forbidden"})
            return
        if self.path == "/unload":
            # Выгрузка только при отсутствии активных запросов: если идёт синтез
            # или генерация филлера, модель останется загруженной до следующей попытки.
            if not _synthesis_lock.acquire(blocking=False):
                self._json(409, {"status": "busy"})
                return
            try:
                with _request_state_lock:
                    pending = _user_requests_pending
                if pending:
                    self._json(409, {"status": "busy"})
                    return
                if _tts is None:
                    self._json(200, {"status": "idle"})
                    return
                _unload_runtime()
                LOGGER.info("Qwen GGUF model unloaded to free memory")
                self._json(200, {"status": "unloaded"})
            except Exception:
                LOGGER.exception("Could not unload Qwen runtime")
                self._json(503, {"error": "unload_failed"})
            finally:
                _synthesis_lock.release()
            return
        if self.path == "/profiles/create":
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_PROFILE_REQUEST_BYTES:
                    self._json(413, {"error": "invalid_profile_request_size"})
                    return
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ValueError("request body must be a JSON object")
                reference_b64 = str(payload.get("reference_wav_base64", ""))
                if not reference_b64:
                    raise ValueError("reference_wav_base64 is required")
                reference_wav = base64.b64decode(reference_b64, validate=True)
                if len(reference_wav) > 12 * 1024 * 1024:
                    self._json(413, {"error": "reference_wav_too_large"})
                    return
                profile_id = _profile_id(payload.get("profile_id"))
                name = str(payload.get("name", ""))
                description = str(payload.get("description", ""))
                reference_text = str(payload.get("reference_text", ""))
            except (ValueError, TypeError, json.JSONDecodeError) as exc:
                self._json(400, {"error": f"invalid_request: {exc}"})
                return

            _mark_user_request_started()
            if not _synthesis_lock.acquire(blocking=False):
                _mark_user_request_finished()
                self._json(409, {"status": "busy", "error": "qwen_runtime_busy"})
                return
            try:
                _load_runtime("base")
                created = _create_voice_profile_from_wav(
                    profile_id=profile_id,
                    name=name,
                    description=description,
                    reference_text=reference_text,
                    reference_wav=reference_wav,
                )
                self._json(201, created)
            except FileExistsError as exc:
                self._json(409, {"error": str(exc)})
            except (ValueError, OSError) as exc:
                self._json(422, {"error": str(exc)})
            except Exception as exc:
                LOGGER.exception("Could not create voice profile '%s'", profile_id)
                self._json(503, {"error": f"voice_profile_creation_failed: {exc}"})
            finally:
                _synthesis_lock.release()
                _mark_user_request_finished()
            return
        if self.path == "/maintenance/generate-next":
            result = _generate_next_filler()
            status = 409 if result.get("status") == "busy" else 200
            self._json(status, result)
            return
        if self.path not in {"/stream", "/design"}:
            self._json(404, {"error": "not_found"})
            return
        mode = "base" if self.path == "/stream" else "design"

        try:
            length = int(self.headers.get("Content-Length", "0"))
            if length <= 0 or length > MAX_REQUEST_BYTES:
                self._json(413, {"error": "invalid_request_size"})
                return
            payload = json.loads(self.rfile.read(length))
            if not isinstance(payload, dict):
                raise ValueError("request body must be a JSON object")
            text = str(payload.get("text", "")).strip()
            if not text or len(text) > 2000:
                self._json(422, {"error": "text_must_contain_1_to_2000_characters"})
                return
            language = str(payload.get("language", "Russian")).strip()
            if not language or len(language) > 64:
                self._json(422, {"error": "language_must_contain_1_to_64_characters"})
                return
            volume = float(payload.get("volume", 1.0))
            if not 0.0 <= volume <= 2.0:
                self._json(422, {"error": "volume_out_of_range"})
                return
            seed = payload.get("seed")
            seed_value = int(seed) if seed is not None else 42
            max_new_tokens = int(payload.get("max_new_tokens", MAX_NEW_TOKENS))
            max_new_tokens = max(16, min(max_new_tokens, 2048))
            profile_id = _profile_id(payload.get("profile_id")) if mode == "base" else None
            instruct = str(payload.get("instruct", "")).strip()[:4000]
            if mode == "design" and not instruct:
                self._json(422, {"error": "instruct_is_required_for_voice_design"})
                return
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            self._json(400, {"error": f"invalid_request: {exc}"})
            return

        iterator = None
        lock_acquired = False
        _mark_user_request_started()
        try:
            # One model context at a time. Switching modes unloads the previous Talker.
            _synthesis_lock.acquire()
            lock_acquired = True
            _load_runtime(mode)

            kwargs: dict[str, object] = {
                "text": text,
                "lang": language,
                "max_new_tokens": max_new_tokens,
            }
            if seed_value is not None:
                kwargs["seed"] = seed_value

            if mode == "design":
                kwargs["instruct"] = instruct
            else:
                voice_ref, reference_text = _load_voice_profile(profile_id or DEFAULT_PROFILE_ID)
                kwargs.update(
                    ref_spk_emb=voice_ref.ref_spk_emb,
                    ref_codes=voice_ref.ref_codes,
                    ref_text=reference_text,
                )

            iterator = iter(_tts.stream(**kwargs))
            first = next(iterator, None)
            if first is None:
                _synthesis_lock.release()
                lock_acquired = False
                _mark_user_request_finished()
                self._json(500, {"error": "qwen_returned_no_audio"})
                return
            first_chunk, sample_rate = first
            sample_rate = int(sample_rate)
            if sample_rate < 8000:
                _synthesis_lock.release()
                lock_acquired = False
                _mark_user_request_finished()
                self._json(500, {"error": "invalid_sample_rate"})
                return
        except Exception as exc:
            if lock_acquired:
                _synthesis_lock.release()
                lock_acquired = False
            LOGGER.exception("Qwen failed before first audio chunk (mode=%s)", mode)
            _mark_user_request_finished()
            self._json(503, {"error": f"synthesis_failed: {exc}"})
            return

        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Transfer-Encoding", "chunked")
        self.send_header("X-Sample-Rate", str(sample_rate))
        self.send_header("X-Audio-Format", "pcm_s16le")
        self.send_header("X-TTS-Mode", mode)
        if profile_id:
            self.send_header("X-Voice-Profile", profile_id)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

        def write_chunk(data: bytes) -> None:
            if not data:
                return
            self.wfile.write(f"{len(data):X}\r\n".encode("ascii"))
            self.wfile.write(data)
            self.wfile.write(b"\r\n")
            self.wfile.flush()

        try:
            write_chunk(_to_pcm16(first_chunk, volume))
            for chunk, current_rate in iterator:
                if int(current_rate) != sample_rate:
                    raise RuntimeError("sample rate changed during one synthesis stream")
                write_chunk(_to_pcm16(chunk, volume))
            self.wfile.write(b"0\r\n\r\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            LOGGER.info("Client disconnected during Qwen synthesis")
        except Exception:
            LOGGER.exception("Qwen stream failed after response headers were sent")
            self.close_connection = True
        finally:
            close = getattr(iterator, "close", None)
            if close is not None:
                try:
                    close()
                except Exception:
                    LOGGER.debug("Failed to close Qwen stream iterator", exc_info=True)
            if lock_acquired:
                _synthesis_lock.release()
            _mark_user_request_finished()


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("QWEN_TTS_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    load_runtime("base")
    server = ThreadingHTTPServer((HOST, PORT), QwenHandler)
    server.daemon_threads = True
    LOGGER.info("Airi Qwen GGUF service listening on http://%s:%s", HOST, PORT)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        LOGGER.info("Stopping Airi Qwen GGUF service")
    finally:
        server.server_close()
        if _tts is not None:
            try:
                _tts.close()
            finally:
                _tts = None
                gc.collect()


if __name__ == "__main__":
    main()
