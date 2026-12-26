#!/usr/bin/env bash
# Интерактивная установка Airi на новом компьютере.
# Спрашивает перед каждым действием и предлагает варианты под конфигурацию ПК.
# Не меняет системные пакеты, не перезаписывает существующие .env/БД без спроса
# и не скачивает модели без явного подтверждения пользователя.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND="$ROOT/backend"
FRONTEND="$ROOT/frontend"
TTS_RUNTIME="$ROOT/tts-runtime"
ENV_FILE="$BACKEND/.env"
ENV_EXAMPLE="$ROOT/.env.example"
VOICE_MODELS="$BACKEND/data/models/voice"
QWEN_PYTHON="$TTS_RUNTIME/.venv-ggml-opt/bin/python"
QWEN_LIBRARY="$TTS_RUNTIME/libqwen-abi5-vulkan.so"

AUTO_YES=0
NO_RUN=0

for arg in "$@"; do
  case "$arg" in
    -y|--yes) AUTO_YES=1 ;;
    --no-run) NO_RUN=1 ;;
    -h|--help)
      cat <<'EOF'
Использование: bash scripts/install.sh [--yes] [--no-run]

  --yes      принять рекомендованные ответы без запросов (скачивание моделей
             и создание Qwen-окружения по-прежнему требует явного выбора)
  --no-run   не запускать make dev после установки
EOF
      exit 0
      ;;
    *) echo "Неизвестный аргумент: $arg" >&2; exit 2 ;;
  esac
done

log()  { printf '\n==> %s\n' "$*"; }
info() { printf '    %s\n' "$*"; }
warn() { printf '    [!] %s\n' "$*" >&2; }
die()  { printf '\n[ошибка] %s\n' "$*" >&2; exit 1; }

ask() {
  # ask "Вопрос?" yes|no -> 0 (да) / 1 (нет)
  local prompt="$1" default="${2:-yes}" answer
  if (( AUTO_YES )); then
    [[ "$default" == "yes" ]] && return 0 || return 1
  fi
  [[ -t 0 ]] || die "Нет интерактивного ввода. Запустите скрипт из терминала или добавьте --yes."
  if [[ "$default" == "yes" ]]; then
    read -r -p "$prompt [Y/n]: " answer || answer=""
    [[ -z "$answer" || "$answer" =~ ^[Yy] ]]
  else
    read -r -p "$prompt [y/N]: " answer || answer=""
    [[ "$answer" =~ ^[Yy] ]]
  fi
}

ask_choice() {
  # ask_choice "Вопрос" "вариант1" "вариант2" ... ; результат в CHOICE (1..N)
  local prompt="$1"; shift
  local answer i
  (( AUTO_YES )) && { CHOICE=1; return 0; }
  [[ -t 0 ]] || die "Нет интерактивного ввода. Запустите скрипт из терминала или добавьте --yes."
  printf '\n%s\n' "$prompt"
  for ((i = 1; i <= $#; i++)); do
    printf '  %d) %s\n' "$i" "${!i}"
  done
  while true; do
    read -r -p "Выбор [1]: " answer || answer=""
    [[ -z "$answer" ]] && { CHOICE=1; return 0; }
    [[ "$answer" =~ ^[0-9]+$ ]] && (( answer >= 1 && answer <= $# )) && {
      CHOICE="$answer"; return 0
    }
    warn "Введите число от 1 до $#."
  done
}

command_present() { command -v "$1" >/dev/null 2>&1; }

DISTRO_ID="unknown"
DISTRO_NAME="$(uname -s)"
DISTRO_FAMILY="unknown"

detect_distro() {
  DISTRO_ID="unknown"
  DISTRO_NAME="$(uname -s)"
  DISTRO_FAMILY="unknown"
  if [[ -r /etc/os-release ]]; then
    local id="" id_like="" pretty=""
    while IFS='=' read -r key value; do
      value="${value%\"}"; value="${value#\"}"
      case "$key" in
        ID) id="$value" ;;
        ID_LIKE) id_like="$value" ;;
        PRETTY_NAME) pretty="$value" ;;
      esac
    done < /etc/os-release
    DISTRO_ID="${id:-unknown}"
    [[ -n "$pretty" ]] && DISTRO_NAME="$pretty"
    local probe="$id $id_like"
    case "$probe" in
      *debian*|*ubuntu*) DISTRO_FAMILY="debian" ;;
      *arch*) DISTRO_FAMILY="arch" ;;
      *fedora*|*rhel*|*centos*|*rocky*|*almalinux*) DISTRO_FAMILY="redhat" ;;
      *suse*) DISTRO_FAMILY="suse" ;;
    esac
  fi
}

