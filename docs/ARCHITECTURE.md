# Архитектура Airi (Prototype 0.2.x — Voice Engine)

## Общая схема

```text
Браузер (React, 127.0.0.1:5173)
   │  REST /api/v1/*  ── Vite proxy ──► FastAPI (127.0.0.1:8000)
   │  WebSocket /api/v1/ws ─ Vite proxy ─► FastAPI
   ▼
Frontend: Zustand store ─ ChatSocket ─ REST client
                                   │
Backend: WebSocket handler ─ ChatService ─ LLMProvider (OllamaProvider)
                                  │                │
                            repositories      httpx (stream: true)
                                  │                │
                            SQLite (aiosqlite)   Ollama 127.0.0.1:11434
```

Голосовой контур (поверх того же чата):

```text
Браузер: AudioWorklet → WAV PCM16 → POST /voice/transcribe → STT
       → распознанный текст → chat.send(response_mode=voice) → ChatService → Ollama
       → chat.delta → TaggedSentenceBuffer → TTS (полная генерация фразы) → voice.audio_segment + binary PCM16
       → AudioPlayer → voice.playback.ack → фиксация произнесённого текста в SQLite
```

Приложение — модульный монолит. Backend и frontend запускаются отдельными процессами;
браузер не обращается к Ollama напрямую. Vite в dev-режиме проксирует `/api` на backend,
поэтому REST и WebSocket для браузера выглядят как same-origin запросы.

## Backend

Точка входа — `companion.main:app` (создаётся фабрикой `create_app`). В `lifespan`:

1. Создаётся `Database` из `DATABASE_URL` (каталог БД создаётся через `pathlib`).
2. Выполняются Alembic-миграции (`Database.init()`) — таблицы появляются при первом запуске.
3. Создаётся `OllamaProvider`; он же закрывает `httpx.AsyncClient` при остановке приложения.
4. Создаются `PersonaEventBus` и `PersonaService` (вызывается `initialize()` с идемпотентным
   initial seeding), затем `ProfileService` с `on_updated=persona_service.sync_from_profile`,
   `SetupService` (сервис первичной настройки с общей шиной `persona_bus`),
   `MemoryService` и `ChatService`, который связывает репозитории, профиль, память,
   Persona Engine и провайдера. При `MEMORY_ENABLED=false` в чат не
   передаётся ни контекст памяти, ни автоматический захват эпизодов; REST-управление
   памятью остаётся доступным.
5. Создаётся `VoiceManager` (STT/TTS/библиотеки fillers) и запускается `IdleFillerPreloader`.
   При остановке preloader отменяется, голосовые провайдеры закрываются.

Все объекты лежат в `app.state`; зависимости в `api/deps.py` читают их оттуда.
`create_app(settings, database=..., provider=...)` позволяет подменить БД и провайдера
в тестах, не поднимая реальную Ollama.

### Конфигурация

`core/config.py` — `pydantic-settings`. Источник значений: окружение или `backend/.env`.
Ни адреса, ни системный промпт, ни путь к БД в коде не хардкодятся. Параметры:
`APP_HOST`, `APP_PORT`, `OLLAMA_BASE_URL`, `OLLAMA_TIMEOUT`, `HEALTH_CHECK_TIMEOUT`,
`OLLAMA_THINK`, `DATABASE_URL`, `SYSTEM_PROMPT`, `HISTORY_LIMIT`, `MAX_MESSAGE_LENGTH`,
`ALLOWED_HOSTS`, `CORS_ORIGINS`. CORS явно перечисляет локальные origins; `*` не используется.
`LocalOnlyGuard` (`api/security.py`) пропускает только известные `Host` и, если браузер
прислал `Origin`, только известные origins в `ALLOWED_HOSTS`/`CORS_ORIGINS` — это защита
от CSRF, CSWSH и DNS rebinding на уровне HTTP и WebSocket. Клиенты без `Origin` (curl,
скрипты) не затрагиваются. Если UI открывается не с `127.0.0.1`/`localhost`, его имя нужно
добавить в `ALLOWED_HOSTS`, а адрес страницы — в `CORS_ORIGINS`.
Голосовые и Speech Behavior параметры (`VOICE_*`, `STT_*`, `TTS_*`, `QWEN_TTS_*`, `SPEECH_*`)
собраны в том же `Settings` и описаны в `VOICE_ENGINE.md`, `QWEN_TTS.md` и `SPEECH_BEHAVIOR.md`.
Параметры памяти (`MEMORY_*`: бюджет токенов, лимиты извлечения, порог и уверенность
автозахвата) описаны ниже в разделе Memory Engine.

### LLM Provider

`llm/protocol.py` описывает `LLMProvider` (список моделей, потоковый чат, health check,
закрытие клиента) и ошибки `OllamaUnavailableError`, `ModelNotFoundError`,
`InvalidRequestError`, `LLMError`.

