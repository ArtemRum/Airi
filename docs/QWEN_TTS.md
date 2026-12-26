# Qwen3-TTS GGUF / Vulkan в Airi

Нативный runtime `qwentts.cpp` использует два режима одной установленной Vulkan-библиотеки:

- **Base** — обычная речь с устойчивой идентичностью спикера из сохранённого `VoiceRef`.
- **VoiceDesign** — создание и прослушивание эталонных записей при настройке голоса.

Одновременно загружается только одна Talker-модель. При переходе между режимами предыдущий
контекст закрывается, затем загружается нужный Talker. Токенизатор остаётся общим. Модели,
их квантование, Vulkan-библиотека и параметры инференса сервис не скачивает и не меняет.

## Используемые модели и файлы

В `backend/data/models/voice/qwen3-tts-gguf/` должны находиться:

```text
qwen-talker-1.7b-voicedesign-Q4_K_M.gguf
qwen-talker-1.7b-base-Q4_K_M.gguf
qwen-tokenizer-12hz-Q4_K_M.gguf
```

Нативный сервис запускается в `.venv-ggml-opt` с `qwentts_cpp_cpu` и NumPy. Он использует
уже собранную `tts-runtime/libqwen-abi5-vulkan.so`.

## Создание постоянного профиля из эталонной записи

В приложении это делается в **Настройки → Голос → Создать пользовательский голос**:

1. Введи название профиля и описание желаемого тембра.
2. Нажми «Сгенерировать образец». Runtime временно загрузит VoiceDesign и вернёт WAV.
3. Прослушай образец. Если он не подходит, измени описание или текст и сгенерируй новый.
4. Нажми «Сохранить этот голос». Backend отправит ровно одобренный WAV в native runtime;
   тот загрузит Base, извлечёт `VoiceRef` и атомарно сохранит новый профиль.
5. Новый профиль появится в списке и автоматически станет активным.

Для каждого нового профиля сервер создаёт отдельный ID вида `custom-xxxxxxxx`.
Существующий профиль автоматически не перезаписывается.

### Ручное создание через CLI

Эталонная запись должна быть той самой записью VoiceDesign, которую пользователь одобрил.
Её формат перед извлечением: mono, PCM16, 24000 Hz. Не используйте повторно Base-генерацию
в качестве эталона, если пользователь ещё настраивает VoiceDesign: Base нужен для фиксации
уже выбранного образца.

Один раз создайте стандартный профиль. Например, если эталонная запись уже лежит в
`/tmp/airi-reference.wav`:

```bash
cd ~/Проекты/Airi/tts-runtime

.venv-ggml-opt/bin/python create_voice_profile.py \
  /tmp/airi-reference.wav \
  --reference-text 'Привет! Меня зовут Айри. Я рада познакомиться. Сегодня мы проверяем мой голос, чтобы он оставался узнаваемым в каждом разговоре.' \
  --profile-id standard \
  --name 'Стандартный голос Айри' \
  --library ./libqwen-abi5-vulkan.so
```

Скрипт загружает **Base**, вызывает `extract_voice_ref()` один раз и сохраняет профиль:

```text
backend/data/models/voice/profiles/
└── standard/
    ├── reference.wav
    ├── reference.txt
    ├── speaker.spk
    ├── speaker.rvq
    └── metadata.json
```

`metadata.json` хранит точный текст образца и число RVQ-кодбуков, необходимое для загрузки
`.rvq`. `reference.wav` сохраняется без повторного синтеза. Существующий профиль нельзя
перезаписать случайно: для этого требуется явный флаг `--overwrite`.

Для пользовательского голоса используется тот же скрипт, но с другим `--profile-id`, например
`custom-art`. Сначала создайте новую эталонную запись через VoiceDesign, прослушайте её,
скорректируйте описание при необходимости и только после одобрения извлеките VoiceRef.

## Запуск нативного сервиса

Перед запуском создай профиль `standard`, как описано выше. Затем:

```bash
cd ~/Проекты/Airi/tts-runtime

QWEN_TTS_BACKEND=vulkan \
QWEN_TTS_USE_FA=true \
QWEN_TTS_MODEL_DIR="$(realpath ../backend/data/models/voice/qwen3-tts-gguf)" \
QWEN_TTS_VOICE_PROFILES_DIR="$(realpath ../backend/data/models/voice/profiles)" \
QWEN_TTS_LIBRARY_PATH="$(realpath ./libqwen-abi5-vulkan.so)" \
.venv-ggml-opt/bin/python qwen_ggml_service.py
```

Сервис при запуске загружает Base и проверяет наличие стандартного профиля. Если профиль
отсутствует или повреждён, сервис завершится с понятной ошибкой, а не переключится незаметно
на нестабильный VoiceDesign.

Параметры runtime:

