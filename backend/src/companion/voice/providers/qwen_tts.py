"""Потоковый TTS-провайдер для локального qwentts.cpp GGUF runtime."""

import base64
from collections.abc import AsyncIterator

import httpx

from companion.voice.config import VoiceConfig
from companion.voice.errors import QwenTTSNotConfiguredError, QwenTTSServiceError
from companion.voice.providers.tts_protocol import AudioChunk


class QwenTTSProvider:
    """Получает PCM16 из native runtime по HTTP chunked transfer без буферизации WAV."""

    def __init__(
        self,
        config: VoiceConfig,
        client: httpx.AsyncClient | None = None,
        *,
        provider_name: str | None = None,
    ) -> None:
        if not config.enabled or config.tts_provider != (provider_name or "qwen3_tts"):
            raise QwenTTSNotConfiguredError("TTS выключен или выбран другой провайдер.")
        self._config = config
        self._client = client or httpx.AsyncClient(
            base_url=config.qwen_tts_service_url,
            timeout=httpx.Timeout(config.qwen_tts_timeout),
        )
        self._owns_client = client is None

    async def list_voice_profiles(self) -> list[dict[str, str]]:
        """List available Base profiles from the native runtime."""
        try:
            response = await self._client.get("/profiles")
            response.raise_for_status()
            payload = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise QwenTTSServiceError(f"Не удалось получить голосовые профили: {exc}") from exc
        profiles = payload.get("profiles", []) if isinstance(payload, dict) else []
        return [
            {"id": str(item["id"]), "name": str(item.get("name") or item["id"])}
            for item in profiles
            if isinstance(item, dict) and item.get("id")
        ]

    async def design_voice(self, text: str, instruct: str) -> AudioChunk:
        """Generate a temporary VoiceDesign sample without creating a profile."""
        try:
            response = await self._client.post(
                "/design",
                json={
                    "text": text,
                    "language": self._config.qwen_tts_language,
                    "instruct": instruct,
                },
            )
            if response.status_code >= 400:
                raise QwenTTSServiceError(
                    f"VoiceDesign вернул ошибку {response.status_code}: "
                    f"{response.text[:300]}"
                )
            sample_rate = int(response.headers.get("X-Sample-Rate", "24000"))
            audio_format = response.headers.get("X-Audio-Format", "pcm_s16le")
            if sample_rate < 8000 or audio_format != "pcm_s16le":
                raise QwenTTSServiceError("VoiceDesign вернул неподдерживаемый аудиоформат.")
            if not response.content or len(response.content) % 2:
                raise QwenTTSServiceError("VoiceDesign вернул пустой или повреждённый PCM-поток.")
            return AudioChunk(data=response.content, sample_rate=sample_rate)
        except QwenTTSServiceError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise QwenTTSServiceError(f"Не удалось создать образец VoiceDesign: {exc}") from exc

    async def create_voice_profile(
        self,
        *,
        profile_id: str,
        name: str,
        description: str,
        reference_text: str,
        reference_wav: bytes,
    ) -> dict[str, str]:
        """Persist an approved VoiceDesign WAV as a Base VoiceRef profile."""
        payload = {
            "profile_id": profile_id,
            "name": name,
            "description": description,
            "reference_text": reference_text,
            "reference_wav_base64": base64.b64encode(reference_wav).decode("ascii"),
        }
        try:
            response = await self._client.post("/profiles/create", json=payload)
            if response.status_code >= 400:
                detail = response.text[:500]
                raise QwenTTSServiceError(
                    f"Не удалось сохранить голосовой профиль "
                    f"(runtime HTTP {response.status_code}): {detail}"
                )
            result = response.json()
            if not isinstance(result, dict) or not result.get("id"):
                raise QwenTTSServiceError("Runtime вернул некорректный ответ при создании профиля.")
            return {"id": str(result["id"]), "name": str(result.get("name") or name)}
        except QwenTTSServiceError:
            raise
        except (httpx.HTTPError, ValueError) as exc:
            raise QwenTTSServiceError(f"Не удалось сохранить голосовой профиль: {exc}") from exc

    async def generate_next_filler(self) -> dict[str, object]:
        """Ask the native runtime to generate one missing idle-time filler asset."""
        try:
            response = await self._client.post("/maintenance/generate-next", json={})
            if response.status_code == 409:
                return {"status": "busy"}
            response.raise_for_status()
            payload = response.json()
            return payload if isinstance(payload, dict) else {"status": "unknown"}
        except (httpx.HTTPError, ValueError) as exc:
            raise QwenTTSServiceError(f"Не удалось подготовить голосовую вставку: {exc}") from exc

    async def synthesize(
        self,
        text: str,
        settings: dict[str, object],
    ) -> AsyncIterator[AudioChunk]:
        emotion = str(settings.get("emotion", "neutral"))
        if emotion not in {
            "neutral",
            "happy",
            "sad",
            "curious",
            "empathetic",
            "excited",
            "concerned",
            "confident",
        }:
            emotion = "neutral"
        volume = float(settings.get("volume", self._config.tts_volume))
        raw_profile = settings.get("voice_profile_id", settings.get("profile_id", "standard"))
        profile_id = str(raw_profile).strip() or "standard"
        delivery = str(settings.get("delivery", "normal"))
        if delivery not in {"normal", "thoughtful", "hesitant", "warm", "excited", "calm"}:
            delivery = "normal"

        # Base receives a persistent VoiceRef. Emotion/delivery remain metadata for
        # Speech Behavior; VoiceDesign instructions are deliberately not sent here.
        payload = {
            "text": text,
            "language": self._config.qwen_tts_language,
            "profile_id": profile_id,
            "emotion": emotion,
            "delivery": delivery,
            "volume": volume,
        }
        frame_bytes = self._config.qwen_tts_chunk_frames * 2
        buffer = bytearray()
        received_bytes = 0

        try:
            async with self._client.stream("POST", "/stream", json=payload) as response:
                if response.status_code >= 400:
                    error_body = (await response.aread()).decode("utf-8", errors="replace")
                    raise QwenTTSServiceError(
                        f"Qwen3-TTS вернул ошибку {response.status_code}: {error_body[:300]}"
                    )
                try:
                    sample_rate = int(response.headers.get("X-Sample-Rate", "24000"))
                except ValueError as exc:
                    raise QwenTTSServiceError(
                        "Некорректный sample rate от Qwen3-TTS."
                    ) from exc
                if sample_rate < 8000:
                    raise QwenTTSServiceError("Некорректный sample rate от Qwen3-TTS.")
                audio_format = response.headers.get("X-Audio-Format", "pcm_s16le")
                if audio_format != "pcm_s16le":
                    raise QwenTTSServiceError(
                        f"Неподдерживаемый аудиоформат Qwen3-TTS: {audio_format}"
                    )

                async for part in response.aiter_bytes():
                    if not part:
                        continue
                    buffer.extend(part)
                    received_bytes += len(part)
                    aligned_length = len(buffer) - (len(buffer) % 2)
                    while aligned_length >= frame_bytes:
                        yield AudioChunk(
                            data=bytes(buffer[:frame_bytes]),
                            sample_rate=sample_rate,
                            channels=1,
                        )
                        del buffer[:frame_bytes]
                        aligned_length -= frame_bytes

                if len(buffer) % 2:
                    raise QwenTTSServiceError("Поток Qwen3-TTS завершился посреди PCM16-сэмпла.")
                if buffer:
                    yield AudioChunk(
                        data=bytes(buffer),
                        sample_rate=sample_rate,
                        channels=1,
                    )
                if received_bytes == 0:
                    raise QwenTTSServiceError("Qwen3-TTS вернул пустой аудиопоток.")
        except QwenTTSServiceError:
            raise
        except httpx.HTTPError as exc:
            raise QwenTTSServiceError(
                f"Локальный Qwen3-TTS streaming service недоступен: {exc}"
            ) from exc
        except Exception as exc:
            raise QwenTTSServiceError(f"Ошибка потока Qwen3-TTS: {exc}") from exc

    async def health_check(self) -> bool:
        try:
            response = await self._client.get("/health", timeout=2.0)
            return response.status_code == 200 and response.json().get("status") == "ok"
        except (httpx.HTTPError, ValueError):
            return False

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()
