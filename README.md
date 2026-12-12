# Airi — AI Companion (Prototype 0.2, Voice Engine)

Локальное приложение для общения с языковой моделью через Ollama. Текстовый чат и голосовой
интерфейс используют один и тот же `ChatService`, одну историю в SQLite и один WebSocket.
Аватар, долговременная память и автономные действия пока не реализованы
(см. [ROADMAP.md](docs/ROADMAP.md)).

## Возможности текущей версии

- Запуск локально на Linux, backend слушает только `127.0.0.1`.
- Список моделей Ollama и выбор модели в интерфейсе.
- Текстовый чат с потоковым выводом ответа.
- **Голосовой Push-to-Talk**: кнопка микрофона → запись → локальный STT → тот же ChatService.
- **Потоковый TTS**: ответ разбивается на предложения и озвучивается по мере генерации,
  не дожидаясь окончания LLM.
- WebSocket-протокол с метаданными аудио, бинарными PCM16-фреймами и ACK после фактического
  воспроизведения.
- Ручное прерывание: в сохранённый текст попадают только полностью воспроизведённые предложения.
- Несколько разговоров, история сохраняется в SQLite и восстанавливается после перезапуска.
- Статусы сообщений: `pending`, `completed`, `failed`, `interrupted`.
- Приложение работает без Ollama, без STT и без TTS: текстовый режим остаётся доступным.

## Требования

- Python **3.12+** и [uv](https://docs.astral.sh/uv/)
- Node.js **20+** и npm
- Локальный [Ollama](https://ollama.com/) с установленной моделью
- Для голоса: **sherpa-onnx** + русская STT-модель и **piper-tts** + русская голосовая модель
  (устанавливаются вручную; см. [docs/VOICE_ENGINE.md](docs/VOICE_ENGINE.md))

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
В `project.optional-dependencies` они остаются для явной установки extras.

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
Одной командой: `make dev` или `bash scripts/dev.sh`.

## Голосовой режим

1. Установите голосовые extras и модели (инструкция — [docs/VOICE_ENGINE.md](docs/VOICE_ENGINE.md)).
2. Задайте `STT_MODEL_DIR` и `TTS_MODEL_PATH` в `backend/.env`.
3. Перезапустите backend и проверьте реальные статусы:
   `curl http://127.0.0.1:8000/api/v1/voice/status`.
4. В интерфейсе откройте «Голосовые настройки» → режим ответа «Голос» (или просто нажмите
   кнопку микрофона). Первое нажатие начинает запись, второе — распознаёт и отправляет.
5. Ответ появится текстом и начнёт озвучиваться по предложениям. Кнопка **Stop** прерывает
   и генерацию, и воспроизведение; в историю попадёт только произнесённая часть.

Если TTS не настроен, интерфейс показывает понятную причину, а текстовый диалог продолжает
работать. Микрофон включается только по действию пользователя; записи не сохраняются на диск.

## Проверки и тесты

```bash
cd backend
uv run ruff check src tests
uv run pytest -q                         # 53 теста, не требуют моделей и микрофона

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

`backend/data/companion.db` создаётся автоматически. Голосовые модели лежат в
`backend/data/models/voice/` и **не** попадают в Git. `.env`, БД и записи исключены из Git.

## Типичные проблемы

| Симптом | Причина | Что делать |
|---|---|---|
| «Ollama недоступна» | Сервер не запущен | `ollama serve`, затем «Проверить снова» |
| «TTS недоступен» | Не задан `TTS_MODEL_PATH` | Скачайте модель вручную и укажите путь |
| STT не распознаёт | Не та модель или sample rate | Проверьте `STT_MODEL_DIR` и WAV 16 kHz |
| Микрофон не включается | Нет разрешения в браузере | Разрешите доступ для `127.0.0.1:5173` |
| `No module named 'companion'` | Неверный каталог запуска | Используйте `--app-dir src` из `backend` |
| Голосовые пакеты исчезли | Старый `uv.lock`/окружение до правки | `uv sync` (группа `voice` в `default-groups`) |

## Документация

- [AGENTS.md](AGENTS.md) — инструкции для OpenCode
- [ARCHITECTURE.md](docs/ARCHITECTURE.md) — архитектура и потоки данных
- [VOICE_ENGINE.md](docs/VOICE_ENGINE.md) — установка моделей, лицензии, проверки
- [API.md](docs/API.md) — REST и WebSocket, включая бинарные аудиофреймы
- [ROADMAP.md](docs/ROADMAP.md) — план разработки