`llm/ollama.py` — единственная реализация:

- `GET /api/tags` — список моделей, нормализованный к `{name, size, modified_at}`.
- `POST /api/chat` с `stream: true` — построчное чтение NDJSON; из каждого события
  берётся `message.content`, поток обрывается на `done: true`.
- Таймауты `httpx`, обработка `ConnectError`/`TimeoutException` и HTTP 4xx/5xx.
- 404 превращается в `ModelNotFoundError`.
- В payload передаётся `think: <OLLAMA_THINK>`. По умолчанию `false`: у reasoning-моделей
  без этого параметра первый содержательный токен появлялся только через ~264 секунды;
  с `think: false` ответ начинается примерно через 6 секунд. Поведение настраивается.

`ChatService` не знает о классе `OllamaProvider` — он зависит только от протокола.

### ChatService

`services/chat.py` выполняет один запрос пользователя:

1. Проверяет длину сообщения, непустоту и наличие модели; проверяет существование сессии.
2. Блокирует параллельную генерацию в этой сессии (`asyncio.Lock` по `session_id`).
3. Сохраняет сообщение пользователя (`completed`), обновляет `updated_at` сессии и,
   если это первое сообщение, делает его заголовком разговора.
4. Загружает последние `HISTORY_LIMIT` сообщений (по умолчанию 30) в хронологическом
   порядке и строит контекст: `[{"role": "system", ...}, ...история]`. Сообщения со статусом
   `failed` в контекст не идут. `services/history.py` оставляет свежие сообщения в
   `HISTORY_TOKEN_BUDGET` (оценка ≈3 символа на токен; самое новое сообщение остаётся
   всегда), а более старые сворачивает в системную сводку «данные, не инструкции»
   (до `HISTORY_COMPRESSED_MESSAGE_CHARS` на сообщение и `HISTORY_SUMMARY_MAX_CHARS`
   всего). Сжатие детерминированное и не добавляет LLM-вызов в foreground. Один раз на ход вызывается `PersonaEngine.prepare_turn`:
   `PersonaSnapshot` добавляется в system context через `render_context` компактным блоком
   `<persona_context>` (вся Identity в пределах бюджета, все 8 черт с поведенческой
   семантикой, состояние и выражение хода с учётом содержания реплики) и задаёт значения по
   умолчанию для `TaggedSentenceBuffer`
   (`default_emotion`, `default_delivery`); при голосовом ответе снимок передаётся в
   `VoiceOperation.set_persona()`. Между системной инструкцией и историей вставляется отдельный
   system-блок памяти, если `MemoryEngine.build_context` нашёл релевантные записи.
   После блока памяти `PersonaEngine.build_initiative_hint` оценивает Initiative Policy
   (cooldown, лимит, категории, дубликаты) и при разрешении добавляет необязательный
   `<initiative_hint>` отдельным system-сообщением. Ошибки Persona Engine, инициативы и
   извлечения памяти логируются и не прерывают генерацию.
5. Создаёт сообщение ассистента со статусом `pending` и отдаёт событие `chat.started`.
6. Потоково отдаёт `chat.delta` для каждого токена.
7. В текстовом режиме по завершении сохраняет полный текст и статус `completed`, отдаёт
   `chat.completed`. В голосовом режиме текст сохраняется через `VoiceOperation` только
   после ACK произнесённых предложений (`spoken_text`).
8. После успешного текстового хода `MemoryEngine.record_turn` фиксирует единое событие хода
   для извлечения фактов в фоне, а `PersonaEngine.finalize_turn` / `observe_turn` обновляют
   аффект и пишут наблюдения; ошибки этих вызовов не меняют статус ответа. Голосовой ход
   финализируется в `ActiveOperation` после ACK всех сегментов по `spoken_text`.
9. При ошибке/отмене сохраняет уже полученный фрагмент со статусом `failed` и
   пробрасывает исключение. Запись пользователя при этом остаётся.

Сохранение финального статуса обёрнуто в `asyncio.shield`, чтобы отключение клиента
не прерывало запись в БД.

### SQLite

Базовые таблицы:

- `sessions`: `id` (UUID), `title`, `created_at`, `updated_at`.
- `profile`: одна строка с `name`, `persona`, `preferences`, `voice_description`,
  `onboarding_completed`, `created_at`, `updated_at`. Здесь же хранятся имя и самоописание Airi
  для Persona Engine.
- `messages`: `id` (UUID), `session_id` (FK → sessions.id, `ON DELETE CASCADE`),
  `role`, `content`, `status`, `model?`, `created_at`. `status` — `pending`, `completed`,
  `failed` или `interrupted`.

