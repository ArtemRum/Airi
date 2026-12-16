#!/usr/bin/env python3
"""Benchmark Qwen3-TTS Base models/backends used by Airi.

Run this with the same Python environment that provides qwentts_cpp_cpu and NumPy.
The script benchmarks each model/backend in a fresh subprocess so peak RAM and
allocator state from one run do not contaminate the next.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import resource
import shutil
import statistics
import subprocess
import sys
import time
import wave
from pathlib import Path
from typing import Any

import numpy as np

RUNTIME_DIR = Path(__file__).resolve().parent
PROJECT_DIR = RUNTIME_DIR.parent
DEFAULT_MODEL_DIR = Path(os.environ.get(
    "QWEN_TTS_MODEL_DIR", str(PROJECT_DIR / "backend/data/models/voice/qwen3-tts-gguf")
)).expanduser()
DEFAULT_PROFILE_DIR = Path(os.environ.get(
    "QWEN_TTS_VOICE_PROFILES_DIR", str(PROJECT_DIR / "backend/data/models/voice/profiles")
)).expanduser() / "standard"
if os.environ.get("QWEN_TTS_VOICE_PROFILES_DIR"):
    DEFAULT_PROFILE_DIR = Path(os.environ["QWEN_TTS_VOICE_PROFILES_DIR"]).expanduser() / os.environ.get(
        "QWEN_TTS_DEFAULT_VOICE_PROFILE", "standard"
    )
DEFAULT_LIBRARY = Path(os.environ.get(
    "QWEN_TTS_LIBRARY_PATH", str(RUNTIME_DIR / "libqwen-abi5-vulkan.so")
)).expanduser()

TEST_TEXT = (
    "Привет! Я Айри. Сегодня мы проверяем, насколько естественно звучит мой голос. "
    "Мне важно произносить русские слова плавно, чётко и без лишних пауз. "
    "На улице тихо, за окном идёт дождь, а я тем временем рассказываю небольшую историю. "
    "Если всё работает правильно, речь должна звучать непрерывно и естественно."
)

MODEL_FILES = {
    "0.6b": "qwen-talker-0.6b-base-Q4_K_M.gguf",
    "1.7b": "qwen-talker-1.7b-base-Q4_K_M.gguf",
}
CODEC_FILE = "qwen-tokenizer-12hz-Q4_K_M.gguf"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Сравнение Qwen3-TTS Base 0.6B/1.7B и CPU/Vulkan для Airi."
    )
    parser.add_argument("--backend", choices=("vulkan", "cpu", "both"), default="vulkan")
    parser.add_argument("--size", choices=("0.6b", "1.7b", "both"), default="both")
    parser.add_argument("--model-dir", type=Path, default=DEFAULT_MODEL_DIR)
    parser.add_argument("--profile-dir", type=Path, default=DEFAULT_PROFILE_DIR)
    parser.add_argument("--library", type=Path, default=DEFAULT_LIBRARY)
    parser.add_argument("--output-dir", type=Path, default=RUNTIME_DIR / "benchmark-results")
    parser.add_argument("--runs", type=int, default=3, help="Количество измеряемых генераций после прогрева.")
    parser.add_argument("--threads", type=int, default=int(os.environ.get("QWEN_TTS_CPU_THREADS", "6")))
    parser.add_argument("--max-new-tokens", type=int, default=256)
    parser.add_argument("--seed", type=int, default=42)
    use_fa_default = os.environ.get("QWEN_TTS_USE_FA", "true").strip().lower() in {"1", "true", "yes", "on"}
    parser.add_argument("--use-fa", action=argparse.BooleanOptionalAction, default=use_fa_default)
    parser.add_argument("--no-warmup", action="store_true")
    parser.add_argument("--worker", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--worker-backend", choices=("vulkan", "cpu"), help=argparse.SUPPRESS)
    parser.add_argument("--worker-size", choices=("0.6b", "1.7b"), help=argparse.SUPPRESS)
    return parser.parse_args()


def _read_proc_memory() -> dict[str, int] | None:
    status = Path("/proc/self/status")
    if not status.exists():
        return None
    values: dict[str, int] = {}
    try:
        for line in status.read_text(encoding="utf-8").splitlines():
            if line.startswith(("VmRSS:", "VmHWM:")):
                name, raw, *_ = line.split()
                values[name.rstrip(":")] = int(raw)  # Linux reports kB.
    except (OSError, ValueError):
        return None
    return values


def _system_info() -> dict[str, Any]:
    cpu_name = platform.processor() or "unknown"
    cpuinfo = Path("/proc/cpuinfo")
    if cpuinfo.exists():
        try:
            for line in cpuinfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.lower().startswith("model name"):
                    cpu_name = line.split(":", 1)[1].strip()
                    break
        except OSError:
            pass
    ram_total_mb = None
    meminfo = Path("/proc/meminfo")
    if meminfo.exists():
        try:
            for line in meminfo.read_text(encoding="utf-8").splitlines():
                if line.startswith("MemTotal:"):
                    ram_total_mb = round(int(line.split()[1]) / 1024)
                    break
        except (OSError, ValueError):
            pass
    gpu_name = None
    vulkaninfo = shutil.which("vulkaninfo")
    if vulkaninfo:
        try:
            probe = subprocess.run(
                [vulkaninfo, "--summary"], capture_output=True, text=True, timeout=8, check=False
            )
            for line in probe.stdout.splitlines():
                if "deviceName" in line:
                    gpu_name = line.split("=", 1)[-1].strip()
                    break
        except (OSError, subprocess.TimeoutExpired):
            pass
    return {
        "platform": platform.platform(),
        "python": platform.python_version(),
        "cpu": cpu_name,
        "gpu_from_vulkaninfo": gpu_name,
        "ram_total_mb": ram_total_mb,
    }


def _read_reference(profile_dir: Path) -> tuple[np.ndarray, str, Path]:
    wav_path = profile_dir / "reference.wav"
    metadata_path = profile_dir / "metadata.json"
    if not wav_path.is_file():
        raise FileNotFoundError(f"Нет reference.wav в голосовом профиле: {profile_dir}")
    if not metadata_path.is_file():
        raise FileNotFoundError(f"Нет metadata.json в голосовом профиле: {profile_dir}")

    metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
    reference_text = str(metadata.get("reference_text", "")).strip()
    if not reference_text:
        text_path = profile_dir / "reference.txt"
        if text_path.is_file():
            reference_text = text_path.read_text(encoding="utf-8").strip()
    if not reference_text:
        raise ValueError("В metadata.json/reference.txt отсутствует точный текст reference.wav")

    with wave.open(str(wav_path), "rb") as wav:
        details = (wav.getnchannels(), wav.getframerate(), wav.getsampwidth(), wav.getcomptype())
        if details != (1, 24000, 2, "NONE"):
            raise ValueError(
                "Ожидается mono PCM16 WAV 24000 Hz; "
                f"получено channels={details[0]}, rate={details[1]}, "
                f"sample_width={details[2]}, compression={details[3]}"
            )
        raw = wav.readframes(wav.getnframes())
    audio = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
    if audio.size < 24000:
        raise ValueError("Эталонная запись короче одной секунды; выбери более длинный reference.wav")
    if float(np.max(np.abs(audio))) < 0.005:
        raise ValueError("Эталонная запись практически бесшумная")
    return np.ascontiguousarray(audio), reference_text, wav_path


def _load_binding() -> tuple[Any, Any | None, Any | None]:
    errors: list[str] = []
    for module_name in ("qwentts_cpp_cpu", "qwentts_cpp"):
        try:
            module = __import__(module_name, fromlist=["QwenTTS"])
            return (
                module.QwenTTS,
                getattr(module, "save_voice_ref", None),
                getattr(module, "load_voice_ref", None),
            )
        except (ImportError, AttributeError) as exc:
            errors.append(f"{module_name}: {exc}")
    raise RuntimeError(
        "Не удалось импортировать QwenTTS Python binding. Запусти скрипт тем же "
        "интерпретатором, которым запускается Airi TTS. Подробности: " + "; ".join(errors)
    )


def _write_wav(path: Path, samples: np.ndarray, sample_rate: int) -> None:
    samples = np.asarray(samples, dtype=np.float32).reshape(-1)
    pcm = (np.clip(np.nan_to_num(samples), -1.0, 1.0) * 32767.0).astype("<i2")
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(pcm.tobytes())


def _synthesize(
    tts: Any,
    voice_ref: Any,
    reference_text: str,
    text: str,
    seed: int,
    max_new_tokens: int,
    output_path: Path | None = None,
) -> dict[str, float]:
    started = time.perf_counter()
    iterator = iter(
        tts.stream(
            text=text,
            lang="Russian",
            ref_spk_emb=voice_ref.ref_spk_emb,
            ref_codes=voice_ref.ref_codes,
            ref_text=reference_text,
            seed=seed,
            max_new_tokens=max_new_tokens,
        )
    )
    first = next(iterator, None)
    if first is None:
        raise RuntimeError("QwenTTS вернул пустой аудиопоток")
    first_chunk, sample_rate = first
    sample_rate = int(sample_rate)
    if sample_rate <= 0:
        raise RuntimeError(f"Некорректная частота дискретизации: {sample_rate}")

    ttfa = time.perf_counter() - started
    chunks = [np.asarray(first_chunk, dtype=np.float32).reshape(-1)]
    for chunk, current_rate in iterator:
        if int(current_rate) != sample_rate:
            raise RuntimeError("Частота дискретизации изменилась внутри одного синтеза")
        chunks.append(np.asarray(chunk, dtype=np.float32).reshape(-1))
    elapsed = time.perf_counter() - started
    audio = np.concatenate(chunks) if chunks else np.empty(0, dtype=np.float32)
    duration = len(audio) / sample_rate
    if duration <= 0:
        raise RuntimeError("Синтез завершился без аудиоданных")
    if output_path is not None:
        _write_wav(output_path, audio, sample_rate)
    return {
        "ttfa_s": ttfa,
        "generation_s": elapsed,
        "audio_s": duration,
        "rtf": elapsed / duration,
        "chunks": float(len(chunks)),
    }


def _peak_rss_mb() -> float | None:
    proc = _read_proc_memory()
    if proc and "VmHWM" in proc:
        return round(proc["VmHWM"] / 1024.0, 1)
    value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # Linux reports KiB; macOS reports bytes.
    return round(value / (1024.0 if sys.platform.startswith("linux") else 1024.0 * 1024.0), 1)


def run_worker(args: argparse.Namespace) -> int:
    backend = args.worker_backend
    size = args.worker_size
    model_dir = args.model_dir.expanduser().resolve()
    profile_dir = args.profile_dir.expanduser().resolve()
    library = args.library.expanduser().resolve()
    output_dir = args.output_dir.expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    def find_model(filename: str, env_name: str | None = None) -> Path:
        explicit = os.environ.get(env_name, "").strip() if env_name else ""
        if explicit and (size == "1.7b" or env_name == "QWEN_TTS_CODEC_PATH"):
            explicit_path = Path(explicit).expanduser()
            if not explicit_path.is_absolute():
                explicit_path = RUNTIME_DIR / explicit_path
            if explicit_path.is_file():
                return explicit_path.resolve()
            raise FileNotFoundError(f"{env_name} указывает на отсутствующий файл: {explicit_path}")
        matches = sorted(model_dir.rglob(filename)) if model_dir.is_dir() else []
        if not matches:
            raise FileNotFoundError(
                f"Не найден файл модели {filename} внутри {model_dir}.\n"
                "Для 0.6B скачай только qwen-talker-0.6b-base-Q4_K_M.gguf; "
                "общий tokenizer уже используется обеими моделями."
            )
        if len(matches) > 1:
            print(f"WARNING: найдено несколько копий {filename}; используется {matches[0]}", flush=True)
        return matches[0]

    talker_path = find_model(MODEL_FILES[size], "QWEN_TTS_TALKER_PATH")
    codec_path = find_model(CODEC_FILE, "QWEN_TTS_CODEC_PATH")
    if backend == "vulkan" and not library.is_file():
        raise FileNotFoundError(f"Не найдена Vulkan-библиотека: {library}")

    audio_ref, reference_text, reference_wav = _read_reference(profile_dir)
    QwenTTS, save_voice_ref, load_voice_ref = _load_binding()

    kwargs: dict[str, Any] = {
        "talker_path": str(talker_path),
        "codec_path": str(codec_path),
        "use_fa": args.use_fa,
    }
    if backend == "vulkan":
        kwargs["library_path"] = str(library)
    else:
        kwargs["cpu_threads"] = max(1, args.threads)

    print(f"\n=== {size.upper()} / {backend.upper()} ===", flush=True)
    print(f"Talker: {talker_path}", flush=True)
    print(f"Reference: {reference_wav}", flush=True)
    print(f"Threads: {args.threads if backend == 'cpu' else 'n/a'} | Flash Attention: {args.use_fa}", flush=True)

    load_started = time.perf_counter()
    tts = QwenTTS(**kwargs)
    model_load_s = time.perf_counter() - load_started
    mem_after_model = _read_proc_memory()
    print(f"Model load: {model_load_s:.2f}s", flush=True)

    try:
        extract_started = time.perf_counter()
        voice_ref = tts.extract_voice_ref(audio_ref)
        reference_extract_s = time.perf_counter() - extract_started
        print(f"VoiceRef extraction: {reference_extract_s:.2f}s", flush=True)

        voice_ref_save_load_s: float | None = None
        used_disk_cache = False
        if save_voice_ref is not None and load_voice_ref is not None:
            cache_dir = output_dir / "voice-ref-cache"
            cache_dir.mkdir(parents=True, exist_ok=True)
            spk_path = cache_dir / f"{size}-{backend}.spk"
            rvq_path = cache_dir / f"{size}-{backend}.rvq"
            save_voice_ref(voice_ref, spk_path, rvq_path)
            load_started = time.perf_counter()
            cached_ref = load_voice_ref(str(spk_path), str(rvq_path), int(voice_ref.num_codebooks))
            voice_ref_save_load_s = time.perf_counter() - load_started
            voice_ref = cached_ref
            used_disk_cache = True
            print(f"Saved VoiceRef reload: {voice_ref_save_load_s:.4f}s", flush=True)
        else:
            print("VoiceRef disk save/load API is unavailable in this binding; using in-memory reference.", flush=True)

        if not args.no_warmup:
            warmup = _synthesize(
                tts, voice_ref, reference_text, TEST_TEXT, args.seed,
                args.max_new_tokens, output_path=None,
            )
            print(
                f"Warm-up: TTFA={warmup['ttfa_s']:.2f}s, "
                f"generation={warmup['generation_s']:.2f}s, RTF={warmup['rtf']:.3f}",
                flush=True,
            )

        measurements: list[dict[str, float]] = []
        output_wav = output_dir / f"qwen-{size}-base-{backend}.wav"
        for index in range(max(1, args.runs)):
            result = _synthesize(
                tts, voice_ref, reference_text, TEST_TEXT, args.seed,
                args.max_new_tokens,
                output_path=output_wav if index == 0 else None,
            )
            measurements.append(result)
            print(
                f"Run {index + 1}: TTFA={result['ttfa_s']:.2f}s, "
                f"generation={result['generation_s']:.2f}s, "
                f"audio={result['audio_s']:.2f}s, RTF={result['rtf']:.3f}",
                flush=True,
            )

        def median(key: str) -> float:
            return round(statistics.median(item[key] for item in measurements), 4)

        result_payload: dict[str, Any] = {
            "model_size": size,
            "backend": backend,
            "talker": str(talker_path),
            "codec": str(codec_path),
            "reference_wav": str(reference_wav),
            "model_load_s": round(model_load_s, 4),
            "voice_ref_extract_s": round(reference_extract_s, 4),
            "voice_ref_save_load_s": (
                round(voice_ref_save_load_s, 6) if voice_ref_save_load_s is not None else None
            ),
            "voice_ref_disk_cache_used": used_disk_cache,
            "warmup_enabled": not args.no_warmup,
            "runs": measurements,
            "median_ttfa_s": median("ttfa_s"),
            "median_generation_s": median("generation_s"),
            "median_audio_s": median("audio_s"),
            "median_rtf": median("rtf"),
            "peak_rss_mb": _peak_rss_mb(),
            "rss_after_model_load_kb": mem_after_model.get("VmRSS") if mem_after_model else None,
            "rss_after_model_load_highwater_kb": mem_after_model.get("VmHWM") if mem_after_model else None,
            "output_wav": str(output_wav),
            "system": _system_info(),
        }
        result_path = output_dir / f"result-{size}-{backend}.json"
        result_path.write_text(json.dumps(result_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print("\nRESULT:", json.dumps(result_payload, ensure_ascii=False, indent=2), flush=True)
        return 0
    finally:
        close = getattr(tts, "close", None)
        if callable(close):
            close()


def main() -> int:
    args = parse_args()
    if args.worker:
        if not args.worker_backend or not args.worker_size:
            raise ValueError("Внутренняя ошибка: не указаны worker backend/size")
        return run_worker(args)

    backends = ["vulkan", "cpu"] if args.backend == "both" else [args.backend]
    sizes = ["0.6b", "1.7b"] if args.size == "both" else [args.size]
    args.output_dir.expanduser().resolve().mkdir(parents=True, exist_ok=True)
    failures: list[str] = []

    for backend in backends:
        for size in sizes:
            cmd = [
                sys.executable, str(Path(__file__).resolve()),
                "--worker", "--worker-backend", backend, "--worker-size", size,
                "--model-dir", str(args.model_dir.expanduser().resolve()),
                "--profile-dir", str(args.profile_dir.expanduser().resolve()),
                "--library", str(args.library.expanduser().resolve()),
                "--output-dir", str(args.output_dir.expanduser().resolve()),
                "--runs", str(args.runs), "--threads", str(args.threads),
                "--max-new-tokens", str(args.max_new_tokens), "--seed", str(args.seed),
            ]
            cmd.append("--use-fa" if args.use_fa else "--no-use-fa")
            if args.no_warmup:
                cmd.append("--no-warmup")
            stale_result = args.output_dir.expanduser().resolve() / f"result-{size}-{backend}.json"
            if stale_result.exists():
                stale_result.unlink()
            print(f"\nLaunching: {size} / {backend}", flush=True)
            completed = subprocess.run(cmd, check=False)
            if completed.returncode != 0:
                failures.append(f"{size}/{backend} (exit {completed.returncode})")

    summary: dict[str, Any] = {"results": [], "failures": failures}
    for backend in backends:
        for size in sizes:
            path = args.output_dir.expanduser().resolve() / f"result-{size}-{backend}.json"
            if path.is_file():
                summary["results"].append(json.loads(path.read_text(encoding="utf-8")))
    summary_path = args.output_dir.expanduser().resolve() / "benchmark-summary.json"
    summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print("\n=== SUMMARY ===")
    print(f"Saved: {summary_path}")
    for result in summary["results"]:
        print(
            f"{result['model_size']:>4} / {result['backend']:<6} | "
            f"load {result['model_load_s']:.1f}s | "
            f"TTFA {result['median_ttfa_s']:.2f}s | "
            f"RTF {result['median_rtf']:.3f} | "
            f"peak RSS {result['peak_rss_mb']} MiB"
        )
    if failures:
        print("Failed combinations: " + ", ".join(failures))
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1)
