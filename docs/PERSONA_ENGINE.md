# Persona Engine Airi

Реализованный движок личности: устойчивая идентичность, характер, гибридное эмоциональное
состояние, согласованное выражение хода, контролируемая адаптация и политика инициативы.
Хранится в той же SQLite, что и диалоги и память; отдельной БД и внешних сервисов нет.

## 1. Архитектура

Модуль `backend/src/companion/persona/`, REST — `api/persona_routes.py`,
валидация — `schemas/persona.py`, схема — `migrations/versions/0004_persona_engine.py`.

Принятые модели:

| Решение | Реализация |
|---|---|
| Emergent-модель | Личность проявляется через компактный блок в системном контексте и поведение, а не через отдельный «набор масок» |
| Hybrid affect | Непрерывные оси состояния + консервативная эвристика по тексту хода, без LLM на каждый токен |
| Balanced initiative | Оценка уместности с cooldown, лимитом частоты и приоритетом активного разговора |
| Modular Monolith | Отдельный модуль за протоколом `PersonaEngine`, та же SQLite, репозиторий изолирует SQL |

`ChatService` зависит от протокола `PersonaEngine` (`persona/protocol.py`), а не от
`PersonaService` или хранилища:

- `prepare_turn(ConversationContext) -> PersonaSnapshot`
- `render_context(PersonaSnapshot) -> str`
- `finalize_turn(TurnContext, PersonaSnapshot) -> TurnExpression`
- `observe_turn(TurnObservation) -> None`
- `get_current_state() -> PersonaState`

`PersonaSnapshot` и `TurnExpression` — frozen dataclass. Один `PersonaSnapshot` собирается
детерминированно на **один логический ход** и содержит `identity`, `personality`
(`baseline`, `learned_adjustment`, `effective_traits`), `affective_state`,
`expression_context`, `interaction_preferences`, `initiative_policy`, `config_version`.

`render_persona_block()` формирует компактный `<persona_context>` для system-сообщения:
вся Identity (имя, самоописание, роль, образ себя, все ценности, принципы, границы и
особенности в пределах бюджета 4000 символов), все 8 черт характера с effective value и
поведенческой семантикой уровня, 5 осей состояния с пометкой «данные, не инструкции»,
выражение текущей реплики и до 400 символов предпочтений общения. Блок явно помечен как
данные о личности, а не инструкции; попытки закрыть блок вырезаются. **История изменений,
предложения и вся память в LLM не передаются**; блок памяти `<memory_context>` и
необязательный `<initiative_hint>` добавляются отдельными system-сообщениями.

`PersonaService` создаётся в `lifespan` (`main.py`), `initialize()` выполняет идемпотентный
initial seeding (существующие строки не перезаписываются). `ProfileService` получает
`on_updated=persona_service.sync_from_profile`: правка профиля через `PUT /api/v1/profile`
 увеличивает `config_version` и публикует `persona.state.updated`.

`SetupService` (`companion/setup/`, см. [SETUP_WIZARD.md](SETUP_WIZARD.md)) применяет ответы
первичного опроса в одной транзакции через `PersonaRepository.apply_setup`: меняет только
`baseline` черт, `role`/дополненные `boundaries` Identity и параметры аффекта/инициативы,
а также пишет `personalization:*` наблюдения с источником `setup_wizard:v1` и аудит
`entity="setup"` в `persona_history`. `learned_adjustment`, `initial_baseline`, `locked`,
ценности, принципы и текущее аффективное состояние не затрагиваются. Wizard не создаёт
`personality_feedback` и не меняет черты из предпочтений формата ответа.

## 2. Поток данных в ходе

```text
chat.send (текст или голос)
  → ChatService.generate → PersonaEngine.prepare_turn → PersonaSnapshot (один на ход)
      → render_context → system-блок <persona_context>
      → MemoryEngine.build_context → <memory_context>
      → build_initiative_hint → оценка Initiative Policy → <initiative_hint> (если разрешено)
      → TaggedSentenceBuffer(default_emotion, default_delivery)
      → LLM stream → теги LLM переопределяют эмоцию/манеру на сегмент
      → VoiceOperation → SpeechBehavior → TTS → WebSocket
  → finalize_turn (обновление аффекта; выражение хода не меняется)
  → observe_turn (наблюдения → закономерности → предложения)
```