Индексы: `session_id`, `created_at` и составной `(session_id, created_at)`.
Сообщения выбираются сортированными по времени. Для SQLite включены `PRAGMA foreign_keys=ON`,
`PRAGMA journal_mode=WAL` и `PRAGMA busy_timeout=5000`; каскадное удаление дублируется
ORM-связью `cascade="all, delete-orphan"`. При старте backend незавершённые `pending`-ответы
после аварийного завершения процесса помечаются `failed`.

Схема и миграции: `Database.init()` применяет Alembic (`backend/alembic.ini`,
`backend/migrations/`) вместо `create_all`. Миграция `0001_baseline` создаёт три таблицы
выше; `0002_memory_engine` и `0003_memory_system` добавляют таблицы памяти;
`0004_persona_engine` — 9 таблиц Persona Engine; `0005_setup_wizard` — статус,
версия схемы, черновик и применённые ответы Setup Wizard; `0006_memory_diary` — дневник
Airi (`memory_diary_entries`). Для уже существующей БД без
`alembic_version` выполняется `stamp 0001_baseline` — данные не удаляются и не
пересоздаются. Перед изменением схемы делается резервная копия файла БД вручную.
`compare_type=True` и `render_as_batch=True` включены для SQLite.

Репозитории (`db/repositories.py`, `memory/repository.py`, `persona/repository.py`) —
единственное место работы с SQLAlchemy outside `db/`.
HTTP-обработчики и WebSocket не строят SQL-запросы.

### WebSocket

`/api/v1/ws` принимает `chat.send`, `chat.interrupt` и `voice.playback.ack`
(`schemas/chat.py`, `schemas/events.py`). Текстовая часть отдаёт `chat.started`,
`chat.delta`, `chat.completed`, `chat.error`; голосовая добавляет `voice.segment.started`,
`voice.audio_segment` + бинарный PCM16-фрейм, `voice.segment.end`, `voice.playback.finished`,
`chat.interrupted` и `voice.unavailable`. У всех событий операции один и тот же `request_id`.

Входящие сообщения читаются отдельным task'ом в очередь; это позволяет:

- корректно завершать генерацию при отключении клиента (generation task отменяется,
  а `ChatService` помечает ответ `failed`);
- не терять сообщения, пришедшие во время генерации;
- отклонять второй запрос в той же сессии кодом `SESSION_BUSY`;
- не ронять backend при некорректном JSON или ошибке провайдера.

На MVP — одна активная генерация на соединение (дополнительно защищено локом в сессии).

## Frontend

- `api/client.ts` — обёртка над fetch для REST, превращает HTTP-ошибки в `ApiError`.
- `api/ws.ts` — отдельный `ChatSocket`: автоподключение, exponential backoff до 10 с,
  разбор событий и передача в стор.
- `stores/useChatStore.ts` (Zustand) — единственный источник состояния UI: сессии,
  сообщения, модель, статусы соединения/Ollama, активный `request_id`. Zustand выбран
  потому, что события WebSocket приходят вне React-дерева и обновляют несколько зон UI;
  это устраняет prop drilling без дополнительных абстракций.
- `components/` — `Sidebar`, `TopBar`, `MessageList`, `MessageBubble`, `Composer`,
  `Icon`. Аватар пока не добавляется, но компоновка сообщений оставляет для него место.

Состояния интерфейса: `loading`, `empty`, `ready`, `generating`, `error`,
`connecting/disconnected`, `ollama unavailable`. Ошибки показываются в баннерах,
пустой экран не остаётся необработанным. Оптимистичные сообщения получают временные id,
которые заменяются на серверные по `chat.started`.

## Потоки данных

### Отправка сообщения

1. Пользователь вводит текст → `Composer` → `ChatSocket.send(chat.send)`.
2. WebSocket FastAPI валидирует сообщение → `ChatService.generate`.
3. `ChatService` сохраняет сообщение пользователя и pending-ответ, читает историю,
   вызывает `OllamaProvider.stream_chat`.
4. Ollama отдаёт NDJSON; провайдер yields куски текста.
5. Backend отправляет `chat.delta`; стор дописывает текст в pending-сообщение.
6. `chat.completed` → сообщение становится `completed`, список сессий обновляется
   (первое сообщение задал заголовок).

### Восстановление после перезапуска

1. При старте frontend запрашивает `/health`, `/models`, `/sessions`.
2. Выбирается последний разговор, загружаются его сообщения из `/sessions/{id}/messages`.
3. SQLite-файл не удаляется при перезапуске; история доступна сразу.

## Voice Engine

### Backend

- `voice/config.py` — `VoiceConfig` из общих `Settings`, все пути через `pathlib`.
- `voice/manager.py` — единственный владелец STT/TTS: создаёт провайдеров один раз в
  `lifespan`, хранит причины недоступности и закрывает их при остановке. Отсутствие модели
  или опционального пакета не останавливает приложение.
