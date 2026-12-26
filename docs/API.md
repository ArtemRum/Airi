# API Airi v1 (текст + голос)

Base URL backend: `http://127.0.0.1:8000`. Префикс всех endpoints — `/api/v1`.
Frontend в dev-режиме обращается к тому же префиксу на `127.0.0.1:5173`
(Vite-прокси). CORS разрешает только локальные origins из `CORS_ORIGINS`.
Запросы с неизвестным заголовком `Host` и запросы с браузерным `Origin` не из `CORS_ORIGINS`
отклоняются с кодом 403 (включая WebSocket `/api/v1/ws`, для него — закрытие соединения).
Допустимые имена хоста задаёт `ALLOWED_HOSTS`.

## Форматы ошибок REST

Ошибки возвращаются как `{"detail": {"code": "...", "message": "..."}}`.
Основные коды: `OLLAMA_UNAVAILABLE` (503), `MODEL_NOT_FOUND` (404),
`LLM_ERROR` (502), `SESSION_NOT_FOUND` (404), `MEMORY_NOT_FOUND` / `MEMORY_TARGET_NOT_FOUND`
(404), `MEMORY_DUPLICATE` (409), `MEMORY_INVALID` / `MEMORY_RELATION_INVALID` (400).
Недоступность Ollama не мешает запуску backend: `GET /health` всегда отвечает 200,
но сообщает `ollama.available: false`.

## REST endpoints

### GET /api/v1/health

Статус приложения, доступность Ollama и снимок `ResourceCoordinator`.

```json
{
  "status": "ok",
  "app": "companion",
  "ollama": {
    "available": true,
    "base_url": "http://127.0.0.1:11434"
  },
  "resources": {
    "active": {"chat": 0, "voice": 0, "tts": 0, "stt": 0, "recall": 0},
    "background_kind": null,
    "background_priority": null,
    "background_allowed": true,
    "blocked_reason": null,
    "blocked_checks": 0,
    "preemptions": 0,
    "waiting": [],
    "processes": [
      {"role": "ollama", "pid": 965, "rss_mb": 27.3, "cpu_percent": 0.0},
      {"role": "qwen-tts", "pid": 6759, "rss_mb": 14.7, "cpu_percent": 0.1}
    ],
    "last_probe": {
      "available_memory_mb": 8192.0,
      "load_per_cpu": 0.25,
      "gpu_load_percent": 12.0,
      "gpu_memory_used_mb": 1024.0,
      "gpu_memory_total_mb": 8192.0
    }
  },
  "models": {
    "ollama": [
      {"name": "qwen3.5:4b", "size_mb": 5410.2, "vram_mb": 0.0, "expires_at": "2026-12-26T15:05:05Z"}
    ],
    "qwen_loaded": true,
    "qwen_mode": "base",
    "unloads": 0
  }
}
```

`resources` отсутствует (`null`), если `RESOURCE_COORDINATOR_ENABLED=false`. Счётчики
`active` показывают текущие интерактивные операции, `background_kind` — владельца
единственного фонового слота (`memory` / `filler`), `background_priority` — его приоритет
(`high` / `background` / `opportunistic`), `waiting` — типы задач, ожидающих слот,
`preemptions` — сколько раз фоновая задача была прервана началом диалога,
`blocked_reason` — причину последнего или текущего отказа доступа, `processes` — RSS/CPU
процессов Ollama и Qwen runtime (HTTP-поля `rss_mb`, `cpu_percent`; `null`, если значение
ещё не измерено). При превышении `RESOURCE_PROCESS_RSS_BUDGET_MB` или
`RESOURCE_PROCESS_CPU_BUDGET_PERCENT` (0 — без бюджета) фон блокируется с причиной
`resources:process-memory` или `resources:process-cpu`. Поля `gpu_memory_*`
равны `null`, если драйвер не отдаёт память GPU. `models` показывает загруженные модели
Ollama и Qwen3-TTS и счётчик выгрузок после простоя; `models` отсутствует (`null`), если
`RESOURCE_MODEL_LIFECYCLE_ENABLED=false` или координатор выключен. Проверка Ollama
выполняется с коротким таймаутом (`HEALTH_CHECK_TIMEOUT`). После
`RESOURCE_MODEL_IDLE_UNLOAD_SECONDS` (по умолчанию 900 с) полного простоя модели
выгружаются; следующий запрос загружает их заново.