| Переменная | Значение по умолчанию | Назначение |
|---|---|---|
| `QWEN_TTS_BACKEND` | `vulkan` | `vulkan` или поддерживаемый binding-ом `cpu` |
| `QWEN_TTS_USE_FA` | `true` | Существующая настройка Flash Attention |
| `QWEN_TTS_MODEL_DIR` | `../backend/data/models/voice/qwen3-tts-gguf` | Корень GGUF-моделей |
| `QWEN_TTS_VOICE_PROFILES_DIR` | `../backend/data/models/voice/profiles` | Корень сохранённых профилей |
| `QWEN_TTS_DEFAULT_VOICE_PROFILE` | `standard` | Профиль при прямом запросе без `profile_id` |
| `QWEN_TTS_LIBRARY_PATH` | `./libqwen-abi5-vulkan.so` | Нативная Vulkan-библиотека |
| `QWEN_TTS_MAX_NEW_TOKENS` | `256` | Максимальное число новых токенов для одной мысли |
| `QWEN_TTS_TALKER_PATH` | поиск в `MODEL_DIR` | Явный путь к Base Talker GGUF |
| `QWEN_TTS_DESIGN_TALKER_PATH` | поиск в `MODEL_DIR` | Явный путь к VoiceDesign Talker GGUF |
| `QWEN_TTS_CODEC_PATH` | поиск в `MODEL_DIR` | Явный путь к Tokenizer/Codec GGUF |
| `QWEN_TTS_CPU_THREADS` | `6` | Потоки для режима `QWEN_TTS_BACKEND=cpu` |
| `QWEN_TTS_FILLERS_DIR` | `../backend/data/models/voice/fillers` | Корень WAV-вставок по профилям |
| `QWEN_TTS_FILLER_PHRASES_FILE` | `../backend/src/companion/voice/speech/filler_phrases.txt` | Каталог фраз для вставок |
| `QWEN_TTS_FILLER_IDLE_SECONDS` | `10` | Минимум секунд без запросов перед генерацией вставки |
| `QWEN_TTS_HOST` | `127.0.0.1` | Адрес локального сервиса |
| `QWEN_TTS_PORT` | `8765` | Порт сервиса |
| `QWEN_TTS_LOG_LEVEL` | `INFO` | Уровень логирования сервиса |

Относительные пути в переменных Qwen разрешаются относительно каталога `tts-runtime/`.
Если Talker/Codec не заданы явно, сервис ищет файлы по имени внутри `QWEN_TTS_MODEL_DIR`.

Проверка:

```bash
curl -fsS http://127.0.0.1:8765/health | python -m json.tool
```

В ответе должны быть `status: ok`, `model_loaded: true`, `mode: base`, `backend: vulkan` и путь к Base Talker.

## HTTP-протокол

- `GET /health` — всегда HTTP 200, если сервис жив; `model_loaded` показывает, загружена ли
  Talker-модель, также отдаются режим, Vulkan-библиотека, каталоги профилей и fillers.
- `POST /unload` — выгрузить единственную модель и освободить память; HTTP 200
  `status: unloaded` или `idle`, HTTP 409 `status: busy`, если идёт синтез или генерация
  филлера. Следующий `/stream` или `/design` загружает модель заново.
- `GET /profiles` — список корректных Base-профилей (`id`, `name`). Попутно сверяет manifest и подпись профиля в каждой папке вставок, удаляя устаревшие WAV.
- `POST /profiles/create` — сохранить одобренный mono PCM16/24 kHz WAV как новый Base-профиль;
  запрос содержит `profile_id`, `name`, `description`, `reference_text` и
  `reference_wav_base64`. Существующий ID не перезаписывается.
- `POST /maintenance/generate-next` — создать одну недостающую фразу заполнителя в idle-режиме
  (возвращает `status: busy` с HTTP 409, если runtime занят или не простаивает).
- `POST /stream` — синтез через Base и сохранённый `VoiceRef`.
- `POST /design` — синтез эталонной фразы через VoiceDesign; поле `instruct` обязательно.

Оба POST endpoint принимают JSON с `text`, `language`, `volume`, необязательными `seed` и
`max_new_tokens`. Для `/stream` можно передать `profile_id` (например `standard` или
`custom-art`). Для `/design` передаётся `instruct`. Поля `emotion` и `delivery`, которые
backend может отправлять в `/stream`, native runtime не использует: Base отвечает с
сохранённым VoiceRef и не применяет VoiceDesign-инструкции.

Потоковый ответ `/stream` и `/design` отдаёт PCM16 chunked (`X-Audio-Format: pcm_s16le`),
частоту в `X-Sample-Rate`, режим в `X-TTS-Mode` и профиль в `X-Voice-Profile` (для Base).

Пример создания нового образца VoiceDesign:

```bash
curl -fsS -N \
  -D /tmp/airi-design-headers.txt \
  -o /tmp/airi-design.pcm \
  -X POST http://127.0.0.1:8765/design \
  -H 'Content-Type: application/json' \
  -d '{
    "text": "Привет! Меня зовут Айри. Я рада познакомиться.",
    "language": "Russian",
    "instruct": "Молодой женский голос, звонкий, немного высокий, живой и дружелюбный.",
    "volume": 1.0
  }'
```

`/design` временно переключает runtime на VoiceDesign. При следующем `/stream` сервис автоматически
освобождает VoiceDesign и загружает Base. Для конвертации сырого PCM16 в WAV используй sample
rate из заголовка `X-Sample-Rate` (обычно 24000 Hz):

