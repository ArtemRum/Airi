# Memory System Airi

Полная система памяти: от завершённого хода до использования воспоминаний в новом разговоре.
Реализована в той же SQLite, что и история диалогов; второй БД и внешних хранилищ нет.

## 1. Уровни памяти

| Уровень | Хранение | Политика |
|---|---|---|
| Short-term | Таблица `messages`, окно `HISTORY_LIMIT` + `HISTORY_TOKEN_BUDGET` | Старые сообщения сжимаются в системную сводку; не дублируется в memory_items |
| Working | `memory_items.kind="working"`, `expires_at` | TTL `MEMORY_WORKING_TTL_HOURS` (по умолчанию 24 ч); консолидация архивирует устаревшие |
| Episodic | `kind="episodic"` | Создаётся один раз на завершённый ход (текст или голос) |
| Semantic | `kind="semantic"` | Устойчивые факты; candidate → active при нескольких источниках |
| Procedural | `kind="procedural"` | Извлекаемые рабочие процедуры |
| Prospective | `kind="prospective"` | `metadata.details.task_state`, срок в `expires_at`/`due_at` |
| Core | `kind="core"` | Небольшой слой; только ручное подтверждение предложений |

Core Memory — не разновидность Semantic Memory: она компактна, имеет источники и историю
изменений. Sleep Engine может только предложить запись в Core (`memory_suggestions`);
применение предложения выполняется пользователем.

## 2. Поток данных

```
chat.send (текст или голос)
  → ChatService / ActiveOperation финализирует ход
  → MemoryService.record_turn(turn_id=request_id, ...)
      → memory_turns (UNIQUE id → идемпотентность)
      → background_jobs(kind="extract_turn")
  → JobRunner (один воркер, фон)
      → FactExtractor: LLMProvider.stream_chat → строгий JSON → Pydantic
      → memory_items + memory_sources + memory_entities
  → FTS5-синхронизация и очередь embedding-задач
  → HybridRetriever: FTS5 + embeddings → RRF → ContextBuilder
  → отдельный system-блок в следующем запросе к LLM
```

Голосовой ход финализируется в `ActiveOperation` после ACK всех аудиосегментов:
используется только `spoken_text`, один `turn_id` на ход, повторная доставка события
не создаёт дубликат. Прерванный или нераспознанный ход в память не попадает.

## 3. Извлечение фактов

- Prompt требует JSON с полями `category`, `content`, `title`, `confidence`, `importance`,
  `entities`, `due_at`, `status`, `source_excerpt`.
- `ExtractionPayload`/`ExtractedFact` используют `extra="forbid"` и ограничения Pydantic; невалидный
  ответ или не JSON → пустой результат, ход не портится.
- Явные инструкции («Запомни…», «Забудь…», «Исправь…», «Я больше не…») определяются
  регулярками и имеют приоритет: confidence=1.0, статус active; forget/correct помечают
  прежние записи `superseded` с записью в аудит.
- Вопросы, гипотезы и творческие тексты не превращаются в факты; одноразовые реплики
  получают `status="candidate"` и низкую уверенность.
- Секреты (токены, пароли, API-ключи) отбрасываются даже если модель их вернула.
- Недоступность LLM, таймаут (`MEMORY_EXTRACTION_TIMEOUT`), невалидный JSON или ошибка
  Pydantic не скрываются как `completed` с `facts: 0`: `extract_turn` завершается
  ошибкой, ход получает статус `failed`, задача повторяется с задержкой
  `MEMORY_EXTRACTION_RETRY_DELAY` до `MEMORY_JOB_MAX_ATTEMPTS`, а причина остаётся в
  `last_error`/`result_json` (`extraction: ok | skipped_short | disabled`). Эпизод
  сохраняется всегда и при повторной попытке дедуплицируется. Валидный ответ
  `{"facts": []}` считается успешным извлечением с нулём фактов.
- `MEMORY_CAPTURE_ENABLED=false` отключает автоматическую запись ходов (`record_turn`).

## 4. Поиск