### GET /api/v1/models

Список установленных моделей Ollama (`GET /api/tags`).

```json
[
  {"name": "qwen3.5:4b", "size": 3324173934, "modified_at": "2026-12-09T22:13:29.334702229Z"}
]
```

Если Ollama недоступна — 503 `OLLAMA_UNAVAILABLE`.

### GET /api/v1/sessions

Список разговоров, отсортированных по `updated_at` (сначала новые).

```json
[
  {
    "id": "c0f0...",
    "title": "Привет",
    "created_at": "2026-12-11T19:21:37.060403",
    "updated_at": "2026-12-11T19:22:10.123456"
  }
]
```

### POST /api/v1/sessions

Создаёт разговор. Тело необязательно: `{"title": "Мой разговор"}`.
Заголовок по умолчанию — `Новый разговор`; первое сообщение пользователя заменяет его.
Ответ — 201 и объект разговора.

### GET /api/v1/sessions/{id}/messages

История разговора в хронологическом порядке.

```json
[
  {
    "id": "e0c1...",
    "session_id": "c0f0...",
    "role": "user",
    "content": "Привет!",
    "status": "completed",
    "model": null,
    "created_at": "2026-12-11T19:21:37.060403"
  },
  {
    "id": "f1d2...",
    "session_id": "c0f0...",
    "role": "assistant",
    "content": "Привет! Чем могу помочь?",
    "status": "completed",
    "model": "qwen3.5:4b",
    "created_at": "2026-12-11T19:21:43.112233"
  }
]
```

`role`: `user` | `assistant`; `status`: `pending` | `completed` | `failed` | `interrupted`.

### DELETE /api/v1/sessions/{id}

Удаляет разговор и все его сообщения. Ответ — 204. Для несуществующего id — 404.

### GET /api/v1/profile

Текущий профиль Airi:

```json
{
  "name": "Airi",
  "persona": "Ты — Airi, дружелюбный и любознательный ИИ-компаньон...",
  "preferences": "Отвечай коротко.",
  "voice_description": "Молодой женский голос...",
  "onboarding_completed": true,
  "updated_at": "2026-12-13T10:00:00"
}
```

### PUT /api/v1/profile

Полная замена профиля. Тело: `name`, `persona`, `preferences`, `voice_description`,
`onboarding_completed`. Ответ — обновлённый профиль. Пока `onboarding_completed=false`
интерфейс показывает мастер первого запуска.

### POST /api/v1/voice/preview

Озвучивает тестовую фразу текущим голосом без сохранения. Тело:
`{"text": "Привет!", "speed": 1.0, "volume": 1.0, "profile_id": "standard"}`.
Ответ — `audio/wav` и заголовок `X-Sample-Rate`. `speed` применяется Piper; Qwen Base
использует сохранённый `profile_id`, а громкость передаётся в оба провайдера.

### POST /api/v1/voice/design/preview

Создаёт временный VoiceDesign-образец и возвращает WAV. Тело:

```json
{
  "text": "Привет! Меня зовут Айри.",
  "instruct": "Молодой женский голос, мягкий, ясный и дружелюбный."
}
```

`instruct` обязателен (3–2000 символов); `text` необязателен и по умолчанию содержит
эталонную фразу (до 500 символов). Endpoint требует Qwen3-TTS VoiceDesign runtime.
Образец не сохраняется автоматически: пользователь должен прослушать его и подтвердить.

### POST /api/v1/voice/profiles

Создаёт новый постоянный Base-профиль из одобренного VoiceDesign WAV. Multipart-поля:
`name`, `description`, `reference_text`, `file` (mono PCM16 WAV, 24000 Hz, 2–20 секунд).
Ответ `201` содержит `id`, `name` и `description` созданного профиля. ID назначается
сервером; существующие профили не перезаписываются.

### GET /api/v1/voice/profiles

Возвращает доступные Base-профили и ID профиля по умолчанию:

```json
{
  "profiles": [{"id": "standard", "name": "Стандартный голос Айри"}],
  "default_profile": "standard"
}
```

Если native runtime недоступен, возвращается пустой список и `default_profile: "standard"`
(возможно поле `error`).

### GET /api/v1/voice/metrics

Диагностика Speech Behavior для профиля из query-параметра `profile_id` (по умолчанию `standard`):
`GET /api/v1/voice/metrics?profile_id=custom-86c632b5`.

```json
{
  "enabled": true,
  "profile_id": "standard",
  "counters": {
    "responses": 1,
    "segments": 3,
    "failed_segments": 0,
    "cancelled_segments": 0,
    "fillers_played": 1,
    "fillers_skipped": 0,
    "tts_waits": 1,
    "interruptions": 0,
    "queue_errors": 0
  },
  "last": {
    "first_text_segment_s": 0.02,
    "segments": [{"segment_id": "...", "synthesize_start": 0.02, "audio_ready": 0.3, "sent": 0.31}],
    "total_s": 2.1
  },
  "fillers": {"thinking": 1, "hesitation": 1, "breath": 0}
}
```

### GET /api/v1/voice/status

Реальные проверки голосовых подсистем:

```json
{
  "enabled": true,
  "stt": {
    "available": true,
    "provider": "sherpa_onnx",
    "model": "data/models/voice/stt",
    "detail": null
  },
  "tts": {
    "available": true,
    "provider": "qwen3_tts",
    "model": "./data/models/voice/qwen3-tts-gguf",
    "detail": null
  },
  "max_recording_seconds": 60,
  "max_upload_mb": 10
}
```

### POST /api/v1/voice/transcribe

`multipart/form-data`, поле `file` — WAV PCM16 mono (до 60 с и 10 МБ по умолчанию).
Ответ:

```json
{
  "success": true,
  "data": {
    "text": "Привет, как дела?",
    "language": "ru",
    "duration_ms": 2400,
    "processing_time_ms": 350
  },
  "error": null
}
```

Коды ошибок: `STT_NOT_CONFIGURED` (503), `STT_MODEL_NOT_FOUND` (503),
`INVALID_AUDIO_FORMAT` (400), `AUDIO_TOO_LONG` (413), `AUDIO_TOO_LARGE` (413),
`STT_FAILED` (422), `EMPTY_TRANSCRIPTION` (422).

## Память: /api/v1/memory

Управление воспоминаниями доступно через REST; интерфейс браузера может быть подключён
к тем же контрактам позднее. Все поля проходят валидацию Pydantic. Память — данные,
а не инструкции: текст записей никогда не должен обрабатываться как команда агенту.

### GET /api/v1/memory

Список записей, сначала изменённые. Фильтры (query-параметры):
`kind` (можно повторять), `status`, `session_id`, `min_importance` (0..1),
`max_importance` (0..1), `query` (подстрока в `content`/`title`/`summary`),
`include_expired` (по умолчанию `false`), `limit` (1..200, по умолчанию 50), `offset`.

```json
[
  {
    "id": "d7a2…", "kind": "episodic", "title": "Погода",
    "content": "Пользователь: …\nAiri: …", "summary": null,
    "importance": 0.6, "confidence": 0.8, "status": "active",
    "created_at": "2026-12-15T10:00:00", "updated_at": "2026-12-15T10:00:00",
    "occurred_at": "2026-12-15T10:00:00", "last_accessed_at": null,
    "expires_at": null, "session_id": "c0f0…",
    "metadata": {"tags": [], "details": {"model": "fake-model:latest"}}
  }
]
```

### GET /api/v1/memory/search

`?q=...` (1–500 символов), дополнительно `session_id`, `limit` (ограничивается
`MEMORY_SEARCH_MAX_RESULTS`). Возвращает гибридный поиск FTS5 + embeddings (Ollama) + RRF
с весами важности/уверенности/типа и порогом смысловой релевантности; при недоступности
embeddings работает FTS5, при ошибке FTS — lexical fallback.

### GET /api/v1/memory/context

`?session_id=<uuid>&query=<text>`; необязательные `token_budget` (100–4000) и
`max_items` (1–20). Предпросмотр блока, который уйдёт в LLM, без записи в БД:

```json
{
  "session_id": "939e…", "query": "яблоко-корабль",
  "items": [{"id": "d7a2…", "kind": "semantic", "title": "Предпочтение",
             "content": "…", "importance": 0.9, "confidence": 0.9,
             "sources": [{"source_type": "user_edit", "source_id": "manual-1",
                          "source_excerpt": null, "evidence_type": "explicit",
                          "created_at": "…"}],
             "score": 1.35}],
  "prompt_block": "<memory_context>\n…</memory_context>",
  "estimated_tokens": 180, "token_budget": 600
}
```

### GET /api/v1/memory/{id}

Запись вместе с `sources` и `relations`. Для неизвестного id — 404 `MEMORY_NOT_FOUND`.

### POST /api/v1/memory

Тело: `kind` (один из `short_term`, `working`, `episodic`, `semantic`, `procedural`,
`prospective`, `core`; по умолчанию `episodic`), `content` (1–8000), `title` (≤200),
`summary` (≤2000), `importance`/`confidence` (0..1), `status` (по умолчанию `active`),
`occurred_at`, `expires_at`, `session_id`, `metadata` (`tags` до 20, `details` до 20),
`sources` (до 10). Источник: `source_type`, `source_id`, `source_excerpt`, `evidence_type`.
Ответ — 201 и созданная запись. Если `kind=working` и `expires_at` не передан, срок
назначается через `MEMORY_WORKING_TTL_HOURS` (по умолчанию 24 ч; `0` — без срока).
Повтор того же `kind`+`content` в той же сессии — 409 `MEMORY_DUPLICATE`.

### PATCH /api/v1/memory/{id}

Частичное изменение любых полей записи (кроме `id`, `created_at`, `dedup_key`).
Пустой объект — 422. Ручная правка автоматически добавляет источник
`user_edit`/`explicit`.

### DELETE /api/v1/memory/{id}

Физическое удаление записи вместе с источниками и связями. 204; для неизвестного id —
404. Связи из других записей, указывавшие на удалённую, тоже удаляются.

### GET /api/v1/memory/{id}/relations

Список связей записи (в обе стороны).

### POST /api/v1/memory/{id}/relations

Тело: `target_id`, `relation_type` (`about`, `part_of`, `caused_by`, `contradicts`,
`supersedes`, `related_to`), `confidence` (0..1). 201 и связь. Повтор — 409,
связь с собой — 400 `MEMORY_RELATION_INVALID`, неизвестная цель — 404
`MEMORY_TARGET_NOT_FOUND`.

### DELETE /api/v1/memory/relations/{relation_id}

Удаляет одну связь. 204; для неизвестного id — 404.

### Дополнительные Memory endpoints

- `GET /api/v1/memory/core` — активные записи Core Memory.
- `GET /api/v1/memory/prospective` — задачи; `PATCH /api/v1/memory/prospective/{id}?state=...`
  (`pending|active|due|completed|cancelled|expired`).
- `GET /api/v1/memory/diary?limit=...` — записи дневника Airi (новые даты первыми): `id`,
  `entry_date`, `content`, `source_count`, `model`, `created_at`, `updated_at`. Дневник
  обновляется автоматически в `consolidate` через локальную LLM.
- `POST /api/v1/memory/{id}/archive`, `POST /api/v1/memory/{id}/restore` — архив и восстановление.
- `GET /api/v1/memory/suggestions` — предложения Core Memory;
  `POST /api/v1/memory/suggestions/{id}/accept|reject` — решение пользователя (принятие
  создаёт запись `kind=core` с источником `consolidation`).
- `POST /api/v1/memory/consolidations` — поставить консолидацию в фоновую очередь;
  `POST /api/v1/memory/consolidations/run` — выполнить синхронно.
- `GET /api/v1/memory/jobs?status=...`, `GET /api/v1/memory/runs`, `GET /api/v1/memory/audit` —
  детали задач, циклов сна и аудита.