```bash
RATE=$(awk 'tolower($1)=="x-sample-rate:" { gsub("\r", "", $2); print $2 }' /tmp/airi-design-headers.txt)
ffmpeg -y -f s16le -ar "${RATE:-24000}" -ac 1 \
  -i /tmp/airi-design.pcm -c:a pcm_s16le /tmp/airi-custom-reference.wav
mpv /tmp/airi-custom-reference.wav
```

После прослушивания можно сохранить именно этот WAV через интерфейс приложения. Native runtime
сам переключится на Base, вызовет `extract_voice_ref()` и запишет `speaker.spk`, `speaker.rvq`,
`reference.wav`, `reference.txt` и `metadata.json` в новый каталог профиля. Останавливать сервис
при создании профиля через интерфейс не нужно.

Обычный запрос Airi использует Base и `VoiceRef`; `instruct` из VoiceDesign в этот запрос не
передаётся, поскольку цель — сохранить один и тот же голос между репликами. Эмоции и манера
речи пока остаются метаданными Speech Behavior и влияют на паузы/порядок подачи, а не на
повторное проектирование тембра. Для Base также пока не применяется отдельная регулировка
скорости: текущий native stream API не предоставляет параметр `speed`.

### Вставки ожидания (fillers)

`/maintenance/generate-next` создаёт ровно один отсутствующий или устаревший WAV. Сервис
проверяет, что нет активных пользовательских запросов и прошло не менее
`QWEN_TTS_FILLER_IDLE_SECONDS`, затем выбирает профиль с наименьшим числом готовых фраз и
первую недостающую запись из каталога. Для каждой пары профиль+фраза используется стабильный
seed, поэтому повторная генерация даёт ту же вокализацию.

Текущий каталог содержит только невербальные interjection-звуки `Hmmmm.` и `Uuh.`
(генерируются с `lang="English"`, но тембр берётся из Base VoiceRef выбранного профиля).
После синтеза сервис обрезает атаку/затухание, оставляет устойчивый вокализованный участок,
ограничивает длину примерно 0.95 с и сшивает конец с началом crossfade-петлёй. WAV
сохраняются в `QWEN_TTS_FILLERS_DIR/<profile_id>/` вместе с `.filler-manifest.json` и
`.voice-profile-signature`; при изменении текста фразы или замене профиля пересоздаются
только затронутые файлы. Тех же правил придерживается ручной `generate_fillers.py`.

## Backend

В `backend/.env`:

```env
VOICE_ENABLED=true
TTS_PROVIDER=qwen3_tts
QWEN_TTS_SERVICE_URL=http://127.0.0.1:8765
QWEN_TTS_MODEL_DIR=./data/models/voice/qwen3-tts-gguf
QWEN_TTS_LANGUAGE=Russian
QWEN_TTS_CHUNK_FRAMES=2048
QWEN_TTS_TIMEOUT=120
```

`QWEN_TTS_SERVICE_URL`, `QWEN_TTS_LANGUAGE`, `QWEN_TTS_CHUNK_FRAMES` и `QWEN_TTS_TIMEOUT`
читает backend-провайдер. `QWEN_TTS_MODEL_DIR` в `backend/.env` используется только для
отображения пути в `/voice/status`; native runtime получает собственные пути при запуске
(см. таблицу параметров выше).

В обычном диалоге провайдер посылает `profile_id` (по умолчанию `standard`) в `/stream`. API
также принимает `voice_settings.profile_id` при `chat.send`, а REST preview — `profile_id` в
теле запроса. Это позволяет выбрать любой профиль, созданный в каталоге голосов.

Backend читает внутренний PCM16 chunked streaming, собирает все фрагменты одного предложения
и отправляет frontend одно событие `voice.audio_segment` с одним бинарным фреймом на всю фразу.
Так транспортные паузы внутри TTS-потока не вызывают микрофризы во время произношения.
Один активный native запрос защищён lock-ом, потому что один контекст `qwentts.cpp` не должен
использоваться конкурентно. WAV-вставки создаются фоновым preloader-ом по одной, когда Backend
достаточно долго бездействует и хватает ресурсов. Каталог фраз находится в
`backend/src/companion/voice/speech/filler_phrases.txt`, а аудио сохраняется отдельно для каждого
профиля. Для ручной подготовки можно запустить `tts-runtime/generate_fillers.py` с тем же
`--profile-id`, что используется в обычной речи.

## Примечания

- Текущий VoiceDesign и Base — разные Talker GGUF. Токенизатор общий.
- Переключение между `/design` и `/stream` перезагружает Talker; для обычного разговора режим
  остаётся Base и модель не перезагружается между репликами.
- После перехода на Base старые filler WAV, сгенерированные VoiceDesign, могут отличаться по
  тембру. Их следует перегенерировать из закреплённого Base-профиля перед включением fillers.
- Реальный Vulkan-синтез надо подтвердить на машине пользователя после создания профиля.
  Автотесты проверяют backend HTTP-протокол через mock transport и не заменяют этот тест.
