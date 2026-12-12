# AGENTS.md — постоянные инструкции для OpenCode

Проект: **Airi**, локальный AI Companion. Текущий этап — фундамент и текстовый чат.

## Архитектура

- Простой модульный монолит, без микросервисов и без инфраструктуры «на вырост».
- Backend: FastAPI + async SQLAlchemy 2 + aiosqlite, слой репозиториев отделён от HTTP.
- Frontend: React + TypeScript + Vite + Tailwind CSS, состояние — Zustand.
- Единственный провайдер LLM — локальный Ollama за интерфейсом `LLMProvider`.
- Голос — это интерфейс к тому же `ChatService`, а не отдельный чат-бот:
  STT → `chat.send` → LLM → SentenceBuffer → TTS → WebSocket → AudioPlayer.
- STT и TTS скрыты за `STTProvider` / `TTSProvider`; реализации загружают модели один раз
  на процесс, inference выполняется вне event loop.
- История голосового ответа содержит только подтверждённые ACK-ом предложения.
- Обмен событиями чата и аудио — WebSocket `/api/v1/ws`; REST используется для health,
  моделей, управления разговорами, `/voice/status` и `/voice/transcribe`.
- Источник истины для истории — SQLite. Backend не доверяет клиенту при сохранении сообщений.

## Структура каталогов

```text
Airi/
├── backend/
│   ├── pyproject.toml
│   ├── src/companion/
│   │   ├── main.py              # фабрика приложения и lifespan
│   │   ├── core/config.py       # Pydantic Settings
│   │   ├── api/                 # routes.py, websocket.py, deps.py
│   │   ├── db/                  # base.py, models.py, session.py, repositories.py
│   │   ├── llm/                 # protocol.py, ollama.py
│   │   ├── schemas/             # chat.py, events.py
│   │   ├── services/chat.py     # оркестрация генерации
│   │   └── voice/               # config.py, manager.py, providers/, services/, audio/
│   └── tests/
├── frontend/
│   ├── src/{api,components,stores,types,test}/
│   ├── src/voice/{audio,components,hooks,types}/
│   ├── vite.config.ts           # прокси /api -> backend, включая WS
│   └── package.json
├── docs/{ARCHITECTURE,ROADMAP,API,VOICE_ENGINE}.md
├── scripts/{dev.sh,integration_check.py,voice_integration_check.py}
└── Makefile
```

Корень проекта — каталог `Airi` (без вложенного `ai-companion/`).

## Соглашения по коду

- Python 3.12+, синхронные HTTP-хендлеры не используются; все внешние вызовы — `async`.
- Никаких хардкодов адресов, промптов или путей к БД — только `Settings`.
- HTTP-обработчики не трогают SQLAlchemy напрямую: только репозитории/сервисы.
- `ChatService` зависит от `LLMProvider`, а не от `OllamaProvider`.
- Pydantic-схемы validate входящие и исходящие сообщения; `request_id` сквозной для событий.
- Ограничение длины сообщения: 4000 символов (`MAX_MESSAGE_LENGTH`).
- Ответ генерируется с `stream: true`; сохраняются все сообщения, включая failed.
- Frontend не обращается к Ollama, STT или TTS напрямую — только к backend через `/api`.
- Голосовые runtime — локальная группа `voice` в `default-groups` + опциональные extras;
  при отсутствии моделей текстовый режим обязан работать.
- Не добавлять заглушки для будущих подсистем (аватар, память, навыки, планировщик и т.д.).
- Не усложнять без необходимости: никаких роутеров провайдеров, Alembic, микросервисов
  и абстракций «на всякий случай».

## Команды запуска

```bash
cd backend && uv sync   # dev + локальная группа voice (голосовые runtime)
cd backend && uv run uvicorn companion.main:app --app-dir src --reload --host 127.0.0.1 --port 8000
cd frontend && npm install
cd frontend && npm run dev -- --host 127.0.0.1
```

Или `make dev` / `bash scripts/dev.sh` из корня.

## Команды проверки

```bash
cd backend && uv run ruff check src tests
cd backend && uv run pytest -q
cd frontend && npm run typecheck
cd frontend && npm test
cd frontend && npm run build
```

Из корня: `make lint`, `make test`, `make build`.
Интеграция: `cd backend && uv run python ../scripts/integration_check.py`,
`PYTHONPATH=src uv run python ../scripts/voice_integration_check.py` (реальная LLM + тестовый TTS)
и `uv run python ../scripts/voice_real_check.py` (реальные STT/TTS при наличии моделей).

## Правила работы с голосовыми моделями

- Модели Sherpa/Piper скачиваются **вручную**, не автоматически и не попадают в Git.
- Каталог `backend/data/models/voice/` и файл `.env` игнорируются Git.
- Одна модель STT загружается один раз при старте (`STT_MODEL_DIR`), одна модель TTS —
  через `TTS_MODEL_PATH`; повторной загрузки на запрос быть не должно.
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
