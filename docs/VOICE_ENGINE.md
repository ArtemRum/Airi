# Voice Engine — установка и проверка

Версия: Prototype 0.2.x. Голосовой интерфейс использует существующий `ChatService`:
STT превращает речь в обычное сообщение, LLM отвечает как обычно, TTS озвучивает готовые
предложения. Отдельной истории для голоса нет.

## 1. Установка опциональных зависимостей

```bash
cd backend
uv sync                                      # достаточно: группа voice в default-groups
uv sync --extra voice-stt --extra voice-tts   # то же явными extras
```

Голосовые runtime перечислены и в локальной группе `voice` (`default-groups = ["dev", "voice"]`),
и в extras. Поэтому обычный `uv sync` больше не удаляет их. Без моделей приложение всё равно
запускается и работает в текстовом режиме.

Проверка установленных runtime:

```bash
uv run python -c "import sherpa_onnx, piper_tts; print('ok')"
```

## 2. STT-модель (sherpa-onnx)

Рекомендуемый стартовый кандидат: **`sherpa-onnx-small-zipformer-ru-2024-09-18`**
(INT8 encoder/joiner). Источник — официальные релизы sherpa-onnx и модель
`alphacep/vosk-model-small-ru` (Apache-2.0).

Скачивание и распаковка выполняются **вручную**, автоматически приложением не делается:

```bash
mkdir -p backend/data/models/voice
cd backend/data/models/voice
wget https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/sherpa-onnx-small-zipformer-ru-2024-09-18.tar.bz2
tar xvf sherpa-onnx-small-zipformer-ru-2024-09-18.tar.bz2
rm sherpa-onnx-small-zipformer-ru-2024-09-18.tar.bz2
cd ../../../..
```

Ожидаемые файлы в `STT_MODEL_DIR`: `tokens.txt`, `encoder.int8.onnx` (или `encoder.onnx`),
`decoder.int8.onnx` (или `decoder.onnx`), `joiner.int8.onnx` (или `joiner.onnx`).
Модель загружается один раз при старте backend.

`STT_LANGUAGE=ru`, `STT_NUM_THREADS=2`. Модель принимает PCM16 mono; frontend кодирует
WAV 16 kHz. Если браузер отдаёт другую частоту, выполняется реальный ресэмплинг
(линейная интерполяция), а не подмена поля sample rate.

Альтернатива, если качества Small недостаточно: `sherpa-onnx-zipformer-ru-2024-09-18`
(больше и точнее) или `faster-whisper`. Не подключайте второй движок без необходимости.

## 3. TTS: Qwen3-TTS (основной) и Piper (альтернатива)

Основной провайдер по умолчанию — `TTS_PROVIDER=qwen3_tts`. Он не входит в Python-пакеты
backend: нативный runtime `qwentts.cpp` с GGUF-моделями и Base-профилями запускается
отдельным процессом в `tts-runtime/.venv-ggml-opt`. Настройка моделей, Vulkan-библиотеки,
создание профилей голоса и команды запуска описаны в [QWEN_TTS.md](QWEN_TTS.md). Модели
Qwen скачиваются вручную и не попадают в Git.

Piper остаётся отдельным альтернативным провайдером (`TTS_PROVIDER=piper`), а не
автоматическим fallback при ошибке Qwen.

Runtime `piper-tts` — **GPL-3.0-or-later**. Голосовые модели лицензируются отдельно.

Рекомендуемый русский голос: **`ru_RU-dmitri-medium`**:

- датасет `OHF-Voice/voice-datasets` — **CC0**;
- базовая модель `en_US-hifi_tts_92-medium` (Cori Samuel, Hi-Fi TTS reader 92) — **CC BY 4.0**
  (требуется атрибуция при распространении).

Скачивание вручную:

```bash
mkdir -p backend/data/models/voice
cd backend/data/models/voice
wget https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx
wget https://huggingface.co/rhasspy/piper-voices/resolve/main/ru/ru_RU/dmitri/medium/ru_RU-dmitri-medium.onnx.json
cd ../../../..
```

В `backend/.env`:

```env
TTS_MODEL_PATH=./data/models/voice/ru_RU-dmitri-medium.onnx
```

Piper сам читает соседний `.onnx.json`, загружает модель один раз и отдаёт аудио
через `PiperVoice.synthesize()`. Реальный sample rate берётся из чанка (у dmitri — 22050 Hz),
в метаданных WebSocket передаётся именно он.

Альтернатива `ru_RU-irina-medium`: датасет из RHVoice с **неизвестной** лицензией, база
та же CC BY 4.0 — перед использованием проверьте `MODEL_CARD`.

## 4. Настройка окружения

Шаблон — `.env.example` в корне проекта. Минимальные голосовые параметры:

```env
VOICE_ENABLED=true
STT_PROVIDER=sherpa_onnx
STT_MODEL_DIR=./data/models/voice/stt
STT_LANGUAGE=ru
STT_NUM_THREADS=2
TTS_PROVIDER=qwen3_tts
QWEN_TTS_SERVICE_URL=http://127.0.0.1:8765
QWEN_TTS_MODEL_DIR=./data/models/voice/qwen3-tts-gguf
QWEN_TTS_LANGUAGE=Russian
TTS_SPEED=1.0
TTS_VOLUME=1.0
VOICE_MAX_RECORDING_SECONDS=60
VOICE_MAX_UPLOAD_MB=10
```

