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
- **Личность Airi**: имя, характер, предпочтения и описание голоса хранятся в SQLite; мастер первого запуска и редактирование в Settings.
- **Эмоции речи**: LLM помечает фразы невидимыми тегами, TTS получает инструкцию с эмоцией.
- **Qwen3-TTS GGUF/Vulkan** через нативный `qwentts.cpp` runtime и HTTP chunked PCM16; Piper доступен как отдельный альтернативный провайдер.
- **Speech Behavior**: естественные паузы, манера произношения и голосовые вставки («м-м-м», «э-э») между мыслями; включается через `SPEECH_BEHAVIOR_ENABLED=true`.
- Ручное прерывание: в сохранённый текст попадают только полностью воспроизведённые предложения.
- Несколько разговоров, история сохраняется в SQLite и восстанавливается после перезапуска.
- Статусы сообщений: `pending`, `completed`, `failed`, `interrupted`.
- Приложение работает без Ollama, без STT и без TTS: текстовый режим остаётся доступным.

## Требования

- Python **3.12+** и [uv](https://docs.astral.sh/uv/)
- Node.js **20+** и npm
- Локальный [Ollama](https://ollama.com/) с установленной моделью
- Для STT: **sherpa-onnx** + русская модель (установка вручную, см. [docs/VOICE_ENGINE.md](docs/VOICE_ENGINE.md)).
- Для основного TTS: уже настроенные GGUF-модели Qwen3-TTS, `qwentts.cpp`, Vulkan `.so` и Python 3.12 окружение `.venv-ggml-opt` в `tts-runtime/` (см. [docs/QWEN_TTS.md](docs/QWEN_TTS.md)).
- Для альтернативного TTS: **piper-tts** + голосовая модель Piper.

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

## Первый запуск

Если профиль ещё не настроен, приложение откроет мастер знакомства: имя, характер,
предпочтения и описание голоса. Кнопка «Пропустить» сохраняет значения по умолчанию,
мастер больше не появляется. Повторно его можно открыть через «Настройки → Личность →
Пройти настройку заново». Профиль хранится в SQLite и применяется к системному контексту
всех новых диалогов.

## Голосовой режим

1. Установите STT extras и скачайте русскую модель Sherpa вручную — инструкция в [docs/VOICE_ENGINE.md](docs/VOICE_ENGINE.md).
2. Настройте `STT_MODEL_DIR` и `VOICE_ENABLED=true` в `backend/.env`.
3. Запустите нативный Qwen GGUF/Vulkan service из существующего `.venv-ggml-opt` — точная команда и переменные окружения находятся в [docs/QWEN_TTS.md](docs/QWEN_TTS.md). Не запускайте старый `qwen_tts_service.py` для этого провайдера.
4. В `backend/.env` укажите `TTS_PROVIDER=qwen3_tts` и `QWEN_TTS_SERVICE_URL=http://127.0.0.1:8765`.
5. Запустите backend и проверьте `curl http://127.0.0.1:8000/api/v1/voice/status`.
6. В интерфейсе включите голосовой режим. Первое нажатие микрофона начинает запись, второе — распознаёт и отправляет. Кнопка **Stop** прерывает генерацию и воспроизведение; в историю попадёт только произнесённая часть.

Вместо Qwen можно выбрать Piper через `TTS_PROVIDER=piper` и задать `TTS_MODEL_PATH`. Это отдельный провайдер, а не гарантированный автоматический fallback при ошибке Qwen.

Speech Behavior включён по умолчанию. Каталог текстовых фраз хранится в `backend/src/companion/voice/speech/filler_phrases.txt`; отсутствующие WAV-вставки автоматически создаются по одной в фоне после периода бездействия и при достаточном запасе CPU/RAM/GPU. Файлы раздельны для каждого Base-профиля в `backend/data/models/voice/fillers/<profile_id>/`. Наличие готовых вставок можно проверить через `/api/v1/voice/metrics` (поле `fillers`). Скрипт `tts-runtime/generate_fillers.py` по-прежнему позволяет вручную подготовить выбранный профиль.

Если TTS не настроен, интерфейс показывает понятную причину, а текстовый диалог продолжает
работать. Микрофон включается только по действию пользователя; записи не сохраняются на диск.

## Проверки и тесты

```bash
cd backend
uv run ruff check src tests
uv run pytest -q                         # автоматические тесты без загрузки LLM/TTS-моделей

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
- [QWEN_TTS.md](docs/QWEN_TTS.md) — нативный GGUF/Vulkan runtime Qwen3-TTS и потоковый HTTP-мост
- [SPEECH_BEHAVIOR.md](docs/SPEECH_BEHAVIOR.md) — паузы, вставки, метрики, включение
- [API.md](docs/API.md) — REST и WebSocket, включая бинарные аудиофреймы
- [ROADMAP.md](docs/ROADMAP.md) — план разработки