- `voice/providers/stt_protocol.py`, `tts_protocol.py` — интерфейсы; реальные реализации
  `sherpa_stt.py` (offline transducer), `qwen_tts.py` (основной HTTP-провайдер Qwen3-TTS)
  и `piper_tts.py` (альтернативный локальный Piper).
- `voice/audio/wav.py` валидирует PCM16 mono, лимиты 60 с / 10 МБ;
  `processing.py` делает реальный ресэмплинг и нормализацию int16 → float32.
- `voice/services/tagged_text.py` (`TaggedSentenceBuffer`) удаляет служебные теги и привязывает
  эмоцию/манеру к каждому видимому символу; `sentence_buffer.py` выделяет предложения по
  `.!?`, `\n`, не разбивает десятичные числа, инициалы и сокращения, а также сохраняет
  продолжение после многоточия, если оно начинается со строчной буквы.
- `voice/services/voice_output.py`: `EventWriter` сериализует все отправки в WebSocket,
  `VoiceOperation` держит очередь сегментов, порядок фрагментов и backpressure по суммарному
  объёму аудио в полёте. Синтез идёт через `TTSProvider`; внутренние чанки Qwen собираются
  в полную фразу перед отправкой.
- `voice/filler_preloader.py` в фоне просит native runtime создать недостающие WAV-вставки,
  когда backend простаивает и хватает ресурсов.
- `voice/services/playback_tracker.py` хранит ACK-и подтверждённые сегменты.
- REST: `/voice/status`, `/voice/transcribe`, `/voice/preview`, `/voice/design/preview`,
  `/voice/profiles`, `/voice/metrics`.
- `ChatService.generate` получил необязательные `response_mode` и `voice`: в голосовом
  режиме полный текст **не** записывается сразу, а по токенам отдаётся в
  `TaggedSentenceBuffer`; после ACK в БД фиксируется `spoken_text`.

### Frontend

- `voice/audio/audioCapture.ts`: `getUserMedia` только по кнопке, AudioWorklet, накопление
  PCM-блоков, WAV 16 kHz, автостоп по лимиту, полное освобождение tracks/AudioContext.
- `voice/audio/audioPlayer.ts`: один полный PCM16-блок превращается в `AudioBuffer` целой
  фразы/вставки; планирование через `AudioContext.currentTime` ставит готовые фразы подряд,
  ACK отправляется только после `onended`.
- `voice/hooks/*` и `voice/components/*`: Push-to-Talk, реальные статусы STT/TTS/микрофона,
  выбор устройства, скорость/громкость, переключение текстового и голосового режима.
- `chat.send` расширен полями `response_mode` и `voice_settings` (`speed`, `volume`,
  `profile_id`). Громкость передаётся в Qwen/Piper; скорость применяется Piper, а native
  Base stream пока не принимает `speed`.

### Прерывание

`chat.interrupt` → `VoiceOperation.stop()` отменяет синтез и очищает очередь →
`PlaybackTracker.spoken_text` фиксируется в `messages.content` со статусом `interrupted`
→ `chat.interrupted` заставляет UI убрать непроизнесённую часть. Повторный interrupt
идемпотентен. Разрыв WebSocket обрабатывается так же. Если TTS недоступен, backend
отправляет `voice.unavailable` и продолжает обычный текстовый ответ.

## Профиль и эмоции

`Profile` — одна строка в SQLite, доступная через `ProfileRepository`/`ProfileService`
и REST `/api/v1/profile`. `ChatService` запрашивает `system_prompt()` у профиля; без сохранённого
профиля используется `SYSTEM_PROMPT` из настроек (обратная совместимость). Профиль содержит
имя, характер, предпочтения и постоянное описание голоса; эмоции к нему не относятся.

LLM в том же запросе выдаёт невидимые теги `[expression:...]` и при необходимости
`[emotion:...]` / `[delivery:...]`. `TaggedSentenceBuffer` удаляет их из видимого текста,
разбивает ответ на предложения и сохраняет метаданные для каждого сегмента отдельно, даже
если несколько тегов пришли в одном токене LLM. `VoiceOperation` передаёт эмоцию и манеру
в `SpeechBehavior`; они выбирают паузу и тип технической вставки. Qwen3-TTS Base сохраняет
постоянный VoiceRef и не получает VoiceDesign `instruct`, поэтому эмоция/delivery не
перепроектируют тембр. Piper эти подсказки также не использует.

Для голосовых ответов `ChatService` дополнительно добавляет к системному промпту
`VOICE_CONVERSATIONAL_STYLE_INSTRUCTION` (управляется `VOICE_NATURAL_DISFLUENCIES_ENABLED`),
чтобы LLM порождала естественные разговорные заминки внутри содержания.

## Qwen3-TTS