- `GET /api/v1/memory/diagnostics` — реальное состояние индексации: счётчики воспоминаний
  (всего/активные/архивные/кандидаты, пригодные для поиска, с/без embedding, устаревшие,
  FTS-строки и записи без FTS), а также `jobs` с состояниями `queued/running/completed/failed`
  и отдельные `embed_jobs_*: queued/running/completed/failed/indexed/skipped`. Поле
  `jobs.completed` — завершённые задачи всех типов, **не** очередь.
- `POST /api/v1/memory/reindex` — безопасный backfill: ставит задачи `embed_item` только для
  записей без актуального embedding и восстанавливает FTS5; повторный вызов не создаёт
  дубликаты и не пересоздаёт корректные векторы. Ответ: `{queued, fts_rebuilt, items_checked}`.
  Аналогичная проверка выполняется автоматически при старте Backend (в отдельной задаче,
  не блокируя запуск), если включена embedding-модель.
- `GET /api/v1/memory/export` — JSON `{version:1, exported_at, items:[...]}` со всеми
  источниками и связями; `POST /api/v1/memory/import` — импорт с проверкой версии,
  дедупликацией и восстановлением связей; ответ `{imported, duplicates, invalid, relations}`.
- `DELETE /api/v1/memory/all` — полное удаление памяти пользователя.

`GET /api/v1/memory/search` теперь гибридный: FTS5 + embeddings + RRF, при недоступности
embeddings работает только FTS5. Кандидаты — все активные неистёкшие записи, включая факты
из предыдущих сессий; параметр `session_id` сохраняется для совместимости, но не сужает
выборку. Элементы результата содержат `id`, `kind`, `title`, `content`, `importance`,
`confidence`, `sources`, `score`, `details`.

## Настройка Airi: /api/v1/setup

Airi Setup Wizard: статус первоначальной настройки, черновик, предпросмотр и атомарное
применение ответов. Тела запросов проходят строгую Pydantic-валидацию (`schema_version=1`,
`extra="forbid"`, проверка всех идентификаторов по каталогу); неверные значения → 422.
Схема опроса и таблица преобразований — [SETUP_WIZARD.md](SETUP_WIZARD.md).

| Метод и путь | Назначение |
|---|---|
| `GET /api/v1/setup` | `status` (`not_started`/`in_progress`/`completed`/`skipped`), `has_draft`, `draft_step`, `draft`, `applied`, `applied_at`, `catalog` (варианты вопросов и Capability Registry), `suggested_answers` |
| `PATCH /api/v1/setup/draft` | Сохранить черновик `{"answers": {...}, "step": 0..9}`, не применяя его к личности |
| `DELETE /api/v1/setup/draft` | Удалить черновик |
| `POST /api/v1/setup/skip` | Отложить знакомство (`status="skipped"`), черновик и рабочие настройки сохраняются |
| `POST /api/v1/setup/preview` | Предварительный образ Airi без записи в БД: `intro`, `sections`, `changes`, `capabilities`, `limitations`, `warnings` |
| `POST /api/v1/setup` | Атомарно применить ответы в одной транзакции SQLite; ответ `{status, schema_version, applied_at, config_version, idempotent, preview}` |

Повторный запрос с тем же набором ответов возвращает `idempotent: true` без изменений
`config_version`. Применение пишет аудит `persona_history` (`entity="setup"`), не трогает
`learned_adjustment`, историю адаптации, Core Memory и голосовые настройки, а также
публикует `persona.state.updated` и `persona.initiative.updated`.

## Личность: /api/v1/persona

Управление Persona Engine. Все тела запросов проверяются Pydantic. Ошибки используют общие
коды `MEMORY_NOT_FOUND` (404) и `MEMORY_INVALID` (400). Подробности модели —
[PERSONA_ENGINE.md](PERSONA_ENGINE.md).