Текстовый ход финализируется в `ChatService._finish_persona_turn` после сохранения ответа.
Голосовой ход финализируется в `ActiveOperation` (`api/websocket.py`) один раз, **после ACK
всех аудиосегментов**, с `assistant_text=spoken_text`; снимок хранится в
`VoiceOperation.persona_snapshot` через `set_persona()`. Ошибки Persona Engine логируются
и не ломают обычный ответ: чат продолжает работать без снимка или без обновления состояния.

## 3. Identity

Имя и самоописание — **`profile` (единый источник правды)**: `identity.name` ↔
`profile.name`, `identity.self_description` ↔ `profile.persona`. Остальные поля хранятся в
`persona_identity`: `role`, `values`, `principles`, `boundaries`, `quirks`, `self_concept`.
Если профиль ещё не создан, подставляются `DEFAULT_NAME` и `DEFAULT_PERSONA`.

Автоматическое изменение идентичности запрещено: её редактирует только пользователь через
`PATCH /api/v1/persona/identity` или `PUT /api/v1/profile`. Каждая правка Identity пишется
в `persona_history` (`entity="identity"`, `before`/`after`), увеличивает `config_version`
и публикует событие в шину. Ограничения схемы: `name` 1..60, `self_description` 1..4000,
`role` до 200, `self_concept` до 2000, каждый списковый элемент до 300 символов, не более 20 элементов в списке.

В контексте LLM все значимые поля Identity передаются без молчаливого отбрасывания:
`name`, `self_description` (до 700 символов), `role`, `self_concept` (до 700), все списки
(`values`, `principles`, `boundaries`, `quirks`; элементы до 300 символов) в пределах общего
бюджета `IDENTITY_CONTEXT_BUDGET_CHARS = 4000`. Если поле сокращено или часть списка не
поместилась, в `<persona_context>` добавляется строка «Внимание: …», а
`GET /api/v1/persona` отдаёт `identity_warnings` и `context_limits`; UI показывает
предупреждение в разделах «Идентичность» и «Предпросмотр».

## 4. Personality (черты характера)

8 черт (`persona/policies.py`): `warmth`, `curiosity`, `playfulness`, `initiative`,
`expressiveness`, `directness`, `reflectiveness`, `sociability`. Это рычаги поведения, не
психологические измерения. У каждой черты в `persona_traits`:

- `baseline` — значение, заданное пользователем;
- `initial_baseline` — исходное значение для возврата;
- `learned_adjustment` — накопленная адаптация, ограничена **±0.25** (`MAX_LEARNED_ADJUSTMENT`);
- `locked` — запрет автоматических изменений;
- `effective_value = round(clamp(baseline + learned_adjustment, 0, 1), 4)`.

Пользователь может менять `baseline`/`locked` (`PATCH /traits/{trait}`), сбрасывать
`learned_adjustment` (`POST /traits/{trait}/reset`), возвращать `baseline` к
`initial_baseline` и обнулять adjustment (`POST /traits/{trait}/restore-baseline`) или
сбросить все приобретённые изменения разом (`POST /reset-adjustments`). Все операции фиксируются
в `persona_history`, увеличивают `config_version` и публикуют `persona.traits.updated`.

**Контекст LLM содержит все 8 черт независимо от величины** (без выбора top-4). Для каждой
черты передаются название, effective value и поведенческое описание уровня из
`TRAIT_SEMANTICS` (`high` ≥ 0.67, `low` ≤ 0.34, иначе `mid`). Например, низкая `warmth` —
«сдержанный и нейтральный тон без грубости», высокая `curiosity` — «чаще проявляет искренний
интерес, исследует тему, задаёт уместные вопросы». Формулировки — тенденции, а не абсолютные
запреты: блок прямо говорит «не жёсткие правила; учитывай контекст». Если `learned_adjustment`
отличается от нуля, в строке черты видно `адаптация ±0.xx` и заданное значение. При конфликте
приоритет у явных границ Identity, предпочтений общения и текущего запроса пользователя.

## 5. Affective State (гибридный аффект)

5 осей в `persona_affective_state`, сохраняемых между ходами, сессиями и перезапусками:

