# Voice Engine — установка и проверка

Версия: Prototype 0.2. Голосовой интерфейс использует существующий `ChatService`:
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

## 3. TTS-модель (Piper)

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
TTS_PROVIDER=piper
TTS_MODEL_PATH=./data/models/voice/ru_RU-dmitri-medium.onnx
TTS_SPEED=1.0
TTS_VOLUME=1.0
VOICE_MAX_RECORDING_SECONDS=60
VOICE_MAX_UPLOAD_MB=10
```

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

В текущем окружении модели уже установлены в `backend/data/models/voice/`:
`stt/` (small Zipformer RU) и `ru_RU-dmitri-medium.onnx{,.json}`. Файл `backend/.env`
с путями создан локально и не попадает в Git.

## 7. Измеренные задержки (текущее окружение, CPU)

Скрипт `voice_integration_check.py` с моделью `qwen3.5:4b` (`OLLAMA_THINK=false`):

| Метрика | Значение |
|---|---|
| Первый текстовый токен (`chat.delta`) | 6.68 s |
| Первое предложение (`voice.segment.started`) | 6.95 s |
| Первый аудиофрагмент | 6.96 s |
| Окончание генерации LLM (`chat.completed`) | 8.76 s |
| Завершение воспроизведения после ACK | 8.78 s |
| Аудиофрагментов | 6 |
| Сегментов | 3 |

Первое аудио пришло на 1.8 с раньше окончания генерации — потоковый синтез работает.
Значения зависят от компьютера; жёстких нормативов нет.

После установки реальных моделей `voice_real_check.py` показал:

| Метрика | Значение |
|---|---|
| STT короткой фразы из `test_wavs/1.wav` | 171 ms |
| Первый аудиофрагмент реального Piper | 0.15 s после запуска синтеза |
| Первый текстовый токен LLM | 8.13 s |
| Первый аудиофрагмент в WebSocket | 8.62 s |
| `chat.completed` | 9.07 s |
| Сохранённый текст == произнесённому | да, `completed` |

Реальная озвучка началась на 0.45 с раньше окончания генерации LLM.

## 8. Типичные проблемы

| Симптом | Причина | Решение |
|---|---|---|
| `STT_NOT_CONFIGURED` | Нет пакета или модель не задана | `uv sync --extra voice-stt`, проверьте `STT_MODEL_DIR` |
| `TTS_NOT_CONFIGURED` | Пустой `TTS_MODEL_PATH` | Укажите путь к `.onnx`, перезапустите backend |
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

Лицензия runtime не распространяется автоматически на веса модели. Для новой модели
обязательно читайте её `MODEL_CARD` и цепочку fine-tuning. Общую лицензию приложения
без согласования не меняем.
