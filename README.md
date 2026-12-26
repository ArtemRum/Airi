# Airi — AI Companion (Prototype 0.2, Voice Engine)

Локальное приложение для общения с языковой моделью через Ollama. Текстовый чат и голосовой
интерфейс используют один и тот же `ChatService`, одну историю в SQLite и один WebSocket.
Аватар и автономные действия пока не реализованы. Память работает полностью: Airi
извлекает факты из разговоров (текстовых и голосовых), ищет их гибридным поиском,
использует в новых диалогах и консолидирует в фоне (см. [MEMORY_SYSTEM.md](docs/MEMORY_SYSTEM.md)).

## Возможности текущей версии

- Запуск локально на Linux, backend слушает только `127.0.0.1`.
- Список моделей Ollama и выбор модели в интерфейсе.
- Текстовый чат с потоковым выводом ответа.
- **Голосовой Push-to-Talk**: кнопка микрофона → запись → локальный STT → тот же ChatService.
- **Потоковый TTS**: ответ разбивается на предложения и озвучивается по мере генерации,
  не дожидаясь окончания LLM.
- WebSocket-протокол с метаданными аудио, бинарными PCM16-фреймами и ACK после фактического
  воспроизведения.
- **Airi Setup Wizard**: короткое интерактивное знакомство (8 вопросов + итоговый предпросмотр)
  превращает ответы в согласованную конфигурацию Profile и Persona Engine; показывает статус
  желаемых возможностей и не выдает разрешений на нереализованные действия
  (см. [SETUP_WIZARD.md](docs/SETUP_WIZARD.md)).
- **Личность Airi**: имя, характер, предпочтения и описание голоса хранятся в SQLite; мастер первого запуска и редактирование в Settings.
- **Persona Engine**: устойчивая Identity, 8 черт характера с ограниченной адаптацией,
  персистентное эмоциональное состояние с плавным decay, согласованное выражение хода для
  Speech Behavior, предложения адаптации с подтверждением и политика инициативности.
  Настройка — вкладка «Личность» в Settings; API — `/api/v1/persona*`
  (см. [PERSONA_ENGINE.md](docs/PERSONA_ENGINE.md)).
- **ResourceCoordinator**: активный диалог и голос не конкуренты фоновым задачам памяти и
  подготовки филлеров; у фоновых задач есть приоритеты, а начало диалога прерывает текущую
  фоновую задачу и возвращает её в очередь. После долгого простоя освобождаются модели
  Ollama и Qwen3-TTS, а RSS/CPU их процессов видны в `/health` и ограничивают фон по
  настраиваемому бюджету. Снимок состояния — в `GET /api/v1/health` (`resources`, `models`).
- **Эмоции речи**: LLM помечает фразы невидимыми тегами `[expression:...]`, TTS-пайплайн
  получает эмоцию и манеру. Для Qwen3-TTS Base это влияет на паузы/вставки Speech Behavior,
  а не на перепроектирование сохранённого тембра.
- **Qwen3-TTS GGUF/Vulkan** через нативный `qwentts.cpp` runtime и HTTP chunked PCM16; Piper доступен как отдельный альтернативный провайдер.
- **Speech Behavior**: естественные паузы и технические loop-вставки («м-м-м», «э-э») только
  на время длительной задержки TTS; сами разговорные заминки («нуу...», «как бы...») являются
  частью содержания ответа LLM (`VOICE_NATURAL_DISFLUENCIES_ENABLED`).
- Ручное прерывание: в сохранённый текст попадают только полностью воспроизведённые предложения.
- Несколько разговоров, история сохраняется в SQLite и восстанавливается после перезапуска.
- **Память**: после завершённого текста или голоса Airi извлекает факты через локальную
  LLM, сохраняет эпизоды и источники, ищет гибридным поиском (FTS5 + embeddings Ollama + RRF)
  и подмешивает релевантные записи в следующий разговор. Sleep Engine консолидирует
  память в фоне; Core Memory меняется только с вашего подтверждения.
  Управление — через раздел «Память» в интерфейсе и `/api/v1/memory*`.
- Статусы сообщений: `pending`, `completed`, `failed`, `interrupted`.
- Приложение работает без Ollama, без STT и без TTS: текстовый режим остаётся доступным.