1. **FTS5** — виртуальная таблица `memory_fts(item_id UNINDEXED, title, content, summary, tags)`;
   синхронизация при создании, изменении и удалении; `ORDER BY rank` (BM25). Архивные и
   candidate-записи могут оставаться в FTS5 для целостности диагностики/backfill, но
   исключаются из поиска на уровне кандидатов (`status="active"` и не истекли).
2. **Embeddings** — `EmbeddingProvider` с реализацией `OllamaEmbeddingProvider`
   (`POST /api/embed`). Векторы хранятся в `memory_embeddings` (JSON-массив), уникальность
   `(item_id, model)`, инвалидация по `text_hash` при изменении текста. Dense-поиск
   отсекает нерелевантные результаты по `MEMORY_SEARCH_DENSE_MIN_SCORE` (по умолчанию 0.5)
   и относительному порогу 0.75 от лучшего cosine: запрос без смысловой близости не
   подмешивает случайные записи.
3. **RRF** — `score = Σ 1/(k + rank)` по ранжированным спискам FTS и dense; k из
   `MEMORY_SEARCH_RRF_K`. К RRF добавляются приоритет типа
   (core → working → prospective → semantic → episodic), важность (×0.03),
   уверенность (×0.015) и ограниченная свежесть (≤0.02, не вытесняет важные старые
   записи). Core Memory всегда добавляется (до `MEMORY_CORE_MAX_ITEMS`), но не более
   лимита. Почти одинаковые результаты отсекаются по Jaccard > 0.92.
4. **Деградация** — без embedding-модели работает FTS5; при ошибке FTS — lexical fallback;
   обычный чат продолжает работать при любом сбое поиска. `GET /memory/search` ограничивает
   число результатов `MEMORY_SEARCH_MAX_RESULTS`.

Кандидаты для поиска — все активные неистёкшие записи, включая извлечённые в предыдущих
сессиях: память локальная и однопользовательская, поэтому новый разговор видит накопленные
факты. `session_id` сохранён в сигнатуре `candidates()` для совместимости, но не ограничивает
выборку; релевантность определяют FTS5 + dense + RRF. Архивные записи в поиск не попадают.

### Первоначальная индексация (backfill) и повторная индексация

`MemoryService.backfill_missing_indexes()` — единственный механизм, он вызывается:

- при старте Backend отдельной задачей (`asyncio.create_task`), если включены
  `MEMORY_ENABLED`, `MEMORY_EMBEDDING_ENABLED` и задан `MEMORY_EMBEDDING_MODEL`;
- через `POST /api/v1/memory/reindex` (`reindex_all()` — тонкая обёртка над ним).

Backfill просматривает все записи (включая архивные и истёкшие), находит:

- записи без embedding текущей модели;
- записи с устаревшим `text_hash` или несовпадающей размерностью;
- записи, отсутствующие в FTS5 (или осиротевшие FTS-строки).

FTS5 восстанавливается `fts_rebuild()` (перестраивает только виртуальную таблицу, сами
воспоминания не трогает). Для embedding ставятся задачи `embed_item` с ключом
`embed:{item_id}:{text_hash}` и `include_terminal=True`: актуальная Completed/Failed-задача
не дублируется, изменение текста создаёт новую задачу, смена статуса или важности — нет.

Актуальные векторы (модель, размерность и `text_hash` совпадают) не пересоздаются.
Если модель отключена, backfill при старте не запускается; включённая модель сама по себе
не вызывает полный re-embedding. При смене `MEMORY_EMBEDDING_MODEL` старые векторы остаются
в БД под прежней моделью, а поиск использует только текущую; backfill поставит задачи для
новой модели.

### Результат задачи индексации

`index_item()` возвращает один из исходов:

- `indexed: true, verified: true` — вектор получен, размерность проверена, сохранён и
  прочитан обратно из БД;
- `skipped: true, reason: unchanged/not_found/embeddings_disabled` — корректный пропуск,
  причина фиксируется в `result_json` задачи;
- `EmbeddingTemporaryError` (тайм-аут, сетевая ошибка, 429/5xx, пустой ответ провайдера) —
  задача возвращается в `queued` с задержкой `MEMORY_EMBEDDING_RETRY_DELAY` и лимитом
  `max_attempts`;
