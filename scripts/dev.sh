#!/usr/bin/env bash
# Одной командой поднимает backend и frontend. Отдельные команды остаются доступными.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

(
  cd "$ROOT/backend"
  uv run uvicorn companion.main:app --app-dir src --reload --host 127.0.0.1 --port 8000
) &
BACKEND_PID=$!

(
  cd "$ROOT/frontend"
  npm run dev -- --host 127.0.0.1
) &
FRONTEND_PID=$!

(
  cd "$ROOT/tts-runtime"
  QWEN_TTS_BACKEND=vulkan
  QWEN_TTS_USE_FA=true
  QWEN_TTS_MODEL_DIR="$(realpath ../backend/data/models/voice/qwen3-tts-gguf)"
  QWEN_TTS_VOICE_PROFILES_DIR="$(realpath ../backend/data/models/voice/profiles)"
  QWEN_TTS_LIBRARY_PATH="$(realpath ./libqwen-abi5-vulkan.so)"
  .venv-ggml-opt/bin/python qwen_ggml_service.py
) &
TTS_PID=$!

trap 'kill "$BACKEND_PID" "$FRONTEND_PID" "TTS_PID" 2>/dev/null || true' EXIT INT TERM
wait
