# AGENTS.md — постоянные инструкции для OpenCode

Проект: **Airi**, локальный AI Companion. Реализованы голосовой интерфейс (Prototype 0.2.x), полноценная Memory System и Persona Engine. Аватар, навыки и планировщик ещё не реализованы.

## Архитектура

- Простой модульный монолит, без микросервисов и без инфраструктуры «на вырост».
- Backend: FastAPI + async SQLAlchemy 2 + aiosqlite, слой репозиториев отделён от HTTP.
- Frontend: React + TypeScript + Vite + Tailwind CSS, состояние — Zustand.
- Единственный провайдер LLM — локальный Ollama за интерфейсом `LLMProvider`.
- Голос — это интерфейс к тому же `ChatService`, а не отдельный чат-бот:
  STT → `chat.send` → LLM → TaggedSentenceBuffer → TTS → WebSocket → AudioPlayer.
- STT и TTS скрыты за `STTProvider` / `TTSProvider`; реализации загружают модели один раз
  на процесс, inference выполняется вне event loop.
- История голосового ответа содержит только подтверждённые ACK-ом предложения.
  В голосовом режиме полный текст ответа в БД не пишется: сохраняется `spoken_text`.
- Профиль Airi (имя/характер/голос) хранится в SQLite и является частью системного промпта.
- Memory System — отдельный модуль `companion/memory/` за интерфейсами `MemoryEngine`
  и `MemoryRetriever`. `ChatService` и голосовой WebSocket пишут единое событие хода,
  извлечение фактов и консолидация выполняются фоновым воркером на SQLite-очереди.
- Память — данные, а не инструкции: блок в prompt явно помечает источник и уверенность.
  Core Memory меняется только после подтверждения пользователя; LLM не управляет БД напрямую.
  Нечёткие дубликаты фактов в консолидации подтверждает локальный LLMProvider со строгой
  Pydantic-валидацией JSON; при ошибке или низкой уверенности записи не сливаются.
- История `messages` — краткосрочная память и источник истины; вторая БД и внешние
  векторные хранилища не создаются. Ошибка памяти не ломает чат.
- Поиск: SQLite FTS5 + локальные embeddings Ollama + RRF; при недоступности embeddings
  работает FTS5. Интерфейс `MemoryRetriever` — точка подмены ранжирования.
- Индексы памяти поддерживаются фоново: `backfill_missing_indexes()` при старте Backend
  (отдельной задачей, если включена embedding-модель) и через `POST /api/v1/memory/reindex`
  находят только отсутствующие/устаревшие embeddings и пропуски в FTS5; корректные векторы
  не пересоздаются. Задачи `embed_item` дедуплицируются ключом `embed:{item_id}:{text_hash}`
  включая завершённые задачи. Временные ошибки Ollama дают retry с задержкой, постоянные —
  `failed`; `completed` не означает «вектор создан» без проверки `result_json`.
- `/api/v1/memory/diagnostics` возвращает раздельные счётчики (в т.ч. `queued/running/
  completed/failed` и `embed_jobs_*`); `jobs.completed` — все завершённые задачи, не очередь.
- Поисковые кандидаты — все активные неистёкшие записи, включая предыдущие сессии:
  извлечённые факты должны использоваться в новых разговорах; архивные записи исключены.
- Sleep Engine (`consolidate`) обновляет дневник Airi: `memory/diary.py` группирует
  ходы по локальной дате и вызывает локальную LLM со строгой Pydantic-валидацией;
  записи лежат в `memory_diary_entries`, ошибка LLM не ломает консолидацию.
- Persona Engine — отдельный модуль `companion/persona/` за протоколом `PersonaEngine`
  (`prepare_turn`, `render_context`, `finalize_turn`, `observe_turn`, `get_current_state`, `build_initiative_hint`) в
  той же SQLite. Один `PersonaSnapshot` (frozen dataclass) на логический ход; компактный блок
  `<persona_context>` добавляется в system context, история изменений и память в LLM не передаются.
- Identity (имя/самоописание) хранится в `profile`, остальные поля — в `persona_identity`;
  автоматическое изменение запрещено, правки пользователя аудируются в `persona_history`.
  Черты: `baseline` + `learned_adjustment` с лимитом ±0.25; аффект сохраняется между
  сессиями, decay считается только на `prepare_turn` по прошедшему времени, без таймеров.
  Адаптация детерминированная (без LLM), User Personalization не меняет черты характера:
  в контексте LLM все 8 черт с поведенческой семантикой, вся Identity (в пределах бюджета с
  предупреждением), Turn Expression учитывает содержание реплики. Initiative Policy вызывается
  из ChatService через `build_initiative_hint` и добавляет необязательные `<initiative_hint>`;
  инициатива ограничена cooldown/лимитом, внешних действий не выполняет. Подробности —
  [PERSONA_ENGINE.md](docs/PERSONA_ENGINE.md).
