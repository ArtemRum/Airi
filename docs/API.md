# API Airi v1 (текст + голос)

Base URL backend: `http://127.0.0.1:8000`. Префикс всех endpoints — `/api/v1`.
Frontend в dev-режиме обращается к тому же префиксу на `127.0.0.1:5173`
(Vite-прокси). CORS разрешает только локальные origins из `CORS_ORIGINS`.

## Форматы ошибок REST

Ошибки возвращаются как `{"detail": {"code": "...", "message": "..."}}`.
Основные коды: `OLLAMA_UNAVAILABLE` (503), `MODEL_NOT_FOUND` (404),
`LLM_ERROR` (502), `SESSION_NOT_FOUND` (404).
Недоступность Ollama не мешает запуску backend: `GET /health` всегда отвечает 200,
но сообщает `ollama.available: false`.

## REST endpoints

### GET /api/v1/health

Статус приложения и отдельно — доступность Ollama.

```json
{
  "status": "ok",
  "app": "companion",
  "ollama": {
    "available": true,
    "base_url": "http://127.0.0.1:11434"
  }
}
```

Проверка Ollama выполняется с коротким таймаутом (`HEALTH_CHECK_TIMEOUT`).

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

`role`: `user` | `assistant`; `status`: `pending` | `completed` | `failed`.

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
`{"text": "Привет!", "speed": 1.0, "volume": 1.0}`. Ответ — `audio/wav`.

### POST /api/v1/voice/design/preview

Создаёт временный VoiceDesign-образец и возвращает WAV. Тело:

```json
{
  "text": "Привет! Меня зовут Айри.",
  "instruct": "Молодой женский голос, мягкий, ясный и дружелюбный."
}
```

Образец не сохраняется автоматически: пользователь должен прослушать его и подтвердить.

### POST /api/v1/voice/profiles

Создаёт новый постоянный Base-профиль из одобренного VoiceDesign WAV. Multipart-поля:
`name`, `description`, `reference_text`, `file` (mono PCM16 WAV, 24000 Hz, 2–20 секунд).
Ответ `201` содержит созданный `id` и имя. ID назначается сервером; существующие профили
не перезаписываются.

### GET /api/v1/voice/profiles

Возвращает доступные Base-профили и ID профиля по умолчанию.

### GET /api/v1/voice/metrics

Диагностика Speech Behavior:

```json
{
  "enabled": true,
  "counters": {
    "responses": 1,
    "segments": 3,
    "failed_segments": 0,
    "fillers_played": 1,
    "tts_waits": 1,
    "interruptions": 0,
    "queue_errors": 0
  },
  "last": {
    "first_text_segment_s": 0.02,
    "segments": [{"segment_id": "...", "synthesize_start": 0.02, "audio_ready": 0.3}],
    "total_s": 2.1
  },
  "fillers": {"thinking": 2, "hesitation": 2}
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
    "available": false,
    "provider": "piper",
    "model": null,
    "detail": "TTS_MODEL_PATH не задан."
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
  "response_mode": "text",
  "voice_settings": {"speed": 1.0, "volume": 1.0}
}
```

`response_mode` по умолчанию `text`; `voice_settings` необязателен и используется только
в голосовом режиме. Старые клиенты без этих полей работают как раньше.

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

`filler=true` обозначает заранее подготовленную голосовую вставку. Она проходит по той же
очереди AudioPlayer и подтверждается обычным `voice.playback.ack`, но исключается из текста,
сохраняемого в истории. Backend отправляет вставку после ACK предыдущей мысли и до первого
аудиофрейма следующей мысли; бинарные фреймы разных сегментов не перемешиваются.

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
    "byte_length": 96000
  }
}
```

Сразу за событием следует **один бинарный WebSocket-фрейм** со всей фразой в PCM16
little-endian. Отправка metadata + binary выполняется атомарно под одним writer-lock,
чтобы фрейм одного сегмента не мог быть сопоставлен с метаданными другого.

Завершение передачи сегмента:

```json
{
  "type": "voice.segment.end",
  "request_id": "9fea8045-...",
  "payload": {"segment_id": "f6ad1f4e-...", "chunk_count": 1}
}
```

`chat.completed` означает только окончание генерации LLM, но не окончание воспроизведения.
Когда все сегменты подтверждены ACK-ами, backend отправляет:

```json
{
  "type": "voice.playback.finished",
  "request_id": "9fea8045-...",
  "payload": {
    "message_id": "29ee1863-...",
    "spoken_text": "Привет! Как дела?",
    "status": "completed"
  }
}
```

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