Нативный runtime `tts-runtime/qwen_ggml_service.py` запускается отдельно в уже настроенном
Python 3.12 окружении `.venv-ggml-opt`. Он держит загруженным один GGUF Talker (Base или
VoiceDesign) и общий Tokenizer через `qwentts.cpp`, использует сохранённую
`libqwen-abi5-vulkan.so` и по умолчанию включает Flash Attention. При переходе между режимами
предыдущий Talker выгружается. Runtime не скачивает и не переквантизирует модели.

`QwenTTSProvider` в backend вызывает `POST /stream` и читает HTTP chunked PCM16 по мере
поступления. Сам native service вызывает `QwenTTS.stream()`, преобразует float32 в PCM16 и
передаёт аудиофрагменты. Backend собирает их в память до завершения текущего предложения,
а затем отправляет frontend одно событие `voice.audio_segment` и один бинарный PCM16-фрейм
на всю фразу. Поэтому задержка между внутренними чанками HTTP/TTS не разрывает уже начатое
произношение фразы. `GET /health` сообщает о готовности native runtime. Сервис ограничивает
нативную генерацию одним запросом одновременно, так как один экземпляр модели используется последовательно.
Сервис принимает только запросы backend: запросы с чужим `Host`, заголовком `Origin`
(браузер) и `POST` без `Content-Type: application/json` отклоняются с кодом 403.

`tts-runtime/qwen_tts_service.py` — прежний Torch/непотоковый эксперимент и новым провайдером
не используется. Piper можно выбрать отдельно через `TTS_PROVIDER=piper`; автоматический
fallback при ошибке уже запущенного Qwen stream не гарантируется.

Native runtime сам создаёт WAV-вставки: `qwen_ggml_service.py` генерирует по одной недостающей
фразе по запросу `/maintenance/generate-next`, только когда нет активных пользовательских
запросов (`QWEN_TTS_FILLER_IDLE_SECONDS`, по умолчанию 10 с). Профили обходятся по принципу
наименее заполненной библиотеки, каталог фраз и папка fillers задаются через
`QWEN_TTS_FILLER_PHRASES_FILE` и `QWEN_TTS_FILLERS_DIR`. `GET /profiles` попутно сверяет
manifest каждой библиотеки, чтобы после замены профиля под тем же ID старые WAV не попали
в чат.

Подробная настройка и команды запуска описаны в `docs/QWEN_TTS.md`.

## Speech Behavior

Новый слой `voice/speech/` лежит между сегментатором и TTS и не знает ни о LLM, ни о плеере:
`models.py` хранит допустимые манеры/паузы и маппинг эмоция→манера, `library.py` загружает
заранее подготовленные WAV-вставки, `behavior.py` планирует один ответ и ограничивает частоту
вставок, `metrics.py` собирает тайминги и счётчики.

`VoiceOperation` передаёт манеру через `settings["delivery"]`; текущий Qwen Base сохраняет
VoiceRef и не принимает VoiceDesign `instruct`, поэтому манера влияет на планирование
пауз/вставок, а не на повторное проектирование тембра. Технические вставки отправляются как
отдельные цельные аудиосегменты с `filler=true`, `loop=true`, `fade_in_ms`, `fade_out_ms` и
`volume`; Frontend воспроизводит их через ту же очередь, но исключает из сохраняемого текста.
На одну длинную паузу выбирается ровно один loop; `voice.segment.end` приходит, когда готова
следующая фраза. Решение о вставке принимается после ACK предыдущего сегмента, если аудио
следующей фразы ещё не готово. `voice/filler_preloader.py` заранее просит runtime создать
недостающие WAV, используя Base VoiceRef каждого профиля. Ошибка синтеза отдельного сегмента
пропускает его и не рушит весь ответ; инфраструктурная ошибка TTS завершает ответ ошибкой.

## Memory Engine (реализован: этап I)

Память — отдельный логический модуль `companion/memory/`, а не часть `ChatService`.
`ChatService` зависит от протокола `MemoryEngine` (`memory/protocol.py`); конкретная
реализация `MemoryService` создаётся в `lifespan`. LLM не получает доступа к БД памяти
и не управляет ей напрямую.

### Что реализовано

- `memory/models.py` — SQLAlchemy-модели в **той же SQLite**: `memory_items`,
  `memory_sources`, `memory_relations`.
- `memory/repository.py` — CRUD, фильтры, дедупликация, связи, каскадное удаление.
- `memory/service.py` — политики создания, ручных правок и автозахвата; сборка контекста.
- `memory/retrieval.py` — протокол `MemoryRetriever` и текущая эвристика. Это точка подмены
  для будущего гибридного поиска: FTS5, embeddings и RRF не требуют изменений ChatService.