pkg_name() {
  # Имя пакета в пакетном менеджере текущего дистрибутива.
  local base="$1"
  case "$DISTRO_FAMILY:$base" in
    arch:python3) echo python ;;
    arch:node) echo nodejs ;;
    arch:npm) echo npm ;;
    arch:make) echo make ;;
    arch:curl) echo curl ;;
    arch:git) echo git ;;
    arch:bzip2) echo bzip2 ;;
    arch:uv) echo uv ;;
    arch:ollama) echo ollama ;;
    arch:vulkan-loader) echo vulkan-icd-loader ;;
    debian:python3) echo python3 ;;
    debian:node) echo nodejs ;;
    debian:uv) echo uv ;;
    debian:vulkan-loader) echo libvulkan1 ;;
    redhat:python3) echo python3 ;;
    redhat:node) echo nodejs ;;
    redhat:uv) echo uv ;;
    redhat:vulkan-loader) echo vulkan-loader ;;
    suse:python3) echo python3 ;;
    suse:node) echo nodejs ;;
    suse:vulkan-loader) echo libvulkan1 ;;
    *:node) echo nodejs ;;
    *:vulkan-loader) echo libvulkan1 ;;
    *) echo "$base" ;;
  esac
}

install_hint() {
  # install_hint <базовое_имя>... -> команда установки пакетов для дистрибутива.
  local names=() name
  for name in "$@"; do
    names+=("$(pkg_name "$name")")
  done
  case "$DISTRO_FAMILY" in
    arch) echo "sudo pacman -S --needed ${names[*]}" ;;
    debian) echo "sudo apt-get update && sudo apt-get install -y ${names[*]}" ;;
    redhat) echo "sudo dnf install -y ${names[*]}" ;;
    suse) echo "sudo zypper install -y ${names[*]}" ;;
    *) echo "установите пакеты вручную: ${names[*]}" ;;
  esac
}

vulkan_available() {
  if command_present ldconfig && ldconfig -p 2>/dev/null | grep -q 'libvulkan\.so\.1'; then
    return 0
  fi
  local p
  for p in /usr/lib/x86_64-linux-gnu/libvulkan.so.1 /usr/lib/libvulkan.so.1 \
           /usr/lib64/libvulkan.so.1 /usr/lib/aarch64-linux-gnu/libvulkan.so.1; do
    [[ -e "$p" ]] && return 0
  done
  return 1
}

download_file() {
  # download_file <url> <файл> [название]
  # Докачивает частично скачанный файл, делает повторы при сетевых сбоях
  # и заменяет целевой файл только после успешного скачивания.
  local url="$1" dest="$2" label="${3:-$(basename "$2")}" part
  command_present curl || die "curl не найден. Установите: $(install_hint curl ca-certificates)"
  mkdir -p "$(dirname "$dest")"
  part="$dest.part"
  info "Скачивание: $label"
  info "  $url"
  if ! curl -fL --retry 3 --retry-delay 2 --connect-timeout 20 --progress-bar \
      -C - -o "$part" "$url"; then
    # Сервер мог не поддержать докачку — скачиваем с нуля один раз.
    warn "Не удалось докачать $label, пробуем скачать заново."
    rm -f "$part"
    if ! curl -fL --retry 3 --retry-delay 2 --connect-timeout 20 --progress-bar \
        -o "$part" "$url"; then
      rm -f "$part"
      die "Не удалось скачать $label ($url)"
    fi
  fi
  mv -f "$part" "$dest"
}

