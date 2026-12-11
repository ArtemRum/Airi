# AGENTS.md — постоянные инструкции для OpenCode

Проект: **Airi**, локальный AI Companion. Текущий этап — фундамент и текстовый чат.

## Архитектура

- Простой модульный монолит, без микросервисов и без инфраструктуры «на вырост».
- Backend: FastAPI + async SQLAlchemy 2 + aiosqlite, слой репозиториев отделён от HTTP.
- Frontend: React + TypeScript + Vite + Tailwind CSS, состояние — Zustand.
- Единственный провайдер LLM — локальный Ollama за интерфейсом `LLMProvider`.
- Обмен событиями чата — WebSocket `/api/v1/ws`; REST используется для health, моделей
  и управления разговорами.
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
│   │   └── services/chat.py     # оркестрация генерации
│   └── tests/
├── frontend/
│   ├── src/{api,components,stores,types,test}/
│   ├── vite.config.ts           # прокси /api -> backend, включая WS
│   └── package.json
├── docs/{ARCHITECTURE,ROADMAP,API}.md
├── scripts/{dev.sh,integration_check.py}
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
- Frontend не обращается к Ollama напрямую — только к backend через `/api`.
- Не добавлять заглушки для будущих подсистем (STT, TTS, аватар, память, навыки и т.д.).
- Не усложнять без необходимости: никаких роутеров провайдеров, Alembic, микросервисов
  и абстракций «на всякий случай».

## Команды запуска

```bash
cd backend && uv sync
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

## Правила работы с репозиторием

- Не выполнять push и не создавать удалённый репозиторий без явной просьбы.
- Не скачивать большие языковые модели автоматически.
- Не менять системную конфигурацию компьютера и не ставить системные пакеты без согласования.
- Не хранить `.env`, БД и пользовательские данные в Git.
- При изменении архитектуры **обязательно** обновлять `README.md`, `AGENTS.md`,
  `docs/ARCHITECTURE.md`, `docs/API.md` и при необходимости `docs/ROADMAP.md`.
- Не заявлять, что тест пройден, если он не был фактически запущен.