## Требования

- Python **3.12+** и [uv](https://docs.astral.sh/uv/)
- Node.js **20+** и npm
- Локальный [Ollama](https://ollama.com/) с установленной моделью
- Для STT: **sherpa-onnx** + русская модель (установка вручную, см. [docs/VOICE_ENGINE.md](docs/VOICE_ENGINE.md)).
- Для основного TTS: уже настроенные GGUF-модели Qwen3-TTS, `qwentts.cpp`, Vulkan `.so` и Python 3.12 окружение `.venv-ggml-opt` в `tts-runtime/` (см. [docs/QWEN_TTS.md](docs/QWEN_TTS.md)).
- Для альтернативного TTS: **piper-tts** + голосовая модель Piper.

## Быстрый старт: копируй и запускай (Linux: Debian/Ubuntu и Arch)

Все команды ниже можно выполнить подряд. Они ставят только недостающие
инструменты и модели; пароли и ключи не требуются. Установщик сам определяет
дистрибутив по `/etc/os-release` и подсказывает команду установки пакетов для
Debian/Ubuntu, Arch/Manjaro и других Arch-like систем (а также Fedora/SUSE).

### 1. Инструменты и Ollama (один раз)

Debian/Ubuntu:

```bash
sudo apt-get update && sudo apt-get install -y curl ca-certificates git make bzip2 python3
curl -LsSf https://astral.sh/uv/install.sh | sh
curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.1/install.sh | bash
export PATH="$HOME/.local/bin:$PATH"
export NVM_DIR="$HOME/.nvm"; . "$NVM_DIR/nvm.sh"; nvm install 22 && nvm use 22 && nvm alias default 22
curl -fsSL https://ollama.com/install.sh | sh
ollama serve      # в отдельном терминале; пропустите, если Ollama уже запущена как сервис
```

Arch Linux / Manjaro / EndeavourOS (Arch-like):

```bash
sudo pacman -S --needed curl ca-certificates git make bzip2 python nodejs npm
sudo pacman -S --needed uv        # или: curl -LsSf https://astral.sh/uv/install.sh | sh
sudo pacman -S --needed ollama    # или: curl -fsSL https://ollama.com/install.sh | sh
sudo systemctl enable --now ollama
```

Для Qwen3-TTS GGUF/Vulkan нужны Vulkan loader и драйверы: на Arch это
`sudo pacman -S --needed vulkan-icd-loader` плюс `vulkan-radeon` (AMD),
`vulkan-intel` (Intel) или `nvidia-utils` (NVIDIA); на Debian/Ubuntu —
`libvulkan1` и `mesa-vulkan-drivers`.

### 2. Модели Ollama (чат + семантическая память)

```bash
ollama pull qwen3.5:4b
ollama pull qwen3-embedding:0.6b
```

### 3. Голос: Sherpa STT + Piper TTS (опционально, небольшой размер)

```bash
mkdir -p backend/data/models/voice/stt
curl -fL -o /tmp/sherpa-onnx-small-zipformer-ru.tar.bz2 \
  https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-small-zipformer-ru-2024-09-18.tar.bz2
tar -xjf /tmp/sherpa-onnx-small-zipformer-ru.tar.bz2 -C backend/data/models/voice/stt --strip-components=1
curl -fL -o backend/data/models/voice/ru_RU-dmitri-medium.onnx \
  https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx
curl -fL -o backend/data/models/voice/ru_RU-dmitri-medium.onnx.json \
  https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx.json
```

Для Qwen3-TTS GGUF/Vulkan перенесите готовый `tts-runtime/.venv-ggml-opt`,
`tts-runtime/libqwen-abi5-vulkan.so` и веса из `backend/data/models/voice/qwen3-tts-gguf`
вручную (см. [docs/QWEN_TTS.md](docs/QWEN_TTS.md)).

### 4. Установка и запуск

```bash
cd /путь/к/Airi
make install
```

Установщик сам создаст `backend/.env`, подхватит `qwen3-embedding:0.6b` и уже скачанные
модели Sherpa/Piper, применит миграции с бэкапом и запустит `make dev`.
Если голос не нужен — пропустите шаг 3 и выберите текстовый режим в меню установщика.

## Установка на новом компьютере

Интерактивный установщик проверяет конфигурацию ПК (ОС, RAM, CPU, GPU/Vulkan, свободное
место, наличие `uv`/`node`/`npm`/`Ollama`) и предлагает варианты под неё: создать
`backend/.env` из шаблона, автоматически подхватить установленную в Ollama embedding-модель
(или скачать её/чат-модель по явному подтверждению), выбрать текстовый режим, перенести
готовый Qwen3-TTS runtime, поставить Sherpa+Piper или вывести инструкции для Qwen. Перед
миграцией SQLite делает резервную копию и проверяет миграцию на копии; в конце запускает
`make dev`.

```bash
make install            # или: bash scripts/install.sh
bash scripts/install.sh --yes --no-run   # рекомендованные ответы без автозапуска
```

Установщик не ставит системные пакеты и не скачивает модели без вашего явного ответа.
Если Qwen3-TTS runtime отсутствует, `make dev` поднимает только backend и frontend:
текстовый режим работает без голосовых моделей.

## Установка зависимостей

```bash
cd backend
uv sync                                   # ставит dev + локальную группу voice
uv sync --extra voice-stt --extra voice-tts  # то же явными extras (опционально)

cd ../frontend
npm install
```

`make setup` ставит обычным `uv sync`. Голосовые runtime занесены в локальную группу
`voice` с `default-groups = ["dev", "voice"]`, поэтому обычный `uv sync` **не удаляет** их.
В `project.optional-dependencies` они остаются для явной установки extras; `make setup-voice`
запускает `uv sync --extra voice-stt --extra voice-tts`.

## Проверка Ollama и выбор модели

```bash
ollama list
curl http://127.0.0.1:11434/api/tags
ollama serve              # если сервер не запущен
ollama pull qwen3.5:4b    # только вручную, если модель нужна
```

`OLLAMA_THINK=false` (по умолчанию) отключает долгие рассуждения reasoning-моделей:
первый токен приходит быстрее. Настройки — в `backend/.env`, шаблон в [`.env.example`](.env.example).

## Запуск

Backend:

```bash
cd backend
uv run uvicorn companion.main:app --app-dir src --reload --host 127.0.0.1 --port 8000
```

Frontend:

```bash
cd frontend
npm run dev -- --host 127.0.0.1
```

Откройте <http://127.0.0.1:5173>. Vite проксирует `/api`, включая WebSocket, на backend.
Одной командой: `make dev` или `bash scripts/dev.sh` — поднимает backend, frontend
и Qwen3-TTS runtime вместе; Ctrl-C останавливает все три сервиса.

## Первый запуск

Если профиль ещё не настроен, приложение откроет **Airi Setup Wizard**: приветствие,
8 коротких вопросов о роли, характере, манере общения, эмоциональности, инициативности,
памяти, желаемых возможностях и границах, затем остаётся необязательное поле «своими
словами» и экран итогового образа Airi. После подтверждения ответы атомарно применяются к
Profile и Persona Engine, а дальше открывается уже существующий мастер имени и голоса
(тестовая фраза, прослушивание). Кнопка «Настроить позже» пропускает опрос и сразу
показывает мастер профиля/голоса: обычный чат работает без прохождения знакомства, а
вернуться к нему можно в любой момент по приглашению в верхней панели.

Повторно опрос можно открыть через «Настройки → Знакомство с Airi → Настроить Airi
заново» (текущие ответы загрузятся как начальные; накопленная адаптация, история, память
и голос не сбрасываются). Для тонкой ручной настройки по-прежнему доступна вкладка
«Настройки → Личность», а классический мастер профиля — кнопка «Пройти настройку заново».
Профиль и состояние опроса хранятся в SQLite и применяются к системному контексту всех
новых диалогов.

## Голосовой режим

1. Убедитесь, что голосовые runtime установлены (`uv sync` ставит группу `voice`), и скачайте русскую модель Sherpa вручную — инструкция в [docs/VOICE_ENGINE.md](docs/VOICE_ENGINE.md).
2. Настройте `STT_MODEL_DIR` и `VOICE_ENABLED=true` в `backend/.env`.
3. Запустите нативный Qwen GGUF/Vulkan service из существующего `.venv-ggml-opt` — точная команда и переменные окружения находятся в [docs/QWEN_TTS.md](docs/QWEN_TTS.md). Не запускайте старый `qwen_tts_service.py` для этого провайдера.
4. В `backend/.env` укажите `TTS_PROVIDER=qwen3_tts` и `QWEN_TTS_SERVICE_URL=http://127.0.0.1:8765`.
5. Запустите backend и проверьте `curl http://127.0.0.1:8000/api/v1/voice/status`.
6. В интерфейсе включите голосовой режим. Первое нажатие микрофона начинает запись, второе — распознаёт и отправляет. Кнопка **Stop** прерывает генерацию и воспроизведение; в историю попадёт только произнесённая часть. В режиме непрерывного прослушивания (hands-free и barge-in) VAD калибрует шум комнаты за 200 мс и сам поднимает пороги речи под шум, поэтому короткие шумы не запускают запись.
7. Доступные Base-профили голоса и профиль по умолчанию возвращает `GET /api/v1/voice/profiles`. Создать новый голос можно в «Настройки → Голос → Создать пользовательский голос».

Вместо Qwen можно выбрать Piper через `TTS_PROVIDER=piper` и задать `TTS_MODEL_PATH`. Это отдельный провайдер, а не гарантированный автоматический fallback при ошибке Qwen.

Speech Behavior включён по умолчанию. Каталог технических звуков хранится в `backend/src/companion/voice/speech/filler_phrases.txt`; отсутствующие WAV-вставки автоматически создаются по одной в фоне после периода бездействия и при достаточном запасе CPU/RAM/GPU. Файлы раздельны для каждого Base-профиля в `backend/data/models/voice/fillers/<profile_id>/`. Наличие готовых вставок можно проверить через `/api/v1/voice/metrics` (поле `fillers`). Скрипт `tts-runtime/generate_fillers.py` по-прежнему позволяет вручную подготовить выбранный профиль. Разговорные слова-заминки не хранятся в библиотеке: их порождает LLM в контексте ответа при `VOICE_NATURAL_DISFLUENCIES_ENABLED=true`.

Если TTS не настроен, интерфейс показывает понятную причину, а текстовый диалог продолжает
работать. Микрофон включается только по действию пользователя; записи не сохраняются на диск.

## Память

Память хранится в том же `backend/data/companion.db`, что и история диалогов: отдельной
базы и внешнего векторного хранилища нет. После завершённого хода (текст или голос)
задача извлечения ставится в SQLite-очередь: локальная LLM возвращает строгий JSON с
фактами, который проверяется Pydantic. Найденные сведения индексируются в FTS5 и, если
настроена embedding-модель, в таблице векторов. Следующий запрос получает компактный блок
релевантных воспоминаний с источниками и уверенностью. Ошибки памяти не ломают чат.

### Настройка

В `backend/.env` (шаблон — `.env.example`):

```dotenv
MEMORY_ENABLED=true
MEMORY_EXTRACTION_ENABLED=true
# MEMORY_EXTRACTION_MODEL=qwen3.5:4b   # пусто — модель из завершённого хода
MEMORY_CONTEXT_TOKEN_BUDGET=600
MEMORY_EMBEDDING_MODEL=                # пусто — только FTS5 (семантический поиск выключен)
MEMORY_EMBEDDING_DIMENSION=768
MEMORY_JOB_ENABLED=true
MEMORY_CONSOLIDATION_ENABLED=true
```

Embedding-модель нужно установить в Ollama вручную (`ollama pull <model>`) и указать её
точное имя и размерность. При отсутствии модели или Ollama память работает в режиме FTS5.

### Управление

Кнопка «Память» в верхней панели открывает Memory Browser: разделы по типам, поиск,
просмотр источников и связей, редактирование, архив/восстановление, удаление,
подтверждение предложений Core Memory, смена статусов задач, ручная консолидация,
вкладка «Цели и задачи» (цели рабочей памяти и задачи со сроками) и вкладка «Дневник»
(ежедневные записи, которые Sleep Engine создаёт через локальную LLM).

REST (полный контракт — [API.md](docs/API.md)):

```bash
curl http://127.0.0.1:8000/api/v1/memory
curl 'http://127.0.0.1:8000/api/v1/memory/search?q=проект'
curl -X POST http://127.0.0.1:8000/api/v1/memory \
  -H 'Content-Type: application/json' \
  -d '{"kind":"semantic","content":"Пользователь работает над Airi"}'
curl -X POST http://127.0.0.1:8000/api/v1/memory/consolidations
curl http://127.0.0.1:8000/api/v1/memory/diagnostics
curl http://127.0.0.1:8000/api/v1/memory/export
```

Устройство памяти, алгоритмы и ограничения — [MEMORY_SYSTEM.md](docs/MEMORY_SYSTEM.md),
архитектура — [ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Проверки и тесты

```bash
cd backend
uv run ruff check src tests
uv run pytest -q                         # автоматические тесты без загрузки LLM/TTS-моделей

cd frontend
npm run typecheck
npm test                                 # Vitest
npm run build                            # production-сборка
```

Интеграция с реальной Ollama:

```bash
cd backend
uv run python ../scripts/integration_check.py --model qwen3.5:4b
PYTHONPATH=src uv run python ../scripts/voice_integration_check.py   # реальная LLM + fake TTS
uv run python ../scripts/voice_real_check.py                        # реальные STT/TTS + LLM
```

Для `voice_real_check.py` backend должен быть запущен с `backend/.env` и установленными
моделями; в текущем окружении они уже скачаны в `backend/data/models/voice/`.

Второй скрипт использует реальную LLM и тестовый TTS только внутри скрипта: он проверяет
потоковый конвейер, ACK, сохранение озвученного текста и замеряет задержки.

## Куда сохраняются данные

`backend/data/companion.db` создаётся автоматически миграциями Alembic: при первом
запуске применяются `0001_baseline` (разговоры, профиль, сообщения) и
`0002_memory_engine` (память). Существующая БД без `alembic_version` получает baseline
без потери данных. Голосовые модели лежат в `backend/data/models/voice/` и **не** попадают
в Git. `.env`, БД и записи исключены из Git. Перед изменением схемы сделайте копию БД.

## Типичные проблемы

| Симптом | Причина | Что делать |
|---|---|---|
| «Ollama недоступна» | Сервер не запущен | `ollama serve`, затем «Проверить снова» |
| «TTS недоступен» | Не запущен Qwen runtime или не настроен провайдер | Проверьте `TTS_PROVIDER=qwen3_tts`, `QWEN_TTS_SERVICE_URL` и `GET :8765/health`; для Piper задайте `TTS_MODEL_PATH` |
| Ответ 403 на `/api` или WebSocket | UI открыт не с `127.0.0.1`/`localhost` | Добавьте имя хоста в `ALLOWED_HOSTS`, а адрес страницы — в `CORS_ORIGINS` |
| STT не распознаёт | Не та модель или sample rate | Проверьте `STT_MODEL_DIR` и WAV 16 kHz |
| Микрофон не включается | Нет разрешения в браузере | Разрешите доступ для `127.0.0.1:5173` |
| `No module named 'companion'` | Неверный каталог запуска | Используйте `--app-dir src` из `backend` |
| Голосовые пакеты исчезли | Старый `uv.lock`/окружение до правки | `uv sync` (группа `voice` в `default-groups`) |

## Документация

- [AGENTS.md](AGENTS.md) — инструкции для OpenCode
- [SETUP_WIZARD.md](docs/SETUP_WIZARD.md) — опрос первоначальной настройки, преобразование ответов и реестр возможностей
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — архитектура и потоки данных
- [VOICE_ENGINE.md](docs/VOICE_ENGINE.md) — установка моделей, лицензии, проверки
- [QWEN_TTS.md](docs/QWEN_TTS.md) — нативный GGUF/Vulkan runtime Qwen3-TTS и потоковый HTTP-мост
- [SPEECH_BEHAVIOR.md](docs/SPEECH_BEHAVIOR.md) — паузы, вставки, метрики, включение
- [API.md](docs/API.md) — REST и WebSocket, включая бинарные аудиофреймы
- [ROADMAP.md](docs/ROADMAP.md) — план разработки
- [Airi-Architecture-v2.md](docs/Airi-Architecture-v2.md) — проектное предложение целевой архитектуры (не реализовано)
