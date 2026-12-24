"""Create a persistent qwentts.cpp Base voice profile from a 24 kHz reference WAV.

The WAV should be the exact VoiceDesign sample that the user approved. This script
extracts speaker identity + RVQ codes once and stores them beside that reference.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tempfile
import wave
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

RUNTIME_DIR = Path(__file__).resolve().parent
PROJECT_DIR = RUNTIME_DIR.parent
DEFAULT_MODEL_DIR = PROJECT_DIR / "backend/data/models/voice/qwen3-tts-gguf"
DEFAULT_PROFILES_DIR = PROJECT_DIR / "backend/data/models/voice/profiles"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Извлечь постоянный голосовой профиль Base из эталонной WAV-записи."
    )
    parser.add_argument("reference_wav", type=Path, help="Одноканальная PCM16 WAV, 24000 Hz")
    parser.add_argument("--reference-text", required=True, help="Точный текст эталонной записи")
    parser.add_argument("--profile-id", default="standard", help="Например: standard или custom-01")
    parser.add_argument("--name", default="Голос Айри", help="Отображаемое имя профиля")
    parser.add_argument("--description", default="", help="Описание, использованное для VoiceDesign")
    parser.add_argument("--profiles-dir", type=Path, default=DEFAULT_PROFILES_DIR)
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--library", type=Path, default=RUNTIME_DIR / "libqwen-abi5-vulkan.so")
    parser.add_argument("--use-fa", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--overwrite", action="store_true", help="Заменить существующий профиль")
    return parser.parse_args()


def read_reference(path: Path) -> np.ndarray:
    if not path.is_file():
        raise FileNotFoundError(f"Эталонная запись не найдена: {path}")
    with wave.open(str(path), "rb") as wav:
        channels = wav.getnchannels()
        sample_rate = wav.getframerate()
        sample_width = wav.getsampwidth()
        compression = wav.getcomptype()
        if channels != 1 or sample_rate != 24000 or sample_width != 2 or compression != "NONE":
            raise ValueError(
                "Ожидается обычный PCM16 WAV: mono, 24000 Hz. "
                f"Получено: channels={channels}, rate={sample_rate}, "
                f"sample_width={sample_width}, compression={compression}."
            )
        raw = wav.readframes(wav.getnframes())
    audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if audio.size == 0:
        raise ValueError("Эталонная запись пустая.")
    peak = float(np.max(np.abs(audio)))
    if peak < 0.005:
        raise ValueError("Эталонная запись практически бесшумная.")
    return np.ascontiguousarray(audio, dtype=np.float32)


def find_model(root: Path, filename: str) -> Path:
    matches = sorted(root.rglob(filename)) if root.is_dir() else []
    if not matches:
        raise FileNotFoundError(f"Не найдена модель {filename} внутри {root}")
    return matches[0]


def main() -> int:
    args = parse_args()
    profile_id = args.profile_id.strip()
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", profile_id):
        raise ValueError("profile-id должен содержать только латинские буквы, цифры, _ и -")
    reference_text = args.reference_text.strip()
    if not reference_text:
        raise ValueError("reference-text не должен быть пустым")

    reference_wav = args.reference_wav.expanduser().resolve()
    audio = read_reference(reference_wav)
    model_dir = args.model_dir.expanduser().resolve()
    profiles_dir = args.profiles_dir.expanduser().resolve()
    library = args.library.expanduser().resolve()
    talker = find_model(model_dir, "qwen-talker-1.7b-base-Q4_K_M.gguf")
    codec = find_model(model_dir, "qwen-tokenizer-12hz-Q4_K_M.gguf")
    if not library.is_file():
        raise FileNotFoundError(f"Vulkan-библиотека не найдена: {library}")

    destination = profiles_dir / profile_id
    if destination.exists() and not args.overwrite:
        raise FileExistsError(
            f"Профиль уже существует: {destination}. Для замены передай --overwrite."
        )

    try:
        from qwentts_cpp_cpu import QwenTTS, save_voice_ref
    except ImportError:
        from qwentts_cpp import QwenTTS, save_voice_ref

    print(f"Base Talker: {talker}")
    print(f"Tokenizer:   {codec}")
    print(f"Reference:   {reference_wav} ({len(audio) / 24000:.2f}s)")
    print("Loading Base through the existing Vulkan library...")

    tts = QwenTTS(
        talker_path=str(talker),
        codec_path=str(codec),
        library_path=str(library),
        use_fa=args.use_fa,
    )
    try:
        print("Extracting VoiceRef...")
        voice_ref = tts.extract_voice_ref(audio)
    finally:
        tts.close()

    profiles_dir.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{profile_id}-", dir=profiles_dir))
    backup: Path | None = None
    try:
        shutil.copy2(reference_wav, staging / "reference.wav")
        (staging / "reference.txt").write_text(reference_text + "\n", encoding="utf-8")
        save_voice_ref(
            voice_ref,
            staging / "speaker.spk",
            staging / "speaker.rvq",
        )
        metadata = {
            "profile_id": profile_id,
            "name": args.name.strip() or profile_id,
            "description": args.description.strip(),
            "reference_text": reference_text,
            "sample_rate": 24000,
            "num_codebooks": int(voice_ref.num_codebooks),
            "speaker_embedding_shape": list(voice_ref.ref_spk_emb.shape),
            "ref_codes_shape": list(voice_ref.ref_codes.shape),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "runtime": "qwentts.cpp",
            "talker": talker.name,
        }
        (staging / "metadata.json").write_text(
            json.dumps(metadata, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

        if destination.exists():
            backup = profiles_dir / f".{profile_id}.backup-{os.getpid()}"
            destination.rename(backup)
        staging.rename(destination)
        if backup is not None:
            shutil.rmtree(backup)
    except Exception:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        if backup is not None and backup.exists() and not destination.exists():
            backup.rename(destination)
        raise

    print("\nVoice profile created:", destination)
    print("Speaker embedding:", voice_ref.ref_spk_emb.shape)
    print("RVQ codes:", voice_ref.ref_codes.shape)
    print("Codebooks:", voice_ref.num_codebooks)
    print("The exact approved reference WAV is stored with the profile.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
