"""Manually generate missing filler WAVs for one Base voice profile.

The runtime normally generates these automatically while Airi is idle. This
script remains useful for an immediate warm-up or a custom profile audition.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import wave
from pathlib import Path

import numpy as np

RUNTIME_DIR = Path(__file__).resolve().parent
PROJECT_DIR = RUNTIME_DIR.parent
DEFAULT_MODEL_DIR = PROJECT_DIR / "backend/data/models/voice/qwen3-tts-gguf"
DEFAULT_PROFILES_DIR = PROJECT_DIR / "backend/data/models/voice/profiles"
DEFAULT_PHRASES_FILE = PROJECT_DIR / "backend/src/companion/voice/speech/filler_phrases.txt"
DEFAULT_FILLER_DIR = PROJECT_DIR / "backend/data/models/voice/fillers"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Создать WAV-вставки выбранного Base-профиля.")
    parser.add_argument("--profile-id", default="standard", help="ID профиля, например standard или custom-01")
    parser.add_argument("--profiles-dir", type=Path, default=DEFAULT_PROFILES_DIR)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--library", type=Path, default=RUNTIME_DIR / "libqwen-abi5-vulkan.so")
    parser.add_argument("--backend", choices=("vulkan", "cpu"), default="vulkan")
    parser.add_argument("--use-fa", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--cpu-threads", type=int, default=6)
    parser.add_argument("--phrases-file", type=Path, default=DEFAULT_PHRASES_FILE)
    parser.add_argument("--output", type=Path, default=DEFAULT_FILLER_DIR)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--max-new-tokens", type=int, default=128)
    return parser.parse_args()


def resolve_path(path: Path) -> Path:
    return (path if path.is_absolute() else RUNTIME_DIR / path).expanduser().resolve()


def find_model(root: Path, filename: str) -> Path:
    matches = sorted(root.rglob(filename)) if root.is_dir() else []
    if not matches:
        raise FileNotFoundError(f"Не найдена модель {filename} внутри {root}")
    return matches[0]


def parse_catalog(path: Path) -> list[dict[str, str]]:
    entries: list[dict[str, str]] = []
    seen: set[str] = set()
    for line_number, raw in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("|", 3)
        if len(parts) != 4:
            raise ValueError(f"Некорректная строка каталога: {path}:{line_number}")
        phrase_id, kind, mode, text = (part.strip() for part in parts)
        if (
            not re.fullmatch(r"[a-z][a-z0-9_]{1,63}", phrase_id)
            or phrase_id in seen
            or kind not in {"thinking", "hesitation"}
            or mode not in {"once", "loop"}
            or not text
        ):
            raise ValueError(f"Некорректная запись каталога: {path}:{line_number}")
        entries.append({"id": phrase_id, "kind": kind, "mode": mode, "text": text})
        seen.add(phrase_id)
    return entries


def load_profile(profile_dir: Path):
    metadata_path = profile_dir / "metadata.json"
    speaker_path = profile_dir / "speaker.spk"
    rvq_path = profile_dir / "speaker.rvq"
    for path in (metadata_path, speaker_path, rvq_path):
        if not path.is_file():
            raise FileNotFoundError(f"Профиль голоса неполный: отсутствует {path}")

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    reference_text = str(metadata.get("reference_text", "")).strip()
    num_codebooks = int(metadata.get("num_codebooks", 0))
    if not reference_text or num_codebooks <= 0:
        raise ValueError(f"Некорректный metadata.json профиля: {metadata_path}")

    try:
        from qwentts_cpp_cpu import load_voice_ref
    except ImportError:
        from qwentts_cpp import load_voice_ref  # type: ignore[no-redef]
    voice_ref = load_voice_ref(str(speaker_path), str(rvq_path), num_codebooks)
    digest = hashlib.sha256()
    for path in (metadata_path, speaker_path, rvq_path):
        digest.update(path.name.encode("utf-8"))
        digest.update(path.read_bytes())
    return voice_ref, reference_text, digest.hexdigest()


def load_tts(args: argparse.Namespace, talker: Path, codec: Path):
    try:
        from qwentts_cpp_cpu import QwenTTS
    except ImportError:
        from qwentts_cpp import QwenTTS  # type: ignore[no-redef]
    kwargs: dict[str, object] = {
        "talker_path": str(talker),
        "codec_path": str(codec),
        "use_fa": args.use_fa,
    }
    if args.backend == "vulkan":
        if not args.library.is_file():
            raise FileNotFoundError(f"Vulkan-библиотека не найдена: {args.library}")
        kwargs["library_path"] = str(args.library)
    else:
        kwargs["cpu_threads"] = max(1, args.cpu_threads)
    return QwenTTS(**kwargs)


def make_loopable(samples: np.ndarray, sample_rate: int, crossfade_ms: int = 90) -> np.ndarray:
    audio = np.asarray(samples, dtype=np.float32).reshape(-1)
    fade = min(int(sample_rate * crossfade_ms / 1000), audio.size // 4)
    if fade < 8:
        return audio
    phase = np.linspace(0.0, np.pi / 2.0, fade, dtype=np.float32)
    seam = audio[-fade:] * np.cos(phase) + audio[:fade] * np.sin(phase)
    return np.concatenate((audio[fade:-fade], seam)).astype(np.float32, copy=False)


def write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    audio = np.nan_to_num(np.asarray(samples, dtype=np.float32).reshape(-1), nan=0.0, posinf=1.0, neginf=-1.0)
    if audio.size == 0 or sample_rate < 8000:
        raise ValueError("Qwen вернул некорректное аудио")
    pcm = (np.clip(audio, -1.0, 1.0) * 32767).astype("<i2")
    temporary = path.with_suffix(".wav.tmp")
    with wave.open(str(temporary), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm.tobytes())
    temporary.replace(path)


def is_valid_wav(path: Path) -> bool:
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



def phrase_signature(item: dict[str, str]) -> str:
    value = "\0".join((item["id"], item["kind"], item["mode"], item["text"]))
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def write_json_atomic(path: Path, payload: dict[str, object]) -> None:
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def reconcile_catalog(output: Path, profile_signature: str, phrases: list[dict[str, str]]) -> None:
    """Invalidate changed phrases without discarding unaffected generated audio."""
    profile_marker = output / ".voice-profile-signature"
    previous_profile_signature = (
        profile_marker.read_text(encoding="ascii").strip()
        if profile_marker.is_file()
        else ""
    )
    manifest_path = output / ".filler-manifest.json"
    if previous_profile_signature != profile_signature:
        for path in output.glob("*.wav"):
            path.unlink(missing_ok=True)
        manifest_path.unlink(missing_ok=True)
        profile_marker.write_text(profile_signature + "\n", encoding="ascii")

    current = {item["id"]: phrase_signature(item) for item in phrases}
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        previous = payload.get("phrases", {}) if isinstance(payload, dict) else {}
        if not isinstance(previous, dict):
            previous = {}
        previous = {str(key): str(value) for key, value in previous.items()}
    except (OSError, UnicodeError, ValueError, TypeError):
        previous = {}

    for path in output.glob("*.wav"):
        if current.get(path.stem) is None or previous.get(path.stem) != current.get(path.stem):
            path.unlink(missing_ok=True)

    write_json_atomic(manifest_path, {"version": 1, "phrases": current})

def main() -> int:
    args = parse_args()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", args.profile_id.strip()):
        raise ValueError("profile-id должен содержать только латинские буквы, цифры, _ и -")
    args.model_dir = resolve_path(args.model_dir)
    args.profiles_dir = resolve_path(args.profiles_dir)
    args.library = resolve_path(args.library)
    args.output = resolve_path(args.output) / args.profile_id.strip()
    args.phrases_file = resolve_path(args.phrases_file)
    if not args.phrases_file.is_file():
        raise FileNotFoundError(f"Не найден каталог фраз: {args.phrases_file}")
    phrases = parse_catalog(args.phrases_file)

    profile_dir = args.profiles_dir / args.profile_id.strip()
    voice_ref, reference_text, profile_signature = load_profile(profile_dir)
    talker = find_model(args.model_dir, "qwen-talker-1.7b-base-Q4_K_M.gguf")
    codec = find_model(args.model_dir, "qwen-tokenizer-12hz-Q4_K_M.gguf")
    args.output.mkdir(parents=True, exist_ok=True)
    reconcile_catalog(args.output, profile_signature, phrases)

    print(f"Base Talker: {talker}")
    print(f"Tokenizer:   {codec}")
    print(f"VoiceRef:    {profile_dir} ({args.profile_id})")
    print(f"Catalog:     {args.phrases_file} ({len(phrases)} phrases)")
    print("Loading Base runtime...")
    tts = load_tts(args, talker, codec)
    try:
        pending = [
            item for item in phrases
            if not is_valid_wav(args.output / f"{item['id']}.wav")
        ]
        for generated_count, item in enumerate(pending, start=1):
            seed_bytes = hashlib.sha256(f"{args.profile_id}:{item['id']}".encode()).digest()
            seed = int.from_bytes(seed_bytes[:4], "little") & 0x7FFFFFFF
            audio, sample_rate = tts.synthesize(
                text=item["text"],
                lang="Russian",
                ref_spk_emb=voice_ref.ref_spk_emb,
                ref_codes=voice_ref.ref_codes,
                ref_text=reference_text,
                seed=seed,
                max_new_tokens=args.max_new_tokens,
            )
            if item["mode"] == "loop":
                audio = make_loopable(audio, int(sample_rate))
            output = args.output / f"{item['id']}.wav"
            write_wav(output, audio, int(sample_rate))
            print(f"[{generated_count}/{len(pending)}] {output.name}: {item['text']}")
    finally:
        tts.close()

    print(f"Готово: {args.output}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