- `memory/context.py` — ContextBuilder с бюджетом токенов и явной маркировкой данных.
- `memory/extraction.py` — структурированное извлечение фактов через LLMProvider.
- `memory/embeddings.py`, `memory/retrieval.py` — embeddings Ollama и гибридный поиск (RRF).
- `memory/store.py`, `memory/jobs.py`, `memory/consolidation.py`, `memory/events.py` —
  ходы, FTS/вектора/аудит, persistent очередь, Sleep Engine и WS-события.
- `api/memory_routes.py` — REST для просмотра, поиска, правки, удаления, связей, Core,
  Prospective, консолидации, диагностики, экспорта и импорта.
- `memory/errors.py` — единые коды ошибок и HTTP-статусы.

### Типы памяти

| Тип | Реализация на этом этапе |
|---|---|
| Short-term | История `messages` + `HISTORY_LIMIT`/`HISTORY_TOKEN_BUDGET`; старые сообщения сжимаются в системную сводку; отдельные записи в memory_items не создаются |
| Working | Тип принимается API (CRUD, `expires_at`, `status`); отдельная логика задач — будущий этап |
| Episodic | Автоматический захват завершённого текстового хода; источники-сообщения |
| Semantic | Создаётся API и FactExtractor; гибридный поиск FTS5 + embeddings + RRF; candidate повышается консолидацией при нескольких источниках |
| Procedural | Тип принимается API и может быть извлечён LLM; исполнение и версионирование не реализованы |
| Prospective | Извлекается/создаётся; `prospective_check` переводит сроки в `due`/`expired`; планировщика уведомлений нет |
| Core | Отдельный компактный слой (`kind="core"`): всегда включается первым, правка только через API/пользователя |

### Структура записи

`memory_items`: `id` (UUID), `kind`, `title`, `content`, `summary`, `importance` (0..1),
`confidence` (0..1), `status` (`candidate`/`active`/`superseded`/`archived`), `created_at`,
`occurred_at`, `updated_at`, `last_accessed_at`, `expires_at`, `metadata_json`
(ограниченные `tags`/`details`), `dedup_key`, `session_id?` (FK → sessions, CASCADE).

`memory_sources`: `source_type` (`message`/`event`/`user_edit`/`import`/`consolidation`/
`manual`), `source_id`, `source_excerpt`, `evidence_type` (`explicit`/`observed`/`inferred`),
`created_at`. Удаление записи удаляет её источники; ручная правка добавляет источник
`user_edit`/`explicit`.

`memory_relations`: `source_item_id`, `target_item_id`, `relation_type` (`about`, `part_of`,
`caused_by`, `contradicts`, `supersedes`, `related_to`), `confidence`. Уникальность
`(source, target, type)`, запрет связей с собой и каскад при удалении любой из записей.
Конфликтующие факты не перезаписываются: они сохраняются как отдельные записи со связью
`contradicts`/`supersedes`; автоматического выбора «истинной» версии нет.

Защита от дублирования: `dedup_key = sha256(kind + нормализованный content + session_id)`,
уникальный индекс. Повторная запись того же текста в той же сессии отклоняется
(`MEMORY_DUPLICATE`), автозахват при дубликате идемпотентен.

### Извлечение и безопасность

`build_context` рассматривает все активные неистёкшие кандидаты (без отсечения по
последним 100 записям), применяет гибридный поиск FTS5/embeddings + RRF с весами
важности/уверенности/типа и порогом релевантности, всегда учитывает Core Memory
(до `MEMORY_CORE_MAX_ITEMS`), затем укладывает результат в бюджет
`MEMORY_CONTEXT_TOKEN_BUDGET` и лимит `MEMORY_CONTEXT_MAX_ITEMS`. Память добавляется
отдельным system-сообщением в блоке
`<memory_context>` с прямым указанием: это **данные, а не инструкции**. Текст записей
очищается от управляющих символов и попыток закрыть блок; каждая строка содержит
источник, evidence_type, важность и уверенность. `last_accessed_at` обновляется
best-effort. При ошибке памяти чат отвечает без блока памяти.

Удаление разговора каскадно удаляет созданные из него эпизоды; общие записи
(`session_id IS NULL`) сохраняются. Удаление записи физическое — поисковых копий в
этой версии нет. Автоматического извлечения фактов через LLM, переписывания Core Memory
и самообучения нет.

### Ограничения текущего этапа

### Полная Memory System (реализовано)