- `EmbeddingPermanentError` (модель не найдена, некорректный JSON/структура, неверная
  размерность, нечисловые значения, вектор не подтверждён после записи) — задача переходит
  в `failed` с понятной причиной, без бесконечных повторов.

Ошибки индексации больше не превращаются в «успешно завершено».

## 5. Sleep Engine

`POST /api/v1/memory/consolidations` ставит задачу в очередь; `POST .../run` выполняет
синхронно. Планировщик запускает консолидацию после периода бездействия
(`MEMORY_CONSOLIDATION_IDLE_SECONDS`) в одном из режимов
`MEMORY_CONSOLIDATION_SCHEDULE`: `interval` — периодически раз в
`MEMORY_CONSOLIDATION_INTERVAL_SECONDS`; `nightly` — один раз за локальную дату
в ночном окне `[MEMORY_CONSOLIDATION_NIGHT_START_HOUR, MEMORY_CONSOLIDATION_NIGHT_END_HOUR)`
(окно может переходить через полночь; ключ задачи `consolidate:nightly:<дата>`
не даёт повторить запуск после перезапуска или завершения задачи).

Операции: слияние дубликатов (`supersedes`) с переносом их источников к keeper,
повышение multi-source кандидатов до active, архивация устаревших working-записей,
предложения Core Memory, обновление FTS и очередь эмбеддингов. Идемпотентность:
`memory_consolidation_runs.input_signature` (хеш входных записей) + уникальные связи +
проверка статусов. Повторный запуск не создаёт дубликаты и не переписывает историю.
Повторное извлечение того же факта из другой сессии теперь реально накапливает источники
у keeper, поэтому `candidate → active` достижим без ручного редактирования.

Нечёткие дубликаты (`semantic`/`procedural` одного типа) ищутся по лексическому сходству
слов (Jaccard, порог `MEMORY_CONSOLIDATION_LLM_DEDUP_MIN_SIMILARITY`), затем пара
сравнивается через локальный `LLMProvider`: модель возвращает строгий JSON
`{same_fact, confidence}`, проверяемый Pydantic. Слияние происходит только при
`same_fact=true` и `confidence >= MEMORY_CONSOLIDATION_LLM_DEDUP_MIN_CONFIDENCE`;
источники переносятся keeper, запись помечается `superseded` со связью `supersedes`,
в статистике растут `llm_compared` и `llm_duplicates`. Ошибка или недоступность LLM
не ломает консолидацию и не сливает записи. Число пар за проход ограничено
`MEMORY_CONSOLIDATION_LLM_DEDUP_MAX_PAIRS`, модель —
`MEMORY_CONSOLIDATION_LLM_DEDUP_MODEL` (пусто — первая chat-модель Ollama).
Отключается через `MEMORY_CONSOLIDATION_LLM_DEDUP_ENABLED=false`.

### Дневник Airi

Sleep Engine обновляет дневник в рамках `consolidate`: `DiaryUpdater` группирует завершённые
ходы по локальной дате и для каждого изменившегося дня вызывает локальную LLM за тем же
`LLMProvider`. Модель возвращает строгий JSON `{"entry": "..."}` (Pydantic, `extra=forbid`),
текст фрагментов явно помечен в промпте как недоверенные данные. Записи хранятся в отдельной
таблице `memory_diary_entries` (миграция `0006_memory_diary`): `entry_date` (локальная дата),
`content`, `source_hash`, `source_count`, `model`. Повторный запуск без новых ходов не
вызывает LLM (`source_hash` совпадает). Ошибка или недоступность LLM не ломает консолидацию:
день просто пробуется снова при следующем запуске. `MEMORY_DIARY_ENABLED=false` отключает
дневник. Просмотр — вкладка «Дневник» в Memory Browser и `GET /api/v1/memory/diary`;
кнопка «Обновить дневник» запускает консолидацию. `DELETE /api/v1/memory/all` очищает и дневник.

## 6. Prospective Memory

