# Airi — AI Companion ( фундамент )

Локальное desktop-ориентированное приложение для общения с языковой моделью через Ollama.
Эта версия — **только фундамент**: текстовый чат, потоковые ответы, несколько разговоров
и долговременное хранение истории в SQLite. Голос, аватар, память и навыки пока не реализованы
(см. [ROADMAP.md](docs/ROADMAP.md)).

## Возможности текущей версии

- Запуск локально на Linux, привязка backend только к `127.0.0.1`.
- Получение списка моделей Ollama через `GET /api/tags`.
- Выбор модели в интерфейсе.
- Текстовый чат: сообщения уходят в backend, ответ приходит потоково через WebSocket.
- Несколько разговоров: создание, переключение, удаление.
- История сохраняется в SQLite и восстанавливается после перезапуска.
- Статусы сообщений `pending` / `completed` / `failed`; ошибки генерации не теряют сообщение
  пользователя и не оставляют «висящий» pending.
- Приложение запускается и работает даже если Ollama недоступна (интерфейс показывает причину).
- Автоматическое переподключение WebSocket после временного разрыва.

## Требования

- Python **3.12+** и [uv](https://docs.astral.sh/uv/)
- Node.js **20+** и npm (проверено с Node 22 / npm 10)
- Локальный [Ollama](https://ollama.com/) **0.40+** с хотя бы одной установленной моделью
- Linux (в будущем планируется Windows; пути обрабатываются через `pathlib`)

## Установка зависимостей

```bash
cd backend
uv sync

cd ../frontend
npm install
```

Отдельно можно выполнить `make setup` из корня проекта.

## Проверка Ollama и выбор модели

```bash
ollama list                                   # установленные модели
curl http://127.0.0.1:11434/api/tags          # то же через HTTP API
ollama serve                                  # если сервер ещё не запущен
```

Если модель ещё не скачана, сделайте это вручную, например:

```bash
ollama pull qwen3.5:4b
```

Автоматическая загрузка больших моделей **не выполняется**.

Настройки задаются в `backend/.env` (шаблон — [`.env.example`](.env.example)). Минимально
достаточно стандартных значений. Reasoning-модели (например `qwen3.5:4b`) по умолчанию
«думают» очень долго до первого токена, поэтому в конфиге по умолчанию
`OLLAMA_THINK=false`. Если нужна цепочка рассуждений — выставьте `OLLAMA_THINK=true`
и увеличьте `OLLAMA_TIMEOUT`.

## Запуск

Backend (из каталога `backend`):

```bash
cd backend
uv run uvicorn companion.main:app --app-dir src --reload --host 127.0.0.1 --port 8000
```

Frontend (из каталога `frontend`):

```bash
cd frontend
npm run dev -- --host 127.0.0.1
```

Откройте <http://127.0.0.1:5173>. Vite проксирует `/api` (включая WebSocket) на
`http://127.0.0.1:8000`, поэтому браузер не обращается к Ollama напрямую.

Обе команды сразу: `make dev` или `bash scripts/dev.sh`.
Остальные цели: `make backend`, `make frontend`, `make test`, `make lint`, `make build`.

## Проверки и тесты

Backend:

```bash
cd backend
uv run ruff check src tests          # lint
uv run pytest -q                     # 21 тест, не требует Ollama и скачанных моделей
```

Frontend:

```bash
cd frontend
npm run typecheck                    # TypeScript
npm test                             # Vitest + Testing Library
npm run build                        # production-сборка
```

Из корня: `make lint`, `make test`, `make build`.

Интеграционная проверка с **реальной** Ollama (требует запущенный backend и модель):

```bash
cd backend
uv run python ../scripts/integration_check.py --model qwen3.5:4b
# после перезапуска backend — проверка восстановления истории:
uv run python ../scripts/integration_check.py --session <SESSION_ID> --verify-only
```

## Куда сохраняются данные

По умолчанию — `backend/data/companion.db` (создаётся автоматически при первом запуске).
Каталог `backend/data/`, `.env` и пользовательские БД исключены из Git.
Схема создаётся через `metadata.create_all` — миграции (Alembic) пока не нужны.

## Типичные проблемы

| Симптом | Причина | Что делать |
|---|---|---|
| Баннер «Ollama недоступна» | Сервер Ollama не запущен | `ollama serve`, затем кнопка «Проверить снова» |
| Интерфейс пишет «Нет моделей» | Модели не установлены | `ollama list`, при необходимости `ollama pull <model>` |
| Ответ не появляется десятки секунд | Reasoning-модель генерирует thinking | Оставьте `OLLAMA_THINK=false` |
| `No module named 'companion'` | Запуск не из каталога `backend` без `--app-dir src` | Используйте команду из раздела «Запуск» |
| WebSocket не подключается | Backend не поднят или занят порт 8000 | Проверьте `curl http://127.0.0.1:8000/api/v1/health` |
| Порт 5173 занят | Другой dev-сервер | `npm run dev -- --host 127.0.0.1 --port 5174` (измените `CORS_ORIGINS`) |

## Документация

- [AGENTS.md](AGENTS.md) — постоянные инструкции для OpenCode
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — устройство приложения и потоки данных
- [API.md](docs/API.md) — REST endpoints и WebSocket-события
- [ROADMAP.md](docs/ROADMAP.md) — план дальнейшей разработки

## Структура и отступления от рекомендуемой схемы

Корень проекта — сам каталог `Airi`, а не вложенный `ai-companion/`: каталог уже является
проектом, лишний уровень вложенности ничего не давал. Добавлены `api/deps.py`
(общие зависимости FastAPI), `scripts/dev.sh` (одна команда запуска), integration-скрипт
и frontend-тесты. Всё это описано в [ARCHITECTURE.md](docs/ARCHITECTURE.md).
