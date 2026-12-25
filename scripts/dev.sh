#!/usr/bin/env bash
# Одной командой поднимает backend, frontend и Qwen3-TTS runtime.
# Отдельные команды остаются доступными (см. Makefile).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
QWEN_PYTHON="$ROOT/tts-runtime/.venv-ggml-opt/bin/python"
QWEN_LIBRARY="$ROOT/tts-runtime/libqwen-abi5-vulkan.so"

QWEN_READY=0
if [[ -x "$QWEN_PYTHON" && -f "$QWEN_LIBRARY" ]]; then
  QWEN_READY=1
else
  echo "Qwen3-TTS runtime не найден: запускаем backend и frontend без :8765 (текстовый режим или Piper)." >&2
fi

PIDS=()
cleanup() {
  trap - EXIT
  # Каждый сервис запущен в собственной группе процессов (setsid), поэтому
  # завершаем сразу всю группу, включая дочерние uvicorn --reload / npm.
  for pid in "${PIDS[@]}"; do
    kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

# setsid + exec: $! совпадает с PID реального сервиса и его PGID.
setsid bash -c 'cd "$1/backend" && exec uv run uvicorn companion.main:app --app-dir src --reload --host 127.0.0.1 --port 8000' _ "$ROOT" &
PIDS+=("$!")

setsid bash -c 'cd "$1/frontend" && exec npm run dev -- --host 127.0.0.1' _ "$ROOT" &
PIDS+=("$!")

if (( QWEN_READY )); then
  setsid env \
    QWEN_TTS_BACKEND=vulkan \
    QWEN_TTS_USE_FA=true \
    QWEN_TTS_MODEL_DIR="$ROOT/backend/data/models/voice/qwen3-tts-gguf" \
    QWEN_TTS_VOICE_PROFILES_DIR="$ROOT/backend/data/models/voice/profiles" \
    QWEN_TTS_LIBRARY_PATH="$QWEN_LIBRARY" \
    bash -c 'cd "$1/tts-runtime" && exec "$2" qwen_ggml_service.py' _ "$ROOT" "$QWEN_PYTHON" &
  PIDS+=("$!")
  echo "Airi dev запущен: backend :8000, frontend :5173, Qwen3-TTS :8765"
else
  echo "Airi dev запущен: backend :8000, frontend :5173"
fi

# Если любой сервис завершится (включая ошибку), остановим остальные.
set +e
wait -n "${PIDS[@]}"
status=$?
set -e
echo "Один из сервисов завершился (код $status); останавливаем остальные." >&2
exit "$status"