extract_tar_bz2() {
  # extract_tar_bz2 <архив> <каталог> [--strip-components=1]
  local archive="$1" dest="$2" strip="${3:-}"
  local tmp
  tmp="$(mktemp -d "${TMPDIR:-/tmp}/airi-extract-XXXXXX")"
  if command_present tar && command_present bzip2; then
    tar -xjf "$archive" -C "$tmp"
  elif command_present python3; then
    python3 -c '
import sys, tarfile
with tarfile.open(sys.argv[1], "r:bz2") as tf:
    tf.extractall(sys.argv[2], filter="data")
' "$archive" "$tmp"
  else
    rm -rf "$tmp"
    die "Нужен tar с bzip2 или python3 для распаковки. Установите: $(install_hint bzip2 python3)"
  fi
  mkdir -p "$dest"
  local src="$tmp"
  if [[ "$strip" == "strip" ]]; then
    local entries=()
    mapfile -t entries < <(find "$tmp" -mindepth 1 -maxdepth 1)
    if (( ${#entries[@]} == 1 )) && [[ -d "${entries[0]}" ]]; then
      src="${entries[0]}"
    fi
  fi
  cp -a "$src"/. "$dest"/
  rm -rf "$tmp"
}

read_env_value() {
  local key="$1" file="${2:-$ENV_FILE}" line
  [[ -f "$file" ]] || return 0
  line="$(grep -E "^[[:space:]]*${key}=" "$file" | tail -1 || true)"
  [[ -n "$line" ]] || return 0
  printf '%s' "${line#*=}" | tr -d '\r' | sed -e 's/^"//' -e 's/"$//'
}

set_env_value() {
  local key="$1" value="$2" file="${3:-$ENV_FILE}" tmp
  if grep -qE "^[[:space:]]*${key}=" "$file"; then
    tmp="$(mktemp)"
    awk -v k="$key" -v v="$value" '
      $0 ~ "^[[:space:]]*" k "=" { print k "=" v; next }
      { print }
    ' "$file" > "$tmp"
    mv "$tmp" "$file"
  else
    printf '%s=%s\n' "$key" "$value" >> "$file"
  fi
}

json_field() {
  # Забирает список имён моделей из ответа Ollama /api/tags без jq.
  if command_present python3; then
    python3 -c '
import json, sys
try:
    data = json.load(sys.stdin)
    print("\n".join(str(m.get("name") or m.get("model") or "") for m in data.get("models", [])))
except Exception:
    pass
'
  else
    grep -o '"name"[[:space:]]*:[[:space:]]*"[^"]*"' | sed -E 's/.*"([^"]+)"$/\1/'
  fi
}

ollama_request() {
  local url="$1" payload="${2:-}"
  if [[ -n "$payload" ]]; then
    curl -fsS --max-time 5 -H 'Content-Type: application/json' -d "$payload" "$url" 2>/dev/null || return 1
  else
    curl -fsS --max-time 3 "$url" 2>/dev/null || return 1
  fi
}

embedding_dimension() {
  local model="$1" response
  command_present python3 || return 0
  response="$(ollama_request "$OLLAMA_URL/api/embed" "{\"model\":\"$model\",\"input\":\"probe\"}")" || return 0
  python3 -c '
import json, sys
try:
    vec = json.load(sys.stdin).get("embeddings", [[]])[0]
    if isinstance(vec, list) and vec:
        print(len(vec))
except Exception:
    pass
' <<< "$response"
}

check_prerequisites() {
  log "Проверка окружения и конфигурации ПК"
  local os_name cpu ram_mb disk_free gpu="не обнаружен" vulkan="нет"
  os_name="$(uname -s)"
  cpu="$(getconf _NPROCESSORS_ONLN 2>/dev/null || echo '?')"
  if command_present free; then
    ram_mb="$(free -m | awk '/^Mem:/{print $2}')"
  else
    ram_mb="$(awk '/MemTotal:/{print int($2/1024)}' /proc/meminfo 2>/dev/null || echo '?')"
  fi
  disk_free="$(df -h "$ROOT" | awk 'NR==2{print $4}')"
  if command_present nvidia-smi && nvidia-smi --query-gpu=name --format=csv,noheader >/dev/null 2>&1; then
    gpu="$(nvidia-smi --query-gpu=name --format=csv,noheader | head -1)"
    vulkan="есть (NVIDIA)"
  elif vulkan_available; then
    vulkan="есть (Vulkan)"
    gpu="Vulkan-устройство"
  fi

  info "ОС: $DISTRO_NAME ($DISTRO_ID, семейство: $DISTRO_FAMILY) | CPU: $cpu | RAM: ${ram_mb} МБ | свободно на диске: $disk_free"
  info "GPU: $gpu | Vulkan: $vulkan"
  [[ "$os_name" == "Linux" ]] || warn "Проект рассчитан на Linux; на других ОС возможны отличия."
  if [[ "$DISTRO_FAMILY" == "unknown" ]]; then
    info "Дистрибутив не распознан по /etc/os-release; команды установки пакетов покажу вручную."
  fi

  local missing=()
  for tool in uv node npm curl python3; do
    if command_present "$tool"; then
      info "$tool: $(command "$tool" --version 2>&1 | head -1)"
    else
      warn "$tool не найден — без него установка неполная (системные пакеты скрипт не ставит)."
      missing+=("$tool")
    fi
  done
  for tool in git make bzip2; do
    if command_present "$tool"; then
      info "$tool: найдено"
    else
      warn "$tool не найден — может понадобиться при сборке или распаковке."
      missing+=("$tool")
    fi
  done
  command_present ollama && info "ollama: установлена" || warn "ollama не найдена: для LLM понадобится Ollama (https://ollama.com)."

  if (( ${#missing[@]} > 0 )); then
    info "Поставьте недостающие пакеты: $(install_hint "${missing[@]}")"
    info "uv можно также поставить так: curl -LsSf https://astral.sh/uv/install.sh | sh"
  fi
  if ! command_present uv || ! command_present node || ! command_present npm; then
    warn "Установите недостающие инструменты (uv, Node.js 20+, npm) и запустите скрипт снова."
    info "Пример для вашей системы: $(install_hint uv node npm)"
    ask "Продолжить частичную установку?" no || exit 1
  fi

  # Рекомендация под железо
  if [[ "$ram_mb" =~ ^[0-9]+$ ]] && (( ram_mb < 4096 )); then
    info "Рекомендация для этого ПК: текстовый режим или лёгкая модель, Qwen3-TTS не запускать."
  elif [[ "$vulkan" == "есть"* ]]; then
    info "Рекомендация для этого ПК: доступен Qwen3-TTS GGUF/Vulkan при наличии runtime и моделей."
  else
    info "Рекомендация для этого ПК: Piper/TTS или текстовый режим (без Vulkan Qwen не запустится)."
    info "Vulkan-loader для Qwen: $(install_hint vulkan-loader)"
    case "$DISTRO_FAMILY" in
      arch)
        info "Драйверы Vulkan (Arch): sudo pacman -S --needed vulkan-radeon (AMD) | vulkan-intel (Intel) | nvidia-utils (NVIDIA)"
        ;;
      debian)
        info "Драйверы Vulkan (Debian/Ubuntu): sudo apt-get install -y mesa-vulkan-drivers"
        ;;
    esac
  fi
}

install_dependencies() {
  if ask "Установить зависимости Backend (uv sync)?" yes; then
    command_present uv || die "uv не найден."
    log "uv sync (backend)"
    (cd "$BACKEND" && uv sync)
  fi
  if ask "Установить зависимости Frontend (npm install)?" yes; then
    command_present npm || die "npm не найден."
    log "npm install (frontend)"
    (cd "$FRONTEND" && npm install)
  fi
}

configure_env() {
  [[ -f "$ENV_EXAMPLE" ]] || die "Не найден шаблон $ENV_EXAMPLE"

  local regenerate=0
  if [[ -f "$ENV_FILE" ]]; then
    info "Найден существующий $ENV_FILE"
    if ask "Сохранить существующий backend/.env?" yes; then
      :
    else
      ask "Создать новый backend/.env из шаблона (старый скопируем в .bak)?" yes || die "Отменено пользователем."
      cp "$ENV_FILE" "$ENV_FILE.bak.$(date +%Y%m%d-%H%M%S)"
      regenerate=1
    fi
  else
    regenerate=1
  fi

  if (( regenerate )); then
    log "Создание backend/.env из .env.example"
    cp "$ENV_EXAMPLE" "$ENV_FILE"
  fi

  OLLAMA_URL="$(read_env_value OLLAMA_BASE_URL)"
  [[ -n "$OLLAMA_URL" ]] || OLLAMA_URL="http://127.0.0.1:11434"

  local ollama_online=0 models="" embed_model="" chat_model=""
  if command_present curl && ollama_request "$OLLAMA_URL/api/tags" >/dev/null; then
    ollama_online=1
    models="$(ollama_request "$OLLAMA_URL/api/tags" | json_field)"
    embed_model="$(printf '%s\n' "$models" | grep -i 'embed' | head -1 || true)"
    chat_model="$(printf '%s\n' "$models" | grep -vi 'embed' | head -1 || true)"
  fi

  # Embedding-модель для семантического поиска памяти.
  local current_embed
  current_embed="$(read_env_value MEMORY_EMBEDDING_MODEL)"
  if [[ -z "$current_embed" && "$ollama_online" == 1 ]]; then
    if [[ -n "$embed_model" ]]; then
      if ask "Найдена embedding-модель '$embed_model'. Включить семантический поиск памяти?" yes; then
        local dim
        dim="$(embedding_dimension "$embed_model")"
        set_env_value MEMORY_EMBEDDING_MODEL "$embed_model"
        [[ -n "$dim" ]] && set_env_value MEMORY_EMBEDDING_DIMENSION "$dim"
        info "MEMORY_EMBEDDING_MODEL=$embed_model" "${dim:+MEMORY_EMBEDDING_DIMENSION=$dim}"
      fi
    elif ask "Embedding-модель не установлена. Скачать qwen3-embedding:0.6b (~400 МБ)?" no; then
      command_present ollama || die "ollama не найдена."
      ollama pull qwen3-embedding:0.6b
      embed_model="qwen3-embedding:0.6b"
      local dim
      dim="$(embedding_dimension "$embed_model")"
      set_env_value MEMORY_EMBEDDING_MODEL "$embed_model"
      [[ -n "$dim" ]] && set_env_value MEMORY_EMBEDDING_DIMENSION "$dim"
    else
      info "Оставляем только FTS5-поиск (MEMORY_EMBEDDING_MODEL пусто)."
    fi
  fi

  # Чат-модель Ollama.
  if [[ "$ollama_online" == 1 && -z "$chat_model" ]]; then
    if ask "В Ollama нет чат-моделей. Скачать qwen3.5:4b (~3.3 ГБ)?" no; then
      command_present ollama || die "ollama не найдена."
      ollama pull qwen3.5:4b
      info "Чат-модель qwen3.5:4b установлена; выберите её в интерфейсе."
    else
      warn "Без чат-модели Ollama ответы генерироваться не будут."
    fi
  elif [[ -n "$chat_model" ]]; then
    info "Доступные чат-модели Ollama: $chat_model (выберите модель в интерфейсе)."
  fi
}

setup_voice() {
  local qwen_ok=0 models_ok=0 stt_ready=0 piper_ready=0
  local stt_dir="$VOICE_MODELS/stt" piper="$VOICE_MODELS/ru_RU-dmitri-medium.onnx"
  [[ -x "$QWEN_PYTHON" && -f "$QWEN_LIBRARY" ]] && qwen_ok=1
  [[ -d "$VOICE_MODELS/qwen3-tts-gguf" || -d "$VOICE_MODELS/profiles" ]] && models_ok=1
  [[ -d "$stt_dir" ]] && find "$stt_dir" -maxdepth 2 -type f | grep -q . && stt_ready=1
  [[ -f "$piper" && -f "$piper.json" ]] && piper_ready=1

  if (( qwen_ok && models_ok )) && "$QWEN_PYTHON" -c 'import qwentts_cpp_cpu' >/dev/null 2>&1; then
    info "Qwen3-TTS runtime и модели найдены — голос будет доступен."
    set_env_value VOICE_ENABLED true
    set_env_value TTS_PROVIDER qwen3_tts
    return 0
  fi

  if (( stt_ready && piper_ready )); then
    if ask "Найдены готовые модели Sherpa STT и Piper TTS. Включить этот голос?" yes; then
      set_env_value VOICE_ENABLED true
      set_env_value TTS_PROVIDER piper
      set_env_value TTS_MODEL_PATH "./data/models/voice/ru_RU-dmitri-medium.onnx"
      info "Голос настроен на Sherpa STT + Piper TTS без скачивания."
      return 0
    fi
  fi

  log "Настройка голоса"
  info "Qwen runtime: $( (( qwen_ok )) && echo 'найден' || echo 'не найден' ) | модели Qwen: $( (( models_ok )) && echo 'найдены' || echo 'не найдены' )"
  ask_choice "Что делать с голосовым режимом?" \
    "Оставить текстовый режим (рекомендуется, если нет готового runtime или Vulkan)" \
    "Перенести готовый Qwen3-TTS runtime с другого компьютера/диска" \
    "Настроить Sherpa STT + Piper TTS (маленькие модели, без Vulkan)" \
    "Вывести инструкции для ручной установки Qwen3-TTS" \
    "Включить голос, но настроить позже"

  case "$CHOICE" in
    1)
      set_env_value VOICE_ENABLED false
      info "Голос выключен: текстовый режим работает без моделей и runtime."
      ;;
    2)
      local src
      read -r -p "Путь к каталогу tts-runtime с .venv-ggml-opt: " src || src=""
      [[ -d "$src/.venv-ggml-opt" && -f "$src/libqwen-abi5-vulkan.so" ]] || die "В $src нет .venv-ggml-opt и libqwen-abi5-vulkan.so"
      cp -a "$src/.venv-ggml-opt" "$TTS_RUNTIME/"
      cp -a "$src/libqwen-abi5-vulkan.so" "$TTS_RUNTIME/"
      "$QWEN_PYTHON" -c 'import qwentts_cpp_cpu' >/dev/null 2>&1 || warn "Импорт qwentts_cpp_cpu не прошёл: проверьте версию Python и Vulkan на этом ПК."
      set_env_value VOICE_ENABLED true
      set_env_value TTS_PROVIDER qwen3_tts
      ;;
    3)
      if (( stt_ready && piper_ready )) || ask "Скачать модель Sherpa STT (~50 МБ) и Piper TTS (~60 МБ)?" yes; then
        command_present curl || die "curl не найден. Установите: $(install_hint curl ca-certificates)"
        if ! (( stt_ready && piper_ready )); then
          local stt_archive
          stt_archive="$(mktemp -d "${TMPDIR:-/tmp}/airi-stt-XXXXXX")/sherpa-onnx-small-zipformer-ru.tar.bz2"
          download_file \
            "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-small-zipformer-ru-2024-09-18.tar.bz2" \
            "$stt_archive" "модель Sherpa STT (~50 МБ)"
          info "Распаковка модели Sherpa STT в $stt_dir"
          extract_tar_bz2 "$stt_archive" "$stt_dir" strip
          rm -rf "$(dirname "$stt_archive")"
          download_file \
            "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx" \
            "$piper" "голос Piper TTS (~60 МБ)"
          download_file \
            "https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx.json" \
            "$piper.json" "конфигурация голоса Piper"
        fi
        set_env_value VOICE_ENABLED true
        set_env_value TTS_PROVIDER piper
        set_env_value TTS_MODEL_PATH "./data/models/voice/ru_RU-dmitri-medium.onnx"
        info "Голосовой режим настроен на Sherpa STT + Piper TTS."
      else
        info "Модели не скачаны; голос останется выключенным."
        set_env_value VOICE_ENABLED false
      fi
      ;;
    4)
      info "Инструкции — docs/VOICE_ENGINE.md и docs/SPEECH_BEHAVIOR.md."
      info "Нужны: tts-runtime/.venv-ggml-opt (с qwentts_cpp_cpu), libqwen-abi5-vulkan.so,"
      info "модели в backend/data/models/voice/qwen3-tts-gguf и STT в stt/."
      set_env_value VOICE_ENABLED false
      ;;
    5)
      set_env_value VOICE_ENABLED true
      warn "Голос включён без проверенного runtime: при запуске будет ошибка TTS/STT, текстовый чат продолжит работать."
      ;;
  esac
}

