"""Low-priority idle-time generation of missing per-profile filler WAV files."""

import asyncio
import logging

from companion.resources.coordinator import (
    BackgroundPreempted,
    BackgroundPriority,
    ResourceCoordinator,
)
from companion.resources.system import available_memory_mb, gpu_load_percent, load_per_cpu
from companion.voice.manager import VoiceManager

logger = logging.getLogger(__name__)


def _resources_allow_generation(
    min_free_memory_mb: int,
    max_load_per_cpu: float,
    max_gpu_load_percent: int,
) -> bool:
    """Conservative Linux CPU, RAM and GPU check without mandatory extra packages."""
    load = load_per_cpu()
    if load is None or load > max_load_per_cpu:
        return False
    gpu = gpu_load_percent()
    if gpu is not None and gpu > max_gpu_load_percent:
        return False
    available = available_memory_mb()
    return available is not None and available >= min_free_memory_mb


class IdleFillerPreloader:
    """Ask the native Qwen process for one missing phrase only while the app is idle."""

    def __init__(
        self,
        manager: VoiceManager,
        coordinator: ResourceCoordinator | None = None,
    ) -> None:
        self._manager = manager
        self._config = manager.config
        self._coordinator = coordinator

    async def _generate_once(self) -> dict[str, object] | None:
        tts = self._manager.tts
        if tts is None or not hasattr(tts, "generate_next_filler"):
            return None
        try:
            result = await tts.generate_next_filler()  # type: ignore[attr-defined]
            return result if isinstance(result, dict) else {"status": "unknown"}
        except Exception:
            logger.warning("Idle filler generation failed; will retry later", exc_info=True)
            return {"status": "error"}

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
            idle_seconds = self._config.speech_filler_pregen_idle_seconds
            if not self._manager.idle_for(idle_seconds):
                continue

            if self._coordinator is not None:
                try:
                    async with self._coordinator.try_background(
                        "filler", priority=BackgroundPriority.OPPORTUNISTIC
                    ) as admitted:
                        if not admitted or not self._manager.idle_for(idle_seconds):
                            continue
                        result = await self._generate_once()
                except BackgroundPreempted:
                    logger.info("Idle filler generation preempted by foreground activity")
                    continue
            else:
                resources_ok = await asyncio.to_thread(
                    _resources_allow_generation,
                    self._config.speech_filler_pregen_min_free_memory_mb,
                    self._config.speech_filler_pregen_max_load_per_cpu,
                    self._config.speech_filler_pregen_max_gpu_load_percent,
                )
                if not resources_ok:
                    continue
                result = await self._generate_once()

            if result is None:
                return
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
            elif status == "error":
                await asyncio.sleep(30)
            elif status == "busy":
                # A user TTS request reached the native service first.
                continue
            else:
                logger.debug("Idle filler pre-generation state: %s", result)