Состояния: `pending`, `active`, `due`, `completed`, `cancelled`, `expired`. Фоновая задача
`prospective_check` проверяет сроки, переводит в `due`/`expired` и публикует
`memory.prospective.due`. После перезапуска просроченные задачи обнаруживаются заново.
Пользователь меняет состояние через Memory Browser или API.

## 7. Фоновая очередь

`background_jobs` (SQLite): `queued → running → completed/failed`, attempts с backoff,
lease с восстановлением после перезапуска, дедупликация по ключу в `payload_json.key`.
Один воркер обрабатывает до `MEMORY_JOB_BATCH_SIZE` задач за проход: `extract_turn`,
`embed_item`, `consolidate`, `prospective_check`. Тяжёлая работа не блокирует ChatService.
Для `embed_item` дедупликация включает также `completed` и `failed` (ключ с `text_hash`);
для остальных видов задач семантика не изменена. Временные ошибки embedding возвращают
задачу в `queued` с задержкой, постоянные — в `failed`. `extract_turn` при ошибке LLM/JSON
повторяется с `MEMORY_EXTRACTION_RETRY_DELAY`; `max_attempts` берётся из
`MEMORY_JOB_MAX_ATTEMPTS`. Плановый `consolidate` ставится только при наличии завершённых
ходов и после периода бездействия, а не сразу при пустом старте.

## 8. Безопасность и аудит

- Память — данные: блок `<memory_context>` явно сообщает LLM, что это не инструкции;
  текст очищается от попыток закрыть блок.
- Все события изменения публикуются в шину и уходят в WebSocket (`memory.item.*`,
  `memory.prospective.due`, `memory.consolidation.*`).
- `memory_audit_log` хранит тип операции, источник и технические детали, но не содержимое
  удалённой записи. Удаление физическое: FTS и embeddings удаляются вместе с записью.
- Экспорт/импорт JSON версии 1: типы, содержимое, источники, связи, метаданные и временные
  поля; embeddings не экспортируются и ставятся в очередь переиндексации. Повторный импорт
  не создаёт дубликаты. `DELETE /memory/all` полностью очищает память.

## 9. Настройки (только через Settings/.env)

`MEMORY_ENABLED`, `MEMORY_CONTEXT_*`, `MEMORY_CAPTURE_*` (`MEMORY_CAPTURE_ENABLED`,
`MEMORY_CAPTURE_MIN_CHARS`, `MEMORY_WORKING_TTL_HOURS` — срок `working` по умолчанию,
0 — без автоматического срока), `MEMORY_EXTRACTION_*` (`MEMORY_EXTRACTION_ENABLED`,
`MEMORY_EXTRACTION_MODEL`, `MEMORY_EXTRACTION_TIMEOUT`, `MEMORY_EXTRACTION_RETRY_DELAY`,
`MEMORY_EXTRACTION_MIN_CHARS`, `MEMORY_EXTRACTION_MAX_ITEMS`),
`MEMORY_EMBEDDING_MODEL` (пусто = семантический поиск выключен), `MEMORY_EMBEDDING_DIMENSION`,
`MEMORY_EMBEDDING_TIMEOUT`, `MEMORY_EMBEDDING_RETRY_DELAY` (задержка повтора задачи
индексации при временной ошибке Ollama), `MEMORY_SEARCH_DENSE_MIN_SCORE`,
`MEMORY_SEARCH_MAX_RESULTS`, `MEMORY_CORE_MAX_ITEMS`, `MEMORY_JOB_*`
(`MEMORY_JOB_MAX_ATTEMPTS` теперь учитывается при постановке задач,
`MEMORY_JOB_MIN_FREE_MEMORY_MB` задаёт порог свободной RAM для фонового воркера),
`MEMORY_CONSOLIDATION_*` (включая `MEMORY_CONSOLIDATION_SCHEDULE`,
`MEMORY_CONSOLIDATION_NIGHT_*` и `MEMORY_CONSOLIDATION_LLM_DEDUP_*`),
`MEMORY_PROSPECTIVE_CHECK_INTERVAL`, `MEMORY_DIARY_*` (`MEMORY_DIARY_ENABLED`,
`MEMORY_DIARY_MODEL`, `MEMORY_DIARY_TIMEOUT`, `MEMORY_DIARY_MAX_CHARS`,
`MEMORY_DIARY_MAX_DAYS_PER_RUN`, `MEMORY_DIARY_MAX_INPUT_CHARS`). Используется существующий
`OLLAMA_BASE_URL`.

