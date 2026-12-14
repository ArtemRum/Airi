"""Low-priority idle-time generation of missing per-profile filler WAV files."""

import asyncio
import logging
import os
import subprocess
from pathlib import Path

from companion.voice.manager import VoiceManager

logger = logging.getLogger(__name__)


def _gpu_load_percent() -> float | None:
    """Read GPU utilization from NVIDIA tooling or Linux DRM when available."""
    try:
        result = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            check=True,
            text=True,
            timeout=1.0,
        )
        values = [
            float(line.strip().replace("%", ""))
            for line in result.stdout.splitlines()
            if line.strip() and line.strip().lower() != "n/a"
        ]
        if values:
            return max(values)
    except (OSError, subprocess.SubprocessError, ValueError):
        pass

    values = []
    for path in Path("/sys/class/drm").glob("card*/device/gpu_busy_percent"):
        try:
            values.append(float(path.read_text(encoding="ascii").strip()))
        except (OSError, ValueError):
            continue
    return max(values) if values else None


def _resources_allow_generation(
    min_free_memory_mb: int,
    max_load_per_cpu: float,
    max_gpu_load_percent: int,
) -> bool:
    """Conservative Linux CPU, RAM and GPU check without mandatory extra packages."""
    try:
        load_one = os.getloadavg()[0]
        cpu_count = max(1, os.cpu_count() or 1)
        if load_one / cpu_count > max_load_per_cpu:
            return False
    except (AttributeError, OSError):
        # If the platform cannot report load, do not start background work blindly.
        return False

    gpu_load = _gpu_load_percent()
    if gpu_load is not None and gpu_load > max_gpu_load_percent:
        return False

    meminfo = Path("/proc/meminfo")
    try:
        available_kb = next(
            int(line.split()[1])
            for line in meminfo.read_text(encoding="ascii").splitlines()
            if line.startswith("MemAvailable:")
        )
    except (OSError, StopIteration, ValueError, IndexError):
        return False
    return available_kb >= min_free_memory_mb * 1024


class IdleFillerPreloader:
    """Ask the native Qwen process for one missing phrase only while the app is idle."""

    def __init__(self, manager: VoiceManager) -> None:
        self._manager = manager
        self._config = manager.config

    async def run(self) -> None:
        if (
            not self._config.speech_filler_pregen_enabled
            or not hasattr(self._manager.tts, "generate_next_filler")
        ):
            return

        logger.info(
            "Idle filler pre-generation enabled (idle=%ss, interval=%ss)",
            self._config.speech_filler_pregen_idle_seconds,
            self._config.speech_filler_pregen_interval_seconds,
        )
        while True:
            await asyncio.sleep(self._config.speech_filler_pregen_interval_seconds)
            if not self._manager.idle_for(self._config.speech_filler_pregen_idle_seconds):
                continue
            resources_ok = await asyncio.to_thread(
                _resources_allow_generation,
                self._config.speech_filler_pregen_min_free_memory_mb,
                self._config.speech_filler_pregen_max_load_per_cpu,
                self._config.speech_filler_pregen_max_gpu_load_percent,
            )
            if not resources_ok:
                continue

            tts = self._manager.tts
            if tts is None or not hasattr(tts, "generate_next_filler"):
                return
            try:
                result = await tts.generate_next_filler()  # type: ignore[attr-defined]
            except Exception:
                logger.warning("Idle filler generation failed; will retry later", exc_info=True)
                await asyncio.sleep(30)
                continue

            status = result.get("status")
            if status == "generated":
                logger.info(
                    "Generated filler '%s' for voice profile '%s' (%s/%s)",
                    result.get("phrase_id"),
                    result.get("profile_id"),
                    result.get("completed"),
                    result.get("total"),
                )
            elif status == "complete":
                # Recheck periodically so a newly-created custom profile is picked up.
                await asyncio.sleep(60)
            elif status == "busy":
                # A user TTS request reached the native service first.
                continue
            else:
                logger.debug("Idle filler pre-generation state: %s", result)