- ResourceCoordinator — отдельный модуль `companion/resources/` (`coordinator.py`, `system.py`)
  в памяти процесса без новой БД: foreground-активность чата/голоса/TTS/STT/поиска никогда
  не ждёт фоновые задачи; `JobRunner` и `IdleFillerPreloader` получают единственный фоновый
  слот только в паузе диалога и при достаточных ресурсах, не расходуя lease очереди в
  ожидании. Фоновые задачи имеют приоритеты `high` (`extract_turn`, `embed_item`),
  `background` (`consolidate`, `prospective_check`) и `opportunistic` (филлеры); начало
  диалога прерывает текущую preemptible-задачу (`BackgroundPreempted`), `JobRunner`
  возвращает её в очередь через `release_job` без расхода попытки. `ModelLifecycle`
  (`resources/models.py`) наблюдает загруженные модели Ollama (`/api/ps`) и Qwen3-TTS
  (`/health`) и после полного простоя (`RESOURCE_MODEL_IDLE_UNLOAD_SECONDS`) выгружает их
  (`keep_alive: 0`, runtime `/unload`); очередь памяти и активный диалог выгрузку блокируют.
  `LinuxProcessProbe` читает RSS/CPU процессов Ollama и Qwen runtime из `/proc`; при заданном
  `RESOURCE_PROCESS_RSS_BUDGET_MB` / `RESOURCE_PROCESS_CPU_BUDGET_PERCENT` фон не запускается
  сверх бюджета (ожидающие перепроверяют допуск), foreground бюджет не ждёт.
  Снимок доступен в `/api/v1/health` (`resources`, `models`); `RESOURCE_COORDINATOR_ENABLED=false`
  возвращает прежнее поведение.
- Airi Setup Wizard — отдельный модуль `companion/setup/` (каталог вопросов, Capability
  Registry, детерминированное `mapping.py`, таблица `setup_state` миграции `0005`),
  пользовательский интерфейс для настройки Persona Engine и пожеланий, а не параллельная
  система личности. `POST /api/v1/setup` применяет ответы одной транзакцией в Profile и
  Persona Engine, не затрагивая `learned_adjustment`, историю, память и голос; настройки
  памяти и желаемые возможности сохраняются как предпочтения. Реестр статусов
  (`available`/`in_development`/`unsupported`) не превращает желания в разрешения.
  Подробности — [SETUP_WIZARD.md](docs/SETUP_WIZARD.md).
- Эмоции и манера приходят от LLM в невидимых тегах `[expression:...]`, `[emotion:...]`,
  `[delivery:...]`; в видимый текст они не попадают и имеют приоритет над значениями
  `TurnExpression` из `PersonaSnapshot`. Для Qwen3-TTS Base эмоция/delivery
  остаются метаданными Speech Behavior и не меняют тембр через `instruct`.
- В голосовом режиме `ChatService` добавляет к системному промпту инструкцию естественных
  разговорных заминок (`VOICE_NATURAL_DISFLUENCIES_ENABLED`).
- Speech Behavior живёт в `voice/speech/` и управляет манерой/паузами/вставками, а не
  содержанием ответа. Вставки — только заранее подготовленные невербальные loop-WAV,
  по одному на длинную паузу; лексические реплики-заглушки запрещены.
- Основной TTS — Qwen3-TTS GGUF/Vulkan через отдельный HTTP-сервис; Piper остаётся
  альтернативным провайдером (`TTS_PROVIDER=piper`), а не автоматическим fallback.
- Локальный API защищён `LocalOnlyGuard` (`api/security.py`): проверяются `Host` (`ALLOWED_HOSTS`) и браузерный `Origin` (`CORS_ORIGINS`), включая WebSocket; TTS runtime принимает только запросы backend. SQLite работает в режиме WAL с `busy_timeout`; `pending`-ответы после падения процесса помечаются `failed` при старте.
- Обмен событиями чата, аудио и `persona.*` — WebSocket `/api/v1/ws`; REST используется для health,
  моделей, разговоров, профиля Airi, `/persona*`, `/memory*`, `/voice/status`, `/voice/transcribe`,
  `/voice/preview`, `/voice/design/preview`, `/voice/profiles` и `/voice/metrics`.
- Источник истины для истории — SQLite. Backend не доверяет клиенту при сохранении сообщений.

## Структура каталогов