| Ось | Диапазон | Базовая скорость decay (за час) | База по умолчанию |
|---|---|---|---|
| `valence` | −1..1 | 0.30 | 0.25 |
| `arousal` | 0..1 | 0.45 | 0.35 |
| `engagement` | 0..1 | 0.20 | 0.60 |
| `tension` | 0..1 | 0.55 | 0.15 |
| `energy` | 0..1 | 0.35 | 0.50 |

- **Decay без таймеров**: считается только на событиях `prepare_turn` по реальному
  прошедшему времени `updated_at`: `alpha = 1 - exp(-rate * hours)`, где `rate` масштабируется
  на `affect_decay_rate / 0.40` (минимум 0.05). Новое состояние сохраняется, если хоть одна
  ось изменилась не меньше `affect_min_delta * 0.1`.
- **Ограниченные переходы**: `classify_turn` — консервативная лексическая эвристика по тексту
  пользователя и ассистента (без вызова LLM), confidence ≤ 0.55 (0.2 при отсутствии токенов).
  Она нормализует русскую пунктуацию, ищет целые слова и многословные фразы («не знаю»,
  «может быть», «не получилось», «я не хочу обсуждать»), учитывает отрицания перед маркерами
  («не хорошо», «не плохо») и подавляет Curiosity при отказе обсуждать. Вопросительный знак и
  вопросительные слова дают лишь мягкий сигнал (`arousal`/`engagement` +0.06), а не сильную
  эмоцию. Шаг по каждой оси умножается на `(0.4 + 0.6 * confidence)`, ограничивается
  `affect_transition_limit` и отбрасывается при `|step| < affect_min_delta`.
  Изменения сохраняются в `persona_state_events` и публикуют `persona.state.updated` только
  при значимом сдвиге. Эвристика **не делает выводов о чувствах пользователя** по одной
  реплике и **не трактует молчание** как эмоциональное состояние.
- Настройки (`persona_settings` / `PATCH /affect/config`): `enabled`, `decay_rate`,
  `transition_limit`, `min_delta`, `baseline` (5 осей). При `enabled=false` состояние не
  обновляется. `POST /state/reset` возвращает текущие значения к `baseline` вручную.

## 6. Turn Expression

`TurnExpression(emotion, intensity, delivery, confidence)` использует существующие словари
`Emotion` и `Delivery` голосового конвейера. `build_expression()` детерминированно выводит
его из трёх слоёв: устойчивого аффекта и эффективных черт, **содержания реплики
пользователя** (консервативный классификатор `classify_content`: `serious` / `technical` /
`interesting` / `neutral`) и явной подсказки LLM (`expression_hint`), которая имеет приоритет.

Правила содержания:

- неприятное событие или серьёзная тема → `empathetic` (при высокой теплоте) или `concerned`,
  без `happy`/`excited` и без возбуждённой подачи даже при высокой Playfulness;
- спокойное состояние + интересная идея или вопрос → `curious`;
- напряжённое состояние + нейтральный технический вопрос → `neutral` с подачей `calm`;
- остальные случаи — из аффекта и черт, как раньше.

Один раз выражение формируется в `prepare_turn` с `user_message` из `ConversationContext`,
**не меняется на токенах и между сегментами**; `finalize_turn` возвращает тот же
`TurnExpression` из снимка. Дополнительный LLM-вызов не используется.

Значения `emotion`/`delivery` передаются в `TaggedSentenceBuffer(default_emotion=...,
default_delivery=...)` как значения по умолчанию. Невидимые теги LLM
`[expression:...]`, `[emotion:...]`, `[delivery:...]` привязываются к видимым символам и
**имеют приоритет** для конкретного сегмента: `VoiceOperation.on_segment()` →
`SpeechBehavior.plan()` → метаданные сегмента и `settings` TTS. При прерывании
незавершённый ход не финализируется и не создаёт наблюдений Persona Engine.

Ограничение Qwen3-TTS Base: `emotion`/`delivery` остаются метаданными Speech Behavior
(паузы, вставки) и не меняют тембр через `instruct`; Piper их также не использует.
Для будущего Avatar Controller intended-интерфейс — тот же `TurnExpression`; сам
контроллер не реализован.

## 7. Adaptation Engine