migrate_database() {
  ask "Проверить и применить миграции SQLite (с резервной копией)?" yes || return 0
  command_present uv || return 0
  local db_url db_path backup copy_path
  db_url="$(read_env_value DATABASE_URL)"
  [[ -n "$db_url" ]] || db_url="sqlite+aiosqlite:///./data/companion.db"
  db_path="${db_url#sqlite+aiosqlite:///}"
  [[ "$db_path" != /* ]] && db_path="$BACKEND/$db_path"

  log "Проверка и миграция SQLite"
  mkdir -p "$(dirname "$db_path")"
  db_path="$(cd "$(dirname "$db_path")" && pwd)/$(basename "$db_path")"

  if [[ -f "$db_path" ]]; then
    backup="$db_path.bak.$(date +%Y%m%d-%H%M%S)"
    cp "$db_path" "$backup"
    info "Резервная копия: $backup"
    # Сначала проверяем миграцию на копии, чтобы не порвать рабочую БД.
    copy_path="$(mktemp "${TMPDIR:-/tmp}/airi-migration-XXXXXX.db")"
    cp "$db_path" "$copy_path"
    (cd "$BACKEND" && uv run --app-dir src python -c \
      "from companion.db.migrations import run_migrations; run_migrations('sqlite+aiosqlite:///$copy_path')")
    rm -f "$copy_path"
  fi
  (cd "$BACKEND" && uv run --app-dir src python -c \
    "from companion.db.migrations import run_migrations; run_migrations('$db_url')")
  info "БД готова: $db_path"
}

smoke_check() {
  if ask "Проверить установку (импорт backend + сборка frontend)?" yes; then
    log "Проверка"
    (cd "$BACKEND" && uv run --app-dir src python -c 'from companion.main import create_app; print("backend OK")')
    (cd "$FRONTEND" && npm run build >/dev/null && echo "frontend OK")
  fi
}

main() {
  printf '\n=== Установка Airi ===\n'
  detect_distro
  check_prerequisites
  install_dependencies
  configure_env
  setup_voice
  migrate_database
  smoke_check

  log "Установка завершена"
  info "Backend: $BACKEND/.env | БД: $(read_env_value DATABASE_URL)"
  info "Запуск: make dev (backend :8000, frontend :5173, Qwen3-TTS :8765 при наличии runtime)"
  if (( NO_RUN )); then
    info "Флаг --no-run: приложение не запускалось."
  elif ask "Запустить Airi сейчас (make dev)?" yes; then
    exec make -C "$ROOT" dev
  fi
}

main