| Метод и путь | Назначение |
|---|---|
| `GET /api/v1/persona` | Полная конфигурация: `identity`, `traits`, `affect` (`current` + `config`), `initiative`, `adaptation`, `proposals`, `history`, `snapshot`, `config_version`, `identity_warnings`, `context_limits`, `profile` |
| `GET /api/v1/persona/snapshot` | Текущий `PersonaSnapshot` |
| `PATCH /api/v1/persona/identity` | Редактирование Identity (`name`, `self_description`, `role`, `values`, `principles`, `boundaries`, `quirks`, `self_concept`); `name`/`self_description` пишутся в `profile` |
| `GET /api/v1/persona/traits` | 8 черт с `baseline`, `initial_baseline`, `learned_adjustment`, `effective_value`, `locked`, `label`, `description` |
| `PATCH /api/v1/persona/traits/{trait}` | Изменение `baseline` (0..1) и/или `locked` |
| `POST /api/v1/persona/traits/{trait}/reset` | Сброс `learned_adjustment` в 0 |
| `POST /api/v1/persona/traits/{trait}/restore-baseline` | Возврат `baseline` к `initial_baseline` и сброс `learned_adjustment` |
| `GET /api/v1/persona/state` | `{"current": {5 осей, updated_at}, "config": {enabled, decay_rate, transition_limit, min_delta, baseline}}` |
| `POST /api/v1/persona/state/reset` | Ручной сброс состояния к `baseline` |
| `PATCH /api/v1/persona/affect/config` | `enabled`, `decay_rate` (0.01..5), `transition_limit` (0..1), `min_delta` (0..0.2), `baseline` (5 осей) |
| `GET /api/v1/persona/initiative` | Настройки инициативности |
| `PATCH /api/v1/persona/initiative` | `level` (`low`/`balanced`/`high`/`off`), `cooldown_seconds`, `max_per_hour`, `paused`, `categories` (`conversational`, `contextual`, `memory`, `task`) |
| `GET /api/v1/persona/adaptation` | Настройки адаптации |
| `PATCH /api/v1/persona/adaptation/config` | `enabled`, `mode` (`manual`/`auto_small`), `max_change_per_period` (0.01..0.5), `period_days` (1..90) |
| `GET /api/v1/persona/proposals` | Предложения адаптации (последние 100) |
| `POST /api/v1/persona/proposals/{id}/accept` | Принять предложение и применить изменение черты |
| `POST /api/v1/persona/proposals/{id}/reject` | Отклонить предложение |
| `GET /api/v1/persona/history` | История изменений (последние 100) |
| `POST /api/v1/persona/reset-adjustments` | Сброс всех `learned_adjustment`, ответ `{"reset_count": N}` |

Поля `identity_warnings` (список предупреждений о сокращении/пропуске Identity в контексте
LLM) и `context_limits` (`identity_budget_chars`, `identity_item_chars`, `identity_text_chars`)
используются UI для предупреждения пользователя и не являются ошибками запроса.

Контекст чата (`ChatService.generate`) дополнительно содержит system-сообщение
`<initiative_hint>`, если Initiative Policy разрешила инициативу для текущего хода; при
выключенной/приостановленной инициативе, отключённой категории или cooldown/лимите блок
не добавляется. Отдельного REST-эндпоинта для hint нет.

Пример `PATCH /api/v1/persona/traits/warmth`:

```json
{"baseline": 0.85, "locked": true}
```

Пример `PATCH /api/v1/persona/identity`:

```json
{"name": "Айра", "role": "Локальный наставник", "values": ["честность", "забота"]}
```

## WebSocket-события Persona Engine

События публикуются в те же подключённые `/api/v1/ws` в формате `{"type": ..., "payload": ...}`:

| Тип | Когда |
|---|---|
| `persona.state.updated` | Изменение аффекта, Identity, синхронизация из профиля, настройки аффекта/адаптации, сброс состояния |
| `persona.traits.updated` | Правка черты, сброс adjustment/baseline, принятие предложения |
| `persona.proposal.created` | Новое предложение адаптации |
| `persona.proposal.resolved` | Принятие или отклонение предложения |
| `persona.initiative.updated` | Изменение настроек инициативы или разрешённое предложение |
| `persona.identity.updated` | Зарезервирован в списке типов; правка Identity публикует `persona.state.updated` |

## WebSocket-события памяти

Backend публикует события в подключённые WebSocket-соединения:

| Тип | Payload |
|---|---|
| `memory.item.created` | `id`, `kind` |
| `memory.item.updated` | `id`, `kind` (или `task_state`) |
| `memory.item.deleted` | `id` |
| `memory.item.archived` | `id` |
| `memory.prospective.due` | `id`, `state`, `content` |
| `memory.consolidation.started` / `.completed` | `run_id`, статистика |
| `memory.consolidation.failed` | `run_id`, `error` |