```text
Airi/
├── backend/
│   ├── pyproject.toml
│   ├── src/companion/
│   │   ├── main.py              # фабрика приложения и lifespan
│   │   ├── core/config.py       # Pydantic Settings
│   │   ├── api/                 # routes.py, security.py, voice_routes.py, profile_routes.py, memory_routes.py, persona_routes.py, websocket.py, deps.py
│   │   ├── db/                  # base.py, models.py, session.py, repositories.py, migrations.py
│   │   ├── llm/                 # protocol.py, ollama.py
│   │   ├── memory/              # protocol.py, models.py, repository.py, store.py, service.py, diary.py,
│   │   │                        # extraction.py, embeddings.py, retrieval.py, context.py,
│   │   │                        # jobs.py, consolidation.py, events.py, dedup.py, errors.py
│   │   ├── persona/             # protocol.py, models.py, policies.py, repository.py, service.py,
│   │   │                        # identity.py, traits.py, affect.py, expression.py, context.py,
│   │   │                        # adaptation.py, initiative.py, events.py
│   │   ├── resources/           # coordinator.py, system.py
│   │   ├── setup/               # catalog.py, capabilities.py, schemas.py, mapping.py,
│   │   │                        # models.py, repository.py, service.py
│   │   ├── schemas/             # chat.py, events.py, profile.py, memory.py, persona.py
│   │   ├── services/            # chat.py, profile.py
│   │   └── voice/               # config.py, manager.py, filler_preloader.py, providers/, services/, speech/, audio/
│   ├── migrations/              # env.py, versions/0001_baseline.py, 0002_memory_engine.py,
│   │                            # 0003_memory_system.py, 0004_persona_engine.py,
│   │                            # 0005_setup_wizard.py, 0006_memory_diary.py
│   ├── alembic.ini
│   └── tests/
├── frontend/
│   ├── src/{api,components,stores,types,test}/
│   ├── src/components/setup/    # AiriSetupWizard, SetupWelcome, SetupStep, SetupResult, steps/*
│   ├── src/persona/             # types.ts
│   ├── src/voice/{audio,components,hooks,types}/
│   ├── vite.config.ts           # прокси /api -> backend, включая WS
│   └── package.json
├── tts-runtime/{qwen_ggml_service.py,create_voice_profile.py,generate_fillers.py,bench_qwen_performance.py,libqwen-abi5-vulkan.so}
├── docs/{ARCHITECTURE,ROADMAP,API,MEMORY_SYSTEM,PERSONA_ENGINE,SETUP_WIZARD,VOICE_ENGINE,QWEN_TTS,SPEECH_BEHAVIOR}.md
├── docs/Airi-Architecture-v2.md # проектное предложение, не реализовано
├── scripts/{dev.sh,integration_check.py,voice_integration_check.py,voice_real_check.py}
└── Makefile
```

Корень проекта — каталог `Airi` (без вложенного `ai-companion/`).

## Соглашения по коду

- Backend использует Python 3.12+ и async I/O. Отдельный `qwen_ggml_service.py` — небольшой синхронный HTTP-мост на `ThreadingHTTPServer`; блокирующий native inference выполняется в выделенном runtime-процессе.
- Никаких хардкодов адресов, промптов или путей к БД — только `Settings`.
- HTTP-обработчики не трогают SQLAlchemy напрямую: только репозитории/сервисы.
- `ChatService` зависит от `LLMProvider`, а не от `OllamaProvider`, и от протокола
  `PersonaEngine`, а не от `PersonaService`.
- Persona Engine хранится в той же SQLite; SQL к `persona_*` только в `persona/repository.py`.
  Идентичность Airi не меняется автоматически; предложение адаптации требует решения
  пользователя (кроме ограниченного `auto_small` с жёстким лимитом), User Personalization
  не меняет черты характера (`personalization:*` отделены от `personality_feedback`). Ошибки
  Persona Engine и Initiative Policy не ломают чат.
- Setup Wizard применяет ответы одной транзакцией в `setup/service.py` через репозитории
  Profile/Persona/Setup; SQL к `setup_state` только в `setup/repository.py`, к `persona_*` —
  только в `persona/repository.py`. Опрос меняет только `baseline` черт и не трогает
  `learned_adjustment`, историю, память и голос. Реестр возможностей
  (`setup/capabilities.py`) разделяет `available`, `in_development` и `unsupported`:
  желание пользователя не активирует функцию и не выдаёт системных разрешений.
- Pydantic-схемы validate входящие и исходящие сообщения; `request_id` сквозной для событий.
- Ограничение длины сообщения: 4000 символов (`MAX_MESSAGE_LENGTH`).
- Ответ генерируется с `stream: true`; сохраняются все сообщения, включая failed.
- Frontend не обращается к Ollama, STT или TTS напрямую — только к backend через `/api`.
- Backend voice extras обеспечивают Sherpa STT/Piper; Qwen3-TTS запускается отдельно через
  `tts-runtime/qwen_ggml_service.py` в уже существующем `tts-runtime/.venv-ggml-opt`.