Для Piper вместо блока Qwen задаются `TTS_PROVIDER=piper` и
`TTS_MODEL_PATH=./data/models/voice/ru_RU-dmitri-medium.onnx`. Speech Behavior (`SPEECH_*`),
естественные заминки (`VOICE_NATURAL_DISFLUENCIES_ENABLED`) и фоновая подготовка вставок
(`SPEECH_FILLER_PREGEN_*`) описаны в [SPEECH_BEHAVIOR.md](SPEECH_BEHAVIOR.md).

Пути относительны каталога `backend`. После изменения `.env` backend нужно перезапустить.
Модели и `.env` не добавляйте в Git.

## 5. Проверка микрофона и статусов

```bash
curl http://127.0.0.1:8000/api/v1/voice/status
```

В ответе `stt.available` и `tts.available` отражают реальную загрузку моделей,
`detail` объясняет причину недоступности. Браузер запрашивает доступ только при первом
нажатии кнопки микрофона. Проверить разрешение можно в адресной строке Chrome:
`chrome://settings/content/microphone` → `http://127.0.0.1:5173`.

Проверка STT без браузера (нужен любой WAV PCM16 mono с русской речью):

```bash
curl -F "file=@test.wav" http://127.0.0.1:8000/api/v1/voice/transcribe
```

## 6. Проверка голосового диалога

1. Запустите backend и frontend.
2. Убедитесь, что `voice/status` показывает `stt.available: true` и `tts.available: true`.
3. Нажмите «Голос» → произнесите короткую фразу → нажмите «Завершить».
4. Убедитесь, что распознанный текст появился в чате и ушёл в LLM.
5. Первое предложение должно озвучиться до окончания генерации ответа.
6. Нажмите Stop во время ответа: воспроизведение должно прекратиться, а в истории
   останется только произнесённая часть со статусом `interrupted`.

Проверка протокола без моделей (реальная Ollama + тестовый TTS внутри скрипта):

```bash
cd backend
PYTHONPATH=src uv run python ../scripts/voice_integration_check.py
```

Проверка с реальными моделями (backend уже запущен с `.env`):

```bash
cd backend
uv run python ../scripts/voice_real_check.py
```

В текущем окружении модели лежат в `backend/data/models/voice/`: `stt/` (small Zipformer RU),
GGUF-модели Qwen3-TTS в `qwen3-tts-gguf/` и профили в `profiles/`. Файл `backend/.env`
создан локально и не попадает в Git.

## 7. Диагностика задержек

Жёстких нормативов по времени нет: задержка зависит от CPU/GPU, модели Ollama, длины фразы
и выбранного TTS-профиля. Вместо фиксированных таблиц смотрите реальные метрики запущенного
backend:

```bash
curl -fsS http://127.0.0.1:8000/api/v1/voice/metrics | python -m json.tool
```

Поля `counters` и `last` показывают тайминги синтеза сегментов (`synthesize_start`,
`audio_ready`, `sent`), `tts_waits`, количество вставок и ошибок; `fillers` — наличие
подготовленных WAV для профиля. Для проверки протокола без реальных моделей используйте
`voice_integration_check.py`, для полного цикла с моделями — `voice_real_check.py`.
После правок TTS/Vulkan замеряйте задержки заново, не переносите старые значения.

## 8. Типичные проблемы

| Симптом | Причина | Решение |
|---|---|---|
| `STT_NOT_CONFIGURED` | Нет пакета или модель не задана | `uv sync`, проверьте `STT_MODEL_DIR` |
| `TTS_NOT_CONFIGURED` | Пустой `TTS_MODEL_PATH` у Piper или не выбран провайдер | Для Qwen проверьте `TTS_PROVIDER=qwen3_tts`, `QWEN_TTS_SERVICE_URL` и `/health`; для Piper укажите `.onnx` |
| `Qwen3-TTS ... недоступен` | Не запущен `qwen_ggml_service.py` или неверный URL | Запустите runtime из `tts-runtime` и проверьте `GET :8765/health` |
| `INVALID_AUDIO_FORMAT` | Пришли стерео/8-bit/не WAV | Записывайте mono PCM16 16 kHz |
| `AUDIO_TOO_LONG` | Дольше 60 с | Нажмите «Завершить» раньше или измените лимит |
| Микрофон не работает | Нет разрешения/устройства | Разрешите доступ, проверьте `arecord -l` |
| Аудио есть, ACK нет | Браузер заблокировал автозапуск звука | Взаимодействуйте со страницей перед ответом |
| Статус `interrupted` без звука | Stop нажат до ACK | Ожидаемо: сохраняются только подтверждённые сегменты |

## 9. Лицензии

| Компонент | Лицензия | Комментарий |
|---|---|---|
| sherpa-onnx runtime | Apache-2.0 | по metadata пакета 2.0.4 |
| `alphacep/vosk-model-small-ru` | Apache-2.0 | модель STT |
| piper-tts runtime | GPL-3.0-or-later | по metadata пакета 1.9.1 |
| `ru_RU-dmitri-medium` датасет | CC0 | `MODEL_CARD` |
| база `hifi_tts_92-medium` | CC BY 4.0 | требуется атрибуция |
| `ru_RU-irina-medium` датасет | неизвестно | проверяйте перед использованием |
| Qwen3-TTS GGUF веса | Apache-2.0 | по `model card`; модель скачивается вручную |
| `qwentts.cpp` / `libqwen-abi5-vulkan.so` | не зафиксировано в репозитории | отдельный native runtime; уточняйте лицензию у upstream перед распространением |

Лицензия runtime не распространяется автоматически на веса модели. Для новой модели
обязательно читайте её `MODEL_CARD` и цепочку fine-tuning. Общую лицензию приложения
без согласования не меняем.