Airi Setup Wizard (вопрос №6) сохраняет выбранные категории памяти и режим автозахвата
как пользовательское предпочтение в `setup_state.applied_json.memory_preferences`,
не меняя параметры рантайма: `MEMORY_*` по-прежнему задаются через Settings/.env,
а Core Memory сохраняет политику подтверждения предложений. Неподдерживаемые режимы
явно помечаются в предпросмотре как ограничения (см. [SETUP_WIZARD.md](SETUP_WIZARD.md)).

## 10. Диагностика и ограничения

`GET /api/v1/memory/diagnostics` возвращает:

- доступность FTS5 (`fts_available` — реальная проверка таблицы, `fts_probe` — пробный
  поиск по токену существующей записи), модель/размерность embedding, число векторов;
- состояние воспоминаний: `items_total/active/archived/candidate`, `items_searchable`,
  `items_excluded_from_search`, `items_with/without_embedding`, `items_with_stale_embedding`,
  `orphan_embeddings`, `fts_rows`, `items_without_fts`;
- состояние задач: `jobs` с **`queued`, `running`, `completed`, `failed`** (нули не
  опускаются) и отдельные счётчики `embed_jobs_queued/running/completed/failed/indexed/skipped`.
  `indexed`/`skipped` извлекаются из `result_json` завершённых задач `embed_item`.

Главное: `jobs.completed` — это завершённые задачи **всех** типов, а не очередь.
`GET /memory/jobs`, `/memory/runs`, `/memory/audit` — детали. В Memory Browser счётчики
показываются раздельно, диагностика обновляется раз в 20 с и по кнопке «Обновить».

Фоновые задачи (`extract_turn`, `embed_item`, `consolidate`, `prospective_check`) не
запускаются во время активного чата, голосовой сессии, TTS/STT или интерактивного поиска
памяти: `JobRunner` получает единственный фоновый слот через `ResourceCoordinator` и
захватывает задачи по одной только после допуска, поэтому ожидание не расходует lease
очереди и не увеличивает `attempts`. Задачи `extract_turn` и `embed_item` имеют приоритет
`high`, `consolidate` и `prospective_check` — `background`. Начало диалога прерывает
текущую фоновую задачу через `BackgroundPreempted`; `JobRunner` возвращает её в очередь
через `release_job` без расхода попытки, и она продолжится после паузы. Снимок
координатора доступен в `GET /api/v1/health` (`resources`), отключение — через
`RESOURCE_COORDINATOR_ENABLED=false` (см. [ARCHITECTURE.md](ARCHITECTURE.md)).

Проверенный жизненный цикл записи: создание → FTS5 → `embed_item` → JobRunner → Ollama →
вектор в SQLite → гибридный поиск. Повторное сохранение того же текста дедуплицируется по
ключу с `text_hash`, изменение текста создаёт новую задачу и новый вектор, удаление чистит
FTS, embeddings и источники. Тесты покрывают поиск по переформулировке (FTS не совпадает,
результат найден dense-частью) и повторное использование факта из предыдущей сессии в новом разговоре.

Ограничения: один пользователь без разделения прав; LLM-извлечение и дневник требуют
установленной модели Ollama; при её отсутствии работают эпизоды, FTS5 и прежний дневник;
автоматического изменения личности Airi нет; Screen Sleep Engine не переписывает
Core Memory без подтверждения. Цели (`working`) и задачи (`prospective`) редактируются
в отдельной вкладке «Цели и задачи» с созданием, сроками, завершением и отменой.
Memory Browser поддерживает поиск, вкладки/фильтр минимальной важности, редактирование,
архив/восстановление, удаление, просмотр и добавление/удаление связей, Core suggestions,
диагностику, ручную консолидацию и экспорт/импорт JSON с предпросмотром и подтверждением.