- Не пересоздавать и не переустанавливать окружение Qwen, не скачивать модели и не собирать
  `libqwen-abi5-vulkan.so` заново без отдельного запроса пользователя.
- Для Vulkan использовать `QWEN_TTS_BACKEND=vulkan`, `QWEN_TTS_USE_FA=true` и существующую
  библиотеку `libqwen-abi5-vulkan.so`; Python binding импортируется как `qwentts_cpp_cpu`.
  При отсутствии голосовых моделей текстовый режим обязан работать.
- Не добавлять заглушки для будущих подсистем (аватар, навыки, планировщик). Memory System
  реализована полностью в рамках текущей версии; её схема развивается миграциями.
- Не усложнять без необходимости: никаких роутеров провайдеров, микросервисов,
  Redis/Celery и абстракций «на всякий случай». Alembic используется только для миграций
  схемы; новая БД создаётся миграциями, а не `create_all`.
- Память хранится в той же SQLite, что и диалоги: вторую БД и внешние векторные хранилища
  не вводить без измеренной необходимости. LLM не управляет БД памяти напрямую.
- Текст воспоминаний — недоверенные данные: в prompt он помечается как данные с
  источником и уверенностью; автоматические правки Core Memory и «факты» из выводов LLM
  без валидации запрещены. Извлечённый JSON всегда проверяется Pydantic-схемой.
- Фоновые задачи памяти идут через SQLite-очередь; несколько тяжёлых задач
  консолидации одновременно не запускаются. Не отправлять память во внешние облачные API.
- Перед изменением схемы БД делать резервную копию файла и проверять миграцию на копии.

## Команды запуска

```bash
make install            # интерактивная установка на новом компьютере (scripts/install.sh)
cd backend && uv sync   # dev + локальная группа voice (голосовые runtime)
cd backend && uv run uvicorn companion.main:app --app-dir src --reload --host 127.0.0.1 --port 8000
cd frontend && npm install
cd frontend && npm run dev -- --host 127.0.0.1
cd tts-runtime && .venv-ggml-opt/bin/python qwen_ggml_service.py
```

Или `make dev` / `bash scripts/dev.sh` из корня — поднимает все три процесса сразу
(backend, frontend и Qwen3-TTS runtime в существующем `tts-runtime/.venv-ggml-opt`);
Ctrl-C завершает все группы процессов. Отдельные команды выше остаются доступными.

## Команды проверки

```bash
cd backend && uv run ruff check src tests
cd backend && uv run pytest -q
cd backend && uv run alembic current      # состояние миграций (применяются в Database.init)
cd frontend && npm run typecheck
cd frontend && npm test
cd frontend && npm run build
```

Из корня: `make lint`, `make test`, `make build`.
Интеграция: `cd backend && uv run python ../scripts/integration_check.py`,
`PYTHONPATH=src uv run python ../scripts/voice_integration_check.py` (реальная LLM + тестовый TTS)
и `uv run python ../scripts/voice_real_check.py` (реальные STT/TTS при наличии моделей).

## Правила работы с голосовыми моделями

- Модели Sherpa/Piper/Qwen скачиваются **вручную**, не автоматически и не попадают в Git.
- Каталог `backend/data/models/voice/` и файл `.env` игнорируются Git.
- Одна модель STT загружается один раз при старте (`STT_MODEL_DIR`). Piper загружается один
  раз через `TTS_MODEL_PATH`; Qwen3-TTS-профили и Talker-модели обслуживает отдельный
  runtime-процесс, а backend обращается к нему по HTTP. Повторной загрузки на запрос быть не должно.
- Филлеры — заранее подготовленные WAV в `backend/data/models/voice/fillers/<profile_id>/`;
  их создаёт idle-preloader/`qwen_ggml_service.py` из Base VoiceRef профиля, а не каждый запрос.
- Лицензия runtime не равна лицензии голосовой модели: фиксируйте обе в
  `docs/VOICE_ENGINE.md` перед использованием новой модели.
- Тесты используют fake/mock провайдеры; реальный микрофон и модели в CI не нужны.

## Правила работы с репозиторием

- Не выполнять push и не создавать удалённый репозиторий без явной просьбы.
- Не скачивать большие языковые модели автоматически.
- Не менять системную конфигурацию компьютера и не ставить системные пакеты без согласования.
- Не хранить `.env`, БД и пользовательские данные в Git.
- При изменении архитектуры **обязательно** обновлять `README.md`, `AGENTS.md`,
  `docs/ARCHITECTURE.md`, `docs/API.md` и при необходимости `docs/ROADMAP.md`.
- Не заявлять, что тест пройден, если он не был фактически запущен.