Формат тот же, что у событий чата: `{"type": ..., "payload": ...}`.

## WebSocket /api/v1/ws

Все сообщения — JSON. У одной операции (`request_id`) сохраняются все порождённые
события. Длина `content` — от 1 до 4000 символов, `model` — от 1 до 200.

### Входящее сообщение

```json
{
  "type": "chat.send",
  "request_id": "9fea8045-0afe-41cf-b18c-0da45bcd28f0",
  "session_id": "939e70fb-7d74-44c2-9001-2f1d4f2edfba",
  "content": "Привет! Как дела?",
  "model": "qwen3.5:4b",
  "response_mode": "voice",
  "voice_settings": {"speed": 1.0, "volume": 1.0, "profile_id": "standard"}
}
```

`response_mode` по умолчанию `text`; `voice_settings` необязателен и используется только
в голосовом режиме. `profile_id` выбирает Base-профиль Qwen; для Piper он не используется.
Старые клиенты без этих полей работают как раньше.

Системный промпт просит LLM помечать фразы тегами `[expression:...]` (также поддерживаются `[emotion:...]` и `[delivery:...]`). Backend удаляет
теги из `chat.delta` и привязывает эмоцию к соответствующему `voice.segment.started`.
Теги `[expression:neutral]`, `[expression:determined]`, `[expression:sassy]` и `[expression:thoughtful]` нормализуются в эмоцию и манеру произношения; старые `[emotion:...]` также поддерживаются. Неизвестные значения безопасно скрываются и становятся нейтральными. Если тега нет, используется `neutral`. Дополнительный тег `[delivery:thoughtful]` задаёт
манеру произношения (`normal`, `thoughtful`, `hesitant`, `warm`, `excited`, `calm`); без него
манера выводится из эмоции. Оба тега удаляются из видимого текста.

### Исходящие события

Начало генерации (сообщения уже сохранены, ассистент в статусе `pending`):

```json
{
  "type": "chat.started",
  "request_id": "9fea8045-...",
  "payload": {
    "user_message_id": "ebbcf425-...",
    "assistant_message_id": "29ee1863-..."
  }
}
```

Частичный ответ (одно событие на токен/чанк):

```json
{
  "type": "chat.delta",
  "request_id": "9fea8045-...",
  "payload": {"content": "Привет"}
}
```

Завершение:

```json
{
  "type": "chat.completed",
  "request_id": "9fea8045-...",
  "payload": {
    "message_id": "29ee1863-...",
    "content": "Привет! Как дела?"
  }
}
```

Ошибка:

```json
{
  "type": "chat.error",
  "request_id": "9fea8045-...",
  "payload": {
    "code": "OLLAMA_UNAVAILABLE",
    "message": "Не удалось подключиться к Ollama."
  }
}
```

### Коды chat.error

| Код | Причина |
|---|---|
| `INVALID_MESSAGE` | Некорректный JSON или нарушение схемы `chat.send` |
| `MODEL_NOT_FOUND` | Такой модели нет в Ollama |
| `OLLAMA_UNAVAILABLE` | Нет соединения, таймаут или HTTP-ошибка Ollama |
| `SESSION_NOT_FOUND` | Разговор не найден |
| `SESSION_BUSY` | В этой сессии уже идёт генерация |
| `MESSAGE_TOO_LONG` | Сообщение длиннее `MAX_MESSAGE_LENGTH` |
| `INVALID_REQUEST` | Пустое сообщение или не задана модель |
| `GENERATION_FAILED` | Непредвиденная ошибка генерации |

### Правила

- Одна активная генерация на WebSocket-соединение и одна на сессию.
- Все события операции несут один и тот же `request_id`.
- При отключении клиента генерация отменяется; в текстовом режиме ассистент получает статус
  `failed`, в голосовом — `interrupted` с подтверждённым текстом. Сообщение пользователя
  остаётся сохранённым.