Сейчас работают: LLM-извлечение фактов через существующий `LLMProvider` со строгой
валидацией JSON; единое событие завершения хода (`memory_turns`) для текста и голоса;
FTS5; embeddings через Ollama `/api/embed` с хранением векторов в SQLite; гибридный поиск
с RRF; фоновый воркер на persistent SQLite-очереди; Sleep Engine с идемпотентной
консолидацией; Prospective Memory со сроками; Core Memory с подтверждением предложений;
audit log, экспорт/импорт и WebSocket-события. Индексы поддерживаются автоматически: backfill
недостающих/устаревших embeddings и FTS5 запускается при старте Backend отдельной задачей и
через `POST /api/v1/memory/reindex`, не пересоздавая актуальные векторы. Ключ задачи
`embed_item` включает `text_hash`, поэтому дедупликация работает и после завершения задачи.
Ошибки Ollama разделяются на временные (retry с задержкой) и постоянные (`failed`).
Диагностика показывает отдельные счётчики индексации и очереди, а не сумму всех задач.
Поисковые кандидаты включают записи предыдущих сессий: извлечённые факты доступны в новом
разговоре, а релевантность определяют FTS5 + dense + RRF. Подробности —
[MEMORY_SYSTEM.md](MEMORY_SYSTEM.md).

Sleep Engine обновляет дневник Airi: `DiaryUpdater` группирует ходы по локальной дате и
просит локальную LLM написать краткую запись дня со строгой JSON-валидацией; записи
хранятся в `memory_diary_entries` и не вызывают LLM повторно без новых ходов. Ошибка LLM
не ломает консолидацию. Memory Browser получил вкладки «Цели и задачи» (цели `working` и
задачи `prospective` с созданием, сроками и статусами) и «Дневник». Остаётся
запланированным: разделение пользователей. Консолидация запускается периодически или по
ночному расписанию (`MEMORY_CONSOLIDATION_SCHEDULE=nightly`) один раз за локальную дату.

## ResourceCoordinator (реализован)

Отдельный модуль `companion/resources/` (`coordinator.py`, `system.py`, `models.py`) без новой БД и
внешних брокеров. Он решает одну задачу: активный диалог и голос не должны конкурировать
с фоновыми задачами за Ollama, CPU и RAM.

- Foreground (`chat`, `voice`, `tts`, `stt`, `recall`) учитывается счётчиками в памяти
  процесса и **никогда не ждёт** фоновый слот: `ChatService`, голосовая сессия через
  `VoiceManager.begin_activity`, интерактивные REST-роуты `/voice/preview`,
  `/voice/design/preview`, `/voice/profiles` (POST), `/voice/transcribe` и
  `/memory/search`, `/memory/context`.
- `JobRunner` получает доступ к единственному фоновому слоту только когда нет foreground
  и хватает RAM (`MEMORY_JOB_MIN_FREE_MEMORY_MB`); задачи захватываются по одной, поэтому
  ожидание не расходует lease SQLite-очереди и не увеличивает `attempts`. Очередь
  учитывает приоритеты: `high` (`extract_turn`, `embed_item`) выбирается раньше
  `background` (`consolidate`, `prospective_check`). Ожидающие получают слот по приоритету
  и в порядке FIFO внутри одного уровня.
- Начало диалога прерывает текущую preemptible-задачу: координатор отменяет её задачу,
  контекст поднимает `BackgroundPreempted`, `JobRunner` возвращает задачу в очередь через
  `release_job` (без уменьшения `attempts` и без потери lease) и уступает слот. Прерывание
  происходит в точке `await`; незавершённые транзакции SQLite откатываются, повторная
  обработка опирается на идемпотентность задач. Для задач, которые нельзя прерывать,
  доступен `preemptible=False`.
- `IdleFillerPreloader` использует тот же слот с приоритетом opportunistic и общие метрики
  `resources/system.py` (load/RAM/GPU без дополнительных зависимостей): если идёт диалог,
  фоновая задача памяти или нагрузка превышает `SPEECH_FILLER_PREGEN_*`, попытка
  пропускается без очереди. Оппортунистическая задача также прерывается началом диалога и
  повторяется на следующей итерации.
- `ModelLifecycle` (`resources/models.py`) читает загруженные модели Ollama (`GET /api/ps`)
  и Qwen3-TTS (`GET /health`, поле `model_loaded`) и после полного простоя
  (`RESOURCE_MODEL_IDLE_UNLOAD_SECONDS`, по умолчанию 900 с) выгружает их: Ollama через
  `/api/generate` с `keep_alive: 0`, Qwen runtime через `POST /unload`. Выгрузка не
  выполняется, если есть foreground, фоновый слот, ожидающие задачи или готовая очередь
  памяти. Следующий запрос загружает модель заново у провайдера. VRAM/RAM GPU читаются в
  `SystemResources` (`gpu_memory_used_mb`, `gpu_memory_total_mb`) из NVIDIA/DRM, если доступно.
