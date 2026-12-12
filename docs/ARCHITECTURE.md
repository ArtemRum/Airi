# Архитектура Airi (Prototype 0.2 — Foundation + Voice Engine)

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
       → chat.delta → SentenceBuffer → TTS → voice.audio_chunk + binary PCM16
       → AudioPlayer → voice.playback.ack → фиксация произнесённого текста в SQLite
```

Приложение — модульный монолит. Backend и frontend запускаются отдельными процессами;
браузер не обращается к Ollama напрямую. Vite в dev-режиме проксирует `/api` на backend,
поэтому REST и WebSocket для браузера выглядят как same-origin запросы.

## Backend

Точка входа — `companion.main:app` (создаётся фабрикой `create_app`). В `lifespan`:

1. Создаётся `Database` из `DATABASE_URL` (каталог БД создаётся через `pathlib`).
2. Выполняется `Base.metadata.create_all` — таблицы появляются при первом запуске.
3. Создаётся `OllamaProvider`; он же закрывает `httpx.AsyncClient` при остановке приложения.
4. Создаётся `ChatService`, который связывает репозитории и провайдера.

Все объекты лежат в `app.state`; зависимости в `api/deps.py` читают их оттуда.
`create_app(settings, database=..., provider=...)` позволяет подменить БД и провайдера
в тестах, не поднимая реальную Ollama.

### Конфигурация

`core/config.py` — `pydantic-settings`. Источник значений: окружение или `backend/.env`.
Ни адреса, ни системный промпт, ни путь к БД в коде не хардкодятся. Параметры:
`APP_HOST`, `APP_PORT`, `OLLAMA_BASE_URL`, `OLLAMA_TIMEOUT`, `HEALTH_CHECK_TIMEOUT`,
`OLLAMA_THINK`, `DATABASE_URL`, `SYSTEM_PROMPT`, `HISTORY_LIMIT`, `MAX_MESSAGE_LENGTH`,
`CORS_ORIGINS`. CORS явно перечисляет локальные origins; `*` не используется.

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
4. Загружает последние 30 сообщений в хронологическом порядке и строит контекст:
   `[{"role": "system", ...}, ...история]`. Сообщения со статусом `failed` в контекст не идут.
5. Создаёт сообщение ассистента со статусом `pending` и отдаёт событие `chat.started`.
6. Потоково отдаёт `chat.delta` для каждого токена.
7. По завершении сохраняет полный текст и статус `completed`, отдаёт `chat.completed`.
8. При ошибке/отмене сохраняет уже полученный фрагмент со статусом `failed` и
   пробрасывает исключение. Запись пользователя при этом остаётся.

Сохранение финального статуса обёрнуто в `asyncio.shield`, чтобы отключение клиента
не прерывало запись в БД.

### SQLite

Две таблицы:

- `sessions`: `id` (UUID), `title`, `created_at`, `updated_at`.
- `messages`: `id` (UUID), `session_id` (FK → sessions.id, `ON DELETE CASCADE`),
  `role`, `content`, `status`, `model?`, `created_at`.

Индексы: `session_id`, `created_at` и составной `(session_id, created_at)`.
Сообщения выбираются сортированными по времени. Для SQLite включён `PRAGMA foreign_keys=ON`,
каскадное удаление дублируется ORM-связью `cascade="all, delete-orphan"`.
Миграции (Alembic) не используются, пока схема не стабилизировалась.

Репозитории (`db/repositories.py`) — единственное место работы с SQLAlchemy outside `db/`.
HTTP-обработчики и WebSocket не строят SQL-запросы.

### WebSocket

`/api/v1/ws` принимает только `chat.send` (`schemas/chat.py`) и отдаёт четыре события
(`schemas/events.py`): `chat.started`, `chat.delta`, `chat.completed`, `chat.error`.
У всех событий операции один и тот же `request_id`.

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
  `sherpa_stt.py` (offline transducer) и `piper_tts.py` (`PiperVoice.synthesize`).
- `voice/audio/wav.py` валидирует PCM16 mono, лимиты 60 с / 10 МБ;
  `processing.py` делает реальный ресэмплинг и нормализацию int16 → float32.
- `voice/services/sentence_buffer.py` выделяет предложения по `.!?` и `\n`, не разбивает
  десятичные числа и сокращения, ограничивает длину сегмента.
- `voice/services/voice_output.py`: `EventWriter` сериализует все отправки в WebSocket,
  `VoiceOperation` держит очередь сегментов (bounded), порядок фрагментов и backpressure
  по суммарному объёму аудио в полёте. Синтез Piper выполняется через `asyncio.to_thread`.
- `voice/services/playback_tracker.py` хранит ACK-и подтверждённые сегменты.
- REST: `/voice/status` (реальные проверки) и `/voice/transcribe` (multipart WAV).
- `ChatService.generate` получил необязательные `response_mode` и `voice`: в голосовом
  режиме полный текст **не** записывается в БД, а по токенам отдаётся в SentenceBuffer.

### Frontend

- `voice/audio/audioCapture.ts`: `getUserMedia` только по кнопке, AudioWorklet, накопление
  PCM-блоков, WAV 16 kHz, автостоп по лимиту, полное освобождение tracks/AudioContext.
- `voice/audio/audioPlayer.ts`: PCM16 → `AudioBuffer`, планирование через
  `AudioContext.currentTime`, последовательная очередь, ACK только после `onended`.
- `voice/hooks/*` и `voice/components/*`: Push-to-Talk, реальные статусы STT/TTS/микрофона,
  выбор устройства, скорость/громкость, переключение текстового и голосового режима.
- `chat.send` расширен полями `response_mode` и `voice_settings`; скорость и громкость
  реально передаются в Piper, а не только отображаются в UI.

### Прерывание

`chat.interrupt` → `VoiceOperation.stop()` отменяет синтез и очищает очередь →
`PlaybackTracker.spoken_text` фиксируется в `messages.content` со статусом `interrupted`
→ `chat.interrupted` заставляет UI убрать непроизнесённую часть. Повторный interrupt
идемпотентен. Разрыв WebSocket обрабатывается так же. Если TTS недоступен, backend
отправляет `voice.unavailable` и продолжает обычный текстовый ответ.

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