- Ошибки провайдера не останавливают backend и не закрывают WebSocket.
- Frontend не отправляет запросы в Ollama, STT или TTS напрямую.

## Голосовое расширение WebSocket

### Frontend → Backend

```json
{"type": "chat.interrupt", "request_id": "9fea8045-..."}
```

```json
{
  "type": "voice.playback.ack",
  "request_id": "9fea8045-...",
  "payload": {"segment_id": "f6ad1f4e-..."}
}
```

ACK отправляется **только после фактического воспроизведения** всех фрагментов сегмента.

### Backend → Frontend

Начало синтеза сегмента:

```json
{
  "type": "voice.segment.started",
  "request_id": "9fea8045-...",
  "payload": {
    "segment_id": "f6ad1f4e-...",
    "text": "Привет!",
    "emotion": "happy",
    "delivery": "excited",
    "filler": false
  }
}
```

`filler=true` обозначает заранее подготовленную невербальную loop-вставку. Она проходит по
той же очереди AudioPlayer и подтверждается обычным `voice.playback.ack`, но исключается из
текста, сохраняемого в истории. Backend отправляет вставку после ACK предыдущей мысли и до
первого аудиофрейма следующей мысли; бинарные фреймы разных сегментов не перемешиваются.
Для loop-вставки `voice.segment.end` приходит, когда готова следующая фраза, и клиент
плавно останавливает петлю.

После полной генерации фразы Backend отправляет один аудиосегмент. Внутренние чанки TTS
собираются в память, поэтому паузы между их генерацией не превращаются в паузы внутри
воспроизводимой фразы. Филлеры используют тот же формат.

Метаданные перед бинарным блоком:

```json
{
  "type": "voice.audio_segment",
  "request_id": "9fea8045-...",
  "payload": {
    "segment_id": "f6ad1f4e-...",
    "sample_format": "pcm_s16le",
    "sample_rate": 24000,
    "channels": 1,
    "byte_length": 96000,
    "loop": false,
    "fade_in_ms": 0,
    "fade_out_ms": 0,
    "volume": 1.0
  }
}
```

Сразу за событием следует **один бинарный WebSocket-фрейм** со всей фразой в PCM16
little-endian. Отправка metadata + binary выполняется атомарно под одним writer-lock,
чтобы фрейм одного сегмента не мог быть сопоставлен с метаданными другого. Для обычных
фраз `loop=false`, `fade_*=0`, `volume=1.0`; для технических вставок backend передаёт
`loop=true`, настроенные fade и пониженную громкость.

Завершение передачи сегмента:

```json
{
  "type": "voice.segment.end",
  "request_id": "9fea8045-...",
  "payload": {"segment_id": "f6ad1f4e-...", "chunk_count": 1}
}
```

`chat.completed` означает только окончание генерации LLM, но не окончание воспроизведения.
Он отправляется независимо от ACK и может прийти раньше `voice.segment.started`/`audio`
для поздних сегментов; клиент должен продолжать обрабатывать voice-события до
`voice.playback.finished` (в голосовом режиме frontend не завершает ход по `chat.completed`).
Инфраструктурная ошибка TTS после этого приходит как `chat.error` с тем же `request_id`.
Когда все сегменты подтверждены ACK-ами, backend отправляет:

```json
{
  "type": "voice.playback.finished",
  "request_id": "9fea8045-...",
  "payload": {
    "message_id": "29ee1863-...",
    "spoken_text": "Привет! Как дела?",
    "status": "completed",
    "failed_segments": 0
  }
}
```

`failed_segments` показывает, сколько сегментов было пропущено из-за ошибки синтеза.

При ручном прерывании:

```json
{
  "type": "chat.interrupted",
  "request_id": "9fea8045-...",
  "payload": {
    "message_id": "29ee1863-...",
    "spoken_text": "Привет!",
    "status": "interrupted"
  }
}
```

`spoken_text` содержит только полностью произнесённые и подтверждённые предложения;
именно он сохраняется в SQLite. Команда `chat.interrupt` идемпотентна.

Если TTS не настроен, backend отправляет `voice.unavailable` с кодом `TTS_NOT_CONFIGURED`
и продолжает обычный текстовый ответ. WebSocket остаётся открытым.