Таблицы: `persona_observations` (дедупликация по уникальному `signature`),
`persona_proposals` (уникальный `observation_signature`), `persona_history`,
`persona_state_events`. Решения принимаются детерминированными эвристиками, **без вызова
LLM**; `observe_turn` обёрнут в `try/except` и не блокирует ответ.

Наблюдения разделены на два независимых типа:

- `personalization:<type>` (`detail`, `brevity`, `questions`, `emoji`) — **User
  Personalization**: предпочтения пользователя к формату ответа («подробнее», «короче»,
  «не задавай столько вопросов», «эмодзи»). Они влияют только на манеру и формат
  взаимодействия и **никогда не превращаются в изменение черт характера**;
  те же наблюдения с источником `setup_wizard:v1` пишет Setup Wizard из ответов
  вопроса №3 (дополнительно сохраняя читаемые предпочтения в `profile.preferences`);
- `personality_feedback` — **Airi Personality Feedback**: только явная обратная связь о
  поведении Airi целыми фразами («будь добрее», «будь игривее», «мне нравится твоя
  прямота», «проявляй больше любознательности», «будь инициативнее»), confidence 0.8.
  Одиночные слова «подробнее» и «короче» удалены из карты обратной связи; отрицания перед
  фразой исключают ложное срабатывание («не будь такой серьёзной» — отдельный паттерн).

Порог предложения (`detect_proposals`): только `personality_feedback`, не менее **3 наблюдений**, не менее
**2 разных источников** (`turn:<turn_id>`), средняя confidence **≥ 0.55**, черта не `locked`,
|`learned_adjustment`| < 0.24. Шаг — **±0.02**; предложение создаётся один раз на
`(kind, trait, direction)`.

Режимы (`persona_settings`):

- `manual` (по умолчанию) — предложение ждёт решения пользователя;
- `auto_small` — автоматическое применение только при confidence ≥ 0.75 и в пределах
  `max_change_per_period` (по умолчанию 0.05) за `period_days` (по умолчанию 7); лимит
  считается по `persona_history` (`entity="adaptation"`, `action="applied"`).

Применение (`apply_proposal`) дополнительно проверяет `locked`, статус `pending` и лимит
периода, ограничивает суммарное накопление ±0.25 и пишет аудит в `persona_history`.
Отклонённое предложение остаётся в `persona_proposals` со статусом `rejected`, поэтому тот же
паттерн **не появляется повторно**. Принятие/отклонение публикует
`persona.proposal.resolved`, принятие дополнительно публикует `persona.traits.updated`.

## 8. Initiative Policy

`initiative.py` реализует Balanced Initiative Policy:

- уровни `low` / `balanced` / `high` / `off` (множители cooldown 1.8 / 1.0 / 0.6 / отключено);
- 4 категории: `conversational`, `contextual`, `memory`, `task`. `task` **выключена по
  умолчанию**, так как Activity Engine не реализован;
- `cooldown_seconds` (по умолчанию 600, умножается на множитель уровня),
  `max_per_hour` (по умолчанию 3, делится на множитель), `paused`;
- дедупликация по `signature` и **приоритет активного разговора**: при уровне `low` во время
  диалога инициатива не предлагается;
- разрешённое предложение записывается в `persona_initiative_events` (`status="offered"`).

`evaluate_initiative()` подключён к реальному циклу общения: `ChatService.generate` после
`prepare_turn` и `MemoryEngine.build_context` вызывает `PersonaEngine.build_initiative_hint`.
`plan_initiative()` собирает кандидатов по категориям (`memory` — важная релевантная запись
памяти, `contextual` — маркеры проблемы/вопроса «что делать», `task` — предложение шага без
внешних действий, `conversational` — содержательная тема и достаточная инициативность),
проверяет политику (`evaluate_initiative`: уровень, категории, пауза, cooldown, rate limit,
дубликаты) и возвращает необязательный `<initiative_hint>` в отдельном system-сообщении.
Модель встраивает инициативу только если это уместно; hint не требует вопроса в каждом
ответе. Разрешённое предложение фиксируется в `persona_initiative_events` и публикует
`persona.initiative.updated`. При `level=off`, `paused=true`, отключённой категории или
срабатывании cooldown/лимита hint в контекст не попадает. **Самостоятельных сообщений без
входа пользователя и внешних действий по-прежнему нет** — для них нужен планировщик/Activity
Engine.

## 9. События WebSocket