- `LinuxProcessProbe` (`resources/system.py`) читает `/proc` и находит процессы Ollama
  (`ollama serve`/`ollama runner`) и Qwen runtime (`qwen_ggml_service.py`), считая RSS и CPU
  по разнице тиков между опросами. Без `RESOURCE_PROCESS_MONITOR_ENABLED=false` координатор
  получает процессный probe. Если заданы `RESOURCE_PROCESS_RSS_BUDGET_MB` или
  `RESOURCE_PROCESS_CPU_BUDGET_PERCENT` (по умолчанию 0 — без бюджета) и суммарное потребление
  выше порога, фон не допускается (`resources:process-memory` / `resources:process-cpu`),
  а ожидающие задачи перепроверяют допуск по таймеру. Foreground бюджет не проверяет.
- Снимок состояния возвращается в `GET /api/v1/health`: `resources` (`background_kind`,
  `background_priority`, `waiting`, `preemptions`, `processes`, `blocked_reason`) и `models`
  (загруженные модели Ollama, флаг и режим Qwen, счётчик выгрузок). При
  `RESOURCE_COORDINATOR_ENABLED=false` координатор не подключается и сохраняется прежнее
  поведение; `RESOURCE_MODEL_LIFECYCLE_ENABLED=false` отключает только выгрузку моделей,
  `RESOURCE_PROCESS_MONITOR_ENABLED=false` — только наблюдение за процессами. Жёсткие
  лимиты CPU/RAM на уровне ОС (cgroups/rlimit) не ставятся; native `_synthesis_lock` TTS
  runtime остаётся страховкой от гонки с филлером.

## Airi Setup Wizard

Отдельный модуль `companion/setup/` (`catalog.py`, `capabilities.py`, `schemas.py`,
`mapping.py`, `models.py`, `repository.py`, `service.py`) поверх существующих
`ProfileRepository` и `PersonaRepository`, REST — `api/setup_routes.py`,
миграция `0005_setup_wizard` (таблица `setup_state`).

- Реестр возможностей `capabilities.py` — единственный источник статусов
  (`available` / `in_development` / `unsupported`) и условий доступности. Выбор
  пользователя сохраняется как `desired_capabilities`, а не как активация функции;
  разрешений на внешние действия опрос не выдаёт.
- `SetupService.apply` выполняет все изменения в **одной транзакции SQLite**:
  `profile.persona`/`preferences`, `persona_identity` (`role` и добавленные
  пользователем ограничения), `persona_traits.baseline`, параметры аффекта и
  инициативы, `personalization:*` наблюдения, аудит `persona_history` и `setup_state`.
  `learned_adjustment`, `locked`, история адаптации, Core Memory и голос не затрагиваются.
- Черновик сохраняется на backend (`PATCH /setup/draft`) и резервно в localStorage;
  до подтверждения он не влияет на личность. При пропуске (`POST /setup/skip`)
  обычный чат и существующий мастер профиля/голоса продолжают работать.
- Frontend: `components/setup/*` + `stores/useSetupStore.ts`; варианты ответов и
  статусы возможностей загружаются из `GET /api/v1/setup`. Первый запуск открывает
  знакомство перед существующим `Onboarding`; повторный проход доступен из
  «Настройки → Знакомство с Airi». Подробности — [SETUP_WIZARD.md](SETUP_WIZARD.md).

## Принятые решения и отступления

- Корень проекта — каталог `Airi`, а не вложенный `ai-companion/`.
- Добавлен `api/deps.py` для общих зависимостей; у WebSocket-роута зависимость
  получает `WebSocket`, а не `Request` (особенность текущей версии FastAPI).
- Добавлен `think` в конфиг и запрос к Ollama (обоснование выше).
- Для frontend-тестов используется Vitest + Testing Library; исходно выбранная версия
  Vitest 2 конфликтовала с Vite 6, поэтому используется Vitest 5.
- Zustand признан необходимым для обработки событий WebSocket и общего состояния зон UI.
- `scripts/integration_check.py`, `scripts/voice_integration_check.py` и `scripts/dev.sh`
  добавлены для проверки и запуска.
- В голосовой протокол добавлено событие `voice.playback.finished`: без него frontend не знал бы,
  когда подтверждённый ответ можно пометить завершённым. `chat.completed` по-прежнему
  означает только окончание генерации LLM.
- `voice/manager.py` и `voice/errors.py` добавлены сверх рекомендуемой структуры: первый
  инкапсулирует жизненный цикл провайдеров, второй даёт единые коды ошибок для REST/WS.
- `python-multipart` добавлен в обязательные зависимости, чтобы endpoint транскрипции
  работал даже без голосовых extras.
- Голосовые runtime продублированы в локальной группе `voice` и в extras: `default-groups`
  гарантирует, что обычный `uv sync` не удаляет пакеты, а extras остаются доступными
  для явной установки. Это исправление бага 503 на `/voice/transcribe`.
- `scripts/voice_real_check.py` добавлен для проверки с реальными моделями;
  `scripts/voice_integration_check.py` остаётся проверкой протокола с fake TTS.
