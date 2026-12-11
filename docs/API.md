# API Airi v1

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
  "model": "qwen3.5:4b"
}
```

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
- При отключении клиента генерация отменяется; ассистент получает статус `failed`,
  пользовательское сообщение остаётся сохранённым.
- Ошибки провайдера не останавливают backend и не закрывают WebSocket.
- Frontend не отправляет запросы в Ollama напрямую.
