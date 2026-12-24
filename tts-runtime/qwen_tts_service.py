"""Минимальный локальный HTTP-сервис поверх Qwen3-TTS VoiceDesign.

Запускается в отдельном Python 3.12 окружении, чтобы не трогать основной venv 3.14.
Отдаёт PCM16 mono; backend сам разбивает его на AudioChunk для WebSocket.
"""

import os

import numpy as np
import torch
from fastapi import FastAPI
from pydantic import BaseModel, Field
from qwen_tts import Qwen3TTSModel
from fastapi.responses import Response

MODEL_DIR = os.environ.get(
    "QWEN_TTS_MODEL_DIR",
    "../backend/data/models/voice/qwen3-tts",
)
DEVICE = os.environ.get("QWEN_TTS_DEVICE", "cpu")
DTYPE_NAME = os.environ.get("QWEN_TTS_DTYPE", "float32" if DEVICE == "cpu" else "bfloat16")
DTYPE = torch.bfloat16 if DTYPE_NAME == "bfloat16" else torch.float32

app = FastAPI(title="Airi Qwen3-TTS runtime")
model = Qwen3TTSModel.from_pretrained(MODEL_DIR, device_map=DEVICE, dtype=DTYPE)


class SynthesisRequest(BaseModel):
    text: str = Field(min_length=1, max_length=1000)
    language: str = "Russian"
    instruct: str = ""
    speed: float = Field(default=1.0, ge=0.25, le=4.0)
    volume: float = Field(default=1.0, ge=0.0, le=2.0)


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok", "model": MODEL_DIR, "device": DEVICE, "dtype": DTYPE_NAME}


@app.post("/synthesize")
def synthesize(payload: SynthesisRequest) -> Response:
    wavs, sample_rate = model.generate_voice_design(
        text=payload.text,
        instruct=payload.instruct,
        language=payload.language,
        non_streaming_mode=True,
    )
    audio = np.asarray(wavs[0], dtype=np.float32)
    if audio.ndim > 1:
        audio = audio.mean(axis=-1)
    if payload.speed != 1.0:
        length = max(1, int(len(audio) / payload.speed))
        positions = np.linspace(0, len(audio) - 1, length)
        audio = np.interp(positions, np.arange(len(audio)), audio).astype(np.float32)
    audio = np.clip(audio * payload.volume, -1.0, 1.0)
    pcm = (audio * 32767).astype("<i2").tobytes()
    return Response(content=pcm, media_type="application/octet-stream",
                    headers={"X-Sample-Rate": str(int(sample_rate))})