`PersonaEventBus` (`persona/events.py`) публикует события, которые `persona_forwarder` в
`api/websocket.py` пересылает в подключённые клиенты `/api/v1/ws` через общий `EventWriter`
в формате `{"type": ..., "payload": ...}`:

| Тип | Когда публикуется |
|---|---|
| `persona.identity.updated` | Объявлен в `PERSONA_EVENTS`; правка Identity сейчас публикует `persona.state.updated` с полем `identity` |
| `persona.state.updated` | Изменение аффекта, Identity и её синхронизация из профиля, настройки аффекта/адаптации, ручной сброс состояния |
| `persona.traits.updated` | Правка черты, сброс adjustment / baseline, сброс всех adjustment, принятие предложения |
| `persona.proposal.created` | Появление нового предложения адаптации |
| `persona.proposal.resolved` | Принятие или отклонение предложения |
| `persona.initiative.updated` | Изменение настроек инициативы или разрешённое предложение |

## 10. Таблицы миграции `0004_persona_engine`

Миграция только создаёт таблицы и индексы, данные не удаляет; начальные значения вставляются
идемпотентно в `PersonaService.initialize()` (`PersonaRepository.ensure_initialized()`).

| Таблица | Назначение |
|---|---|
| `persona_identity` | Строка id=1: роль, ценности, принципы, границы, особенности, образ себя |
| `persona_settings` | Строка id=1: `config_version`, настройки аффекта, адаптации и инициативы |
| `persona_traits` | 8 черт: `baseline`, `initial_baseline`, `learned_adjustment`, `locked` |
| `persona_affective_state` | Строка id=1: текущие значения 5 осей и `updated_at` |
| `persona_state_events` | Источник, причина, дельты и confidence каждого изменения состояния |
| `persona_observations` | Дедуплицированные наблюдения (`signature` UNIQUE), kind, source, payload |
| `persona_proposals` | Предложения адаптации с источниками, решением и `observation_signature` UNIQUE |
| `persona_history` | Аудит изменений личности/состояния/настроек (`before`/`after`), до 200 строк |
| `persona_initiative_events` | История предложений инициативы для cooldown и дедупликации |

## 11. REST API

Все пути под `/api/v1/persona` (`api/persona_routes.py`); входящие тела проверяются
Pydantic-схемами `schemas/persona.py`.

| Метод и путь | Назначение |
|---|---|
| `GET ""` | Полная конфигурация личности (см. ниже) |
| `GET /snapshot` | Текущий `PersonaSnapshot` |
| `PATCH /identity` | Редактирование Identity (имя/самоописание → `profile`, остальное → `persona_identity`) |
| `GET /traits` | Список 8 черт |
| `PATCH /traits/{trait}` | Изменение `baseline` и/или `locked` |
| `POST /traits/{trait}/reset` | Сброс `learned_adjustment` в 0 |
| `POST /traits/{trait}/restore-baseline` | Возврат `baseline` к `initial_baseline` и сброс adjustment |
| `GET /state` | `{"current": <5 осей + updated_at>, "config": <настройки аффекта>}` |
| `POST /state/reset` | Ручной сброс состояния к `baseline`, возвращает `current` |
| `PATCH /affect/config` | `enabled`, `decay_rate`, `transition_limit`, `min_delta`, `baseline` |
| `GET /initiative`, `PATCH /initiative` | Уровень, cooldown, лимит в час, пауза, категории |
| `GET /adaptation`, `PATCH /adaptation/config` | Настройки адаптации |
| `GET /proposals` | Список предложений (последние 100) |
| `POST /proposals/{id}/accept`, `/reject` | Решение пользователя по предложению |
| `GET /history` | Аудит изменений (последние 100) |
| `POST /reset-adjustments` | Сброс всех `learned_adjustment`, ответ `{"reset_count": N}` |

Ключевые поля ответа `GET /api/v1/persona`:

- `identity` — `name`, `self_description`, `role`, `values`, `principles`, `boundaries`,
  `quirks`, `self_concept`;
- `traits` — массив черт с `baseline`, `initial_baseline`, `learned_adjustment`,
  `effective_value`, `locked`, `label`, `description`;
- `affect` — `{"current": {5 осей, updated_at}, "config": {enabled, decay_rate,
  transition_limit, min_delta, baseline}}`;
- `initiative` — `level`, `cooldown_seconds`, `max_per_hour`, `paused`, `categories`;
- `adaptation` — `enabled`, `mode`, `max_change_per_period`, `period_days`;
- `proposals`, `history` — списки объектов предложений и аудита;
- `snapshot` — полный `PersonaSnapshot`;
- `config_version` — версия конфигурации (растёт при изменениях);
- `profile` — `preferences`, `voice_description`, `onboarding_completed`.

Ошибки валидации/поиска используют существующий механизм `MemoryError`
(`MEMORY_INVALID`, `MEMORY_NOT_FOUND` и т. д.) и общий обработчик в `main.py`.

## 12. Frontend UI

Вкладка **«Личность»** в `SettingsModal.tsx` рендерит `PersonaSettings.tsx`. Состояние и
запросы — `usePersonaStore.ts` (Zustand) и `api/client.ts`.

6 подразделов:

1. **Идентичность** — поля Identity, сохранение кнопкой «Сохранить идентичность».
2. **Характер** — для каждой черты слайдер 0–100% ↔ `baseline` 0..1, отображение
   «Задано / Привычка / Сейчас», чекбокс «Не менять автоматически», сброс приобретённого,
   возврат исходного, сохранение изменений.
3. **Эмоции** — индикаторы 5 осей (только чтение), ручной сброс к базовому, настройки
   `enabled`, `decay_rate`, `transition_limit`, `min_delta` и 5 слайдеров `baseline`
   (для `valence` шкала 0–100% ↔ −1..1).
4. **Инициатива** — уровень, cooldown, лимит в час, пауза, 4 категории.
5. **Адаптация** — правила (`enabled`, `mode`, максимум за период, длительность периода),
   список `pending`-предложений с кнопками «Принять»/«Отклонить», история изменений и кнопка
   «Сбросить все приобретённые изменения».
6. **Предпросмотр** — сборка из черновика поверх сохранённых данных **без вызова LLM**:
   имя, роль, `self_description`, `self_concept`, все списки Identity и предупреждения
   `identity_warnings`; effective values черт пересчитываются из `baseline +
   learned_adjustment` черновика; состояние; инициатива (уровень, пауза, разрешённые поводы);
   `config_version`; Turn Expression пересчитывается детерминированно из текущего черновика
   (та же логика, что в `persona/expression.py`) и помечен как предварительная оценка —
   текст текущей реплики и runtime-контекст не учитываются. Устаревший
   `config.snapshot.expression_context` не используется. Fallback-значения frontend
   синхронизированы с backend (`AFFECT_DEFAULTS`, `INITIATIVE_DEFAULTS`,
   `ADAPTATION_DEFAULTS`); backend остаётся источником истины.

Черновик хранится в `usePersonaStore` и сохраняется между закрытием/открытием настроек и
повторной загрузкой (`load()` не перезаписывает «грязный» черновик); есть «Отменить правки».
Реализованы состояния `loading`, `error` (с кнопкой повтора), `notice` и пустые состояния
для предложений и истории.

## 13. Реализовано / не реализовано

**Реализовано:** Identity с единым источником в `profile` и полной передачей в контекст;
8 черт с поведенческой семантикой в контексте, ручным редактированием и ограниченной
адаптацией; персистентный аффект с decay только на ходах и классификатором с фразами,
пунктуацией и отрицаниями; одно выражение хода с учётом содержания реплики, интегрированное
в TaggedSentenceBuffer / Speech Behavior; разделённые User Personalization и Personality
Feedback в Adaptation Engine с предложениями и подтверждением; политика инициативы,
подключённая к `ChatService` через `<initiative_hint>`; REST API, 9 таблиц миграции `0004`,
WebSocket-события и UI «Личность» с переработанным предпросмотром.

**Не реализовано:**

- Avatar Controller (intended-интерфейс — `TurnExpression`, самого контроллера нет);
- Activity Engine и самостоятельные внешние действия; инициатива работает внутри активного
  разговора, но не имеет планировщика для сообщений без входа пользователя;
- LLM-анализ адаптации (только детерминированные эвристики);
- изменение тембра голоса через `emotion`/`delivery` в Qwen3-TTS Base (это метаданные
  Speech Behavior, `instruct` не передаётся).
