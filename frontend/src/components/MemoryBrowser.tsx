import { useEffect, useRef, useState } from 'react'

import { Icon } from './Icon'
import { GoalsTasksPanel } from './GoalsTasksPanel'
import { MemoryDiaryPanel } from './MemoryDiaryPanel'
import { useMemoryStore, type MemoryTab } from '../stores/useMemoryStore'
import { useChatStore } from '../stores/useChatStore'
import type { MemoryCreatePayload, MemoryItem, MemoryUpdatePayload } from '../memory/types'

const RELATION_TYPES = [
  'related_to',
  'about',
  'part_of',
  'caused_by',
  'contradicts',
  'supersedes',
]

function readFileText(file: File): Promise<string> {
  if (typeof file.text === 'function') return file.text()
  return new Promise((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result ?? ''))
    reader.onerror = () => reject(reader.error ?? new Error('Не удалось прочитать файл'))
    reader.readAsText(file)
  })
}

const TABS: { id: MemoryTab; label: string }[] = [
  { id: 'overview', label: 'Обзор' },
  { id: 'goals', label: 'Цели и задачи' },
  { id: 'diary', label: 'Дневник' },
  { id: 'episodic', label: 'Эпизоды' },
  { id: 'semantic', label: 'Факты' },
  { id: 'working', label: 'Рабочая' },
  { id: 'procedural', label: 'Процедуры' },
  { id: 'prospective', label: 'Задачи' },
  { id: 'core', label: 'Core' },
  { id: 'archived', label: 'Архив' },
  { id: 'candidates', label: 'Кандидаты' },
]

const inputClass =
  'mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-1.5 text-sm text-slate-100'
const secondary =
  'rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-white/5 disabled:opacity-40'
const primary =
  'rounded-lg bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-40'

function KindLabel({ item }: { item: MemoryItem }) {
  return (
    <span className="rounded-full bg-indigo-500/15 px-2 py-0.5 text-[10px] text-indigo-200">
      {item.kind}
    </span>
  )
}

export function MemoryBrowser() {
  const store = useMemoryStore()
  const activeSessionId = useChatStore((state) => state.activeSessionId)
  const [editing, setEditing] = useState(false)
  const [draft, setDraft] = useState('')
  const [importance, setImportance] = useState(0.5)
  const [newContent, setNewContent] = useState('')
  const [showCreate, setShowCreate] = useState(false)
  const [relationTarget, setRelationTarget] = useState('')
  const [relationType, setRelationType] = useState('related_to')
  const importInputRef = useRef<HTMLInputElement>(null)

  useEffect(() => {
    if (!store.open) return
    void store.load()
    void store.loadSuggestions()
    void store.loadDiagnostics()
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [store.open, store.tab])

  useEffect(() => {
    if (!store.open) return
    const interval = window.setInterval(() => {
      void store.loadDiagnostics()
    }, 20_000)
    return () => window.clearInterval(interval)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [store.open])

  useEffect(() => {
    if (!store.selected) return
    setDraft(store.selected.content)
    setImportance(store.selected.importance)
    setEditing(false)
  }, [store.selected])

  if (!store.open) return null

  const selected = store.selected

  const save = async () => {
    if (!selected) return
    const patch: MemoryUpdatePayload = { content: draft, importance }
    if (await store.update(selected.id, patch)) setEditing(false)
  }

  const create = async () => {
    if (!newContent.trim()) return
    const creatable = new Set<MemoryCreatePayload['kind']>([
      'short_term',
      'working',
      'episodic',
      'semantic',
      'procedural',
      'prospective',
      'core',
    ])
    const tab = store.tab as MemoryCreatePayload['kind']
    const payload: MemoryCreatePayload = {
      kind: creatable.has(tab) ? tab : 'semantic',
      content: newContent.trim(),
      importance,
    }
    if (await store.create(payload)) {
      setNewContent('')
      setShowCreate(false)
    }
  }

  const forgetAll = async () => {
    if (!window.confirm('Удалить всю память? Это действие нельзя отменить.')) return
    await store.forgetAll()
  }

  const exportData = async () => {
    const data = await store.exportMemory()
    if (!data) return
    try {
      if (typeof URL.createObjectURL !== 'function') return
      const blob = new Blob([JSON.stringify(data, null, 2)], { type: 'application/json' })
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = 'airi-memory-export.json'
      link.click()
      URL.revokeObjectURL(url)
    } catch {
      // В тестовом/jsdom-окружении скачивание может быть недоступно.
    }
  }

  const handleImportFile = async (file: File | undefined) => {
    if (!file) return
    try {
      const parsed: unknown = JSON.parse(await readFileText(file))
      store.prepareImport(parsed)
    } catch {
      store.prepareImport({})
    }
  }

  return (
    <div
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-3"
      role="dialog"
      aria-label="Управление памятью"
    >
      <div className="flex max-h-[92vh] w-full max-w-5xl flex-col overflow-hidden rounded-2xl border border-white/[0.08] bg-[#0e1118] shadow-2xl">
        <div className="flex items-center gap-3 border-b border-white/[0.06] px-4 py-3">
          <Icon name="brain" className="h-5 w-5 text-indigo-300" />
          <h2 className="text-sm font-medium text-slate-100">Память Airi</h2>
          <input
            value={store.query}
            onChange={(event) => store.setQuery(event.target.value)}
            onKeyDown={(event) => event.key === 'Enter' && void store.search()}
            placeholder="Поиск по памяти (гибридный)"
            aria-label="Поиск по памяти"
            className="ml-2 min-w-[160px] flex-1 rounded-lg border border-white/10 bg-[#0b0d12] px-3 py-1.5 text-xs text-slate-100"
          />
          <button type="button" className={secondary} onClick={() => void store.search()}>
            Найти
          </button>
          <button
            type="button"
            className={secondary}
            onClick={() =>
              activeSessionId && void store.previewContext(activeSessionId, store.query)
            }
            disabled={!store.query.trim() || !activeSessionId || store.contextLoading}
          >
            {store.contextLoading ? 'Контекст…' : 'Контекст'}
          </button>
          <button
            type="button"
            className={secondary}
            onClick={() => void store.consolidate()}
            disabled={store.busy}
          >
            Консолидировать
          </button>
          <button
            type="button"
            className={secondary}
            onClick={() => void exportData()}
            disabled={store.busy}
          >
            Экспорт
          </button>
          <button
            type="button"
            className={secondary}
            onClick={() => importInputRef.current?.click()}
            disabled={store.busy}
          >
            Импорт
          </button>
          <button
            type="button"
            className={secondary}
            onClick={() => void forgetAll()}
            disabled={store.busy}
          >
            Очистить всё
          </button>
          <input
            ref={importInputRef}
            type="file"
            accept="application/json,.json"
            aria-label="Файл импорта памяти"
            className="hidden"
            onChange={(event) => {
              const file = event.target.files?.[0]
              event.target.value = ''
              void handleImportFile(file)
            }}
          />
          <button
            type="button"
            onClick={() => store.setOpen(false)}
            aria-label="Закрыть память"
            className="rounded-lg p-1.5 text-slate-400 hover:bg-white/5"
          >
            <Icon name="close" />
          </button>
        </div>

        <nav aria-label="Разделы памяти" className="flex flex-wrap gap-1 border-b border-white/[0.06] px-3 py-2">
          {TABS.map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => store.setTab(tab.id)}
              aria-pressed={store.tab === tab.id}
              className={`rounded-lg px-2.5 py-1 text-[11px] ${
                store.tab === tab.id
                  ? 'bg-indigo-500/20 text-indigo-100'
                  : 'text-slate-400 hover:bg-white/5'
              }`}
            >
              {tab.label}
            </button>
          ))}
        </nav>

        {store.tab === 'goals' ? (
          <GoalsTasksPanel />
        ) : store.tab === 'diary' ? (
          <MemoryDiaryPanel />
        ) : (
        <div className="flex min-h-0 flex-1">
          <div className="w-72 shrink-0 overflow-y-auto border-r border-white/[0.06] p-2">
            <button
              type="button"
              className={`mb-2 w-full ${secondary}`}
              onClick={() => setShowCreate((value) => !value)}
            >
              {showCreate ? 'Отмена' : '+ Новая запись'}
            </button>
            {showCreate && (
              <div className="mb-3 rounded-lg border border-white/[0.07] p-2">
                <textarea
                  value={newContent}
                  onChange={(event) => setNewContent(event.target.value)}
                  rows={3}
                  maxLength={8000}
                  aria-label="Содержимое новой записи"
                  placeholder="Что запомнить?"
                  className={inputClass}
                />
                <button
                  type="button"
                  className={`mt-2 w-full ${primary}`}
                  onClick={() => void create()}
                  disabled={store.busy || !newContent.trim()}
                >
                  Сохранить
                </button>
              </div>
            )}
            <label className="mb-2 block text-[11px] text-slate-400">
              Важность от: {store.minImportance.toFixed(2)}
              <input
                type="range"
                min={0}
                max={1}
                step={0.1}
                value={store.minImportance}
                onChange={(event) => store.setMinImportance(Number(event.target.value))}
                aria-label="Минимальная важность"
                className="mt-1 w-full accent-indigo-400"
              />
            </label>
            {store.loading && (
              <p role="status" className="p-3 text-[11px] text-slate-400">
                Загружаем память…
              </p>
            )}
            {!store.loading && store.items.length === 0 && (
              <p role="status" className="p-3 text-[11px] text-slate-500">
                В этом разделе пока пусто.
              </p>
            )}
            {store.items.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => void store.select(item.id)}
                className={`mb-1 w-full rounded-lg p-2 text-left ${
                  selected?.id === item.id ? 'bg-white/[0.07]' : 'hover:bg-white/[0.04]'
                }`}
              >
                <span className="flex items-center gap-2">
                  <KindLabel item={item} />
                  <span className="text-[10px] text-slate-500">{item.status}</span>
                </span>
                <span className="mt-1 line-clamp-2 block text-[11px] text-slate-200">
                  {item.title || item.content}
                </span>
                <span className="text-[10px] text-slate-500">
                  важность {item.importance.toFixed(2)} · уверенность {item.confidence.toFixed(2)}
                </span>
              </button>
            ))}
          </div>

          <div className="min-w-0 flex-1 overflow-y-auto p-4">
            {store.error && (
              <p role="alert" className="mb-3 text-[11px] text-rose-300">
                {store.error}
              </p>
            )}
            {store.notice && (
              <p role="status" className="mb-3 text-[11px] text-emerald-300">
                {store.notice}
              </p>
            )}
            {!selected && (
              <p className="text-xs text-slate-500">
                Выберите воспоминание, чтобы увидеть содержимое, источники и связи.
              </p>
            )}
            {selected && (
              <div className="space-y-3">
                <div className="flex items-center gap-2">
                  <KindLabel item={selected} />
                  <span className="text-[11px] text-slate-500">
                    {selected.status} · {selected.created_at.slice(0, 19)}
                  </span>
                </div>
                {editing ? (
                  <textarea
                    value={draft}
                    onChange={(event) => setDraft(event.target.value)}
                    rows={8}
                    maxLength={8000}
                    aria-label="Редактирование содержимого"
                    className={inputClass}
                  />
                ) : (
                  <p className="whitespace-pre-wrap text-sm leading-relaxed text-slate-200">
                    {selected.content}
                  </p>
                )}
                <label className="block text-xs text-slate-400">
                  Важность: {importance.toFixed(2)}
                  <input
                    type="range"
                    min={0}
                    max={1}
                    step={0.05}
                    value={importance}
                    onChange={(event) => setImportance(Number(event.target.value))}
                    className="mt-1 w-full accent-indigo-400"
                    aria-label="Важность"
                  />
                </label>
                <div className="flex flex-wrap gap-2">
                  {editing ? (
                    <button type="button" className={primary} onClick={() => void save()} disabled={store.busy}>
                      Сохранить
                    </button>
                  ) : (
                    <button type="button" className={secondary} onClick={() => setEditing(true)}>
                      Редактировать
                    </button>
                  )}
                  {selected.status === 'archived' ? (
                    <button type="button" className={secondary} onClick={() => void store.restore(selected.id)}>
                      Восстановить
                    </button>
                  ) : (
                    <button type="button" className={secondary} onClick={() => void store.archive(selected.id)}>
                      В архив
                    </button>
                  )}
                  <button type="button" className={secondary} onClick={() => void store.remove(selected.id)}>
                    Удалить
                  </button>
                  {selected.kind === 'prospective' && (
                    <select
                      aria-label="Состояние задачи"
                      value={selected.metadata.details.task_state ?? 'pending'}
                      onChange={(event) => {
                        void store.setProspectiveState(selected.id, event.target.value)
                      }}
                      className="rounded-lg border border-white/10 bg-[#0b0d12] px-2 py-1 text-xs"
                    >
                      {['pending', 'active', 'due', 'completed', 'cancelled', 'expired'].map((state) => (
                        <option key={state} value={state}>
                          {state}
                        </option>
                      ))}
                    </select>
                  )}
                </div>

                <div className="rounded-xl border border-white/[0.07] p-3">
                  <h3 className="text-[11px] uppercase tracking-widest text-slate-500">Источники</h3>
                  {selected.sources.length === 0 && (
                    <p className="mt-1 text-[11px] text-slate-500">Источник не указан.</p>
                  )}
                  {selected.sources.map((source) => (
                    <p key={source.id} className="mt-1 text-[11px] text-slate-300">
                      {source.source_type} · {source.evidence_type} · {source.source_id ?? '—'}
                      {source.source_excerpt && (
                        <span className="block text-slate-500">«{source.source_excerpt.slice(0, 160)}»</span>
                      )}
                    </p>
                  ))}
                </div>
                <div className="rounded-xl border border-white/[0.07] p-3">
                  <h3 className="text-[11px] uppercase tracking-widest text-slate-500">Связи</h3>
                  {selected.relations.length === 0 && (
                    <p className="mt-1 text-[11px] text-slate-500">Связей нет.</p>
                  )}
                  {selected.relations.map((relation) => (
                    <div
                      key={relation.id}
                      className="mt-1 flex items-center justify-between gap-2 text-[11px] text-slate-300"
                    >
                      <span>
                        {relation.relation_type} → {relation.target_item_id.slice(0, 8)}
                        {relation.source_item_id !== selected.id ? ' (входящая)' : ''}
                      </span>
                      <button
                        type="button"
                        className="rounded-md border border-white/10 px-1.5 py-0.5 text-[10px] text-slate-400 hover:bg-white/5 hover:text-rose-200"
                        aria-label={`Удалить связь ${relation.id}`}
                        disabled={store.busy}
                        onClick={() => void store.deleteRelation(relation.id)}
                      >
                        Удалить
                      </button>
                    </div>
                  ))}
                  <div className="mt-3 flex flex-wrap items-center gap-1.5">
                    <select
                      aria-label="Связанная запись"
                      value={relationTarget}
                      onChange={(event) => setRelationTarget(event.target.value)}
                      className="max-w-[200px] rounded-lg border border-white/10 bg-[#0b0d12] px-2 py-1 text-[11px] text-slate-100"
                    >
                      <option value="">Выберите запись…</option>
                      {store.items
                        .filter((item) => item.id !== selected.id)
                        .map((item) => (
                          <option key={item.id} value={item.id}>
                            {(item.title || item.content).slice(0, 40)}
                          </option>
                        ))}
                    </select>
                    <select
                      aria-label="Тип связи"
                      value={relationType}
                      onChange={(event) => setRelationType(event.target.value)}
                      className="rounded-lg border border-white/10 bg-[#0b0d12] px-2 py-1 text-[11px] text-slate-100"
                    >
                      {RELATION_TYPES.map((type) => (
                        <option key={type} value={type}>
                          {type}
                        </option>
                      ))}
                    </select>
                    <button
                      type="button"
                      className={secondary}
                      disabled={!relationTarget || store.busy}
                      onClick={() => {
                        void store.addRelation(selected.id, {
                          target_id: relationTarget,
                          relation_type: relationType,
                          confidence: 1.0,
                        })
                        setRelationTarget('')
                      }}
                    >
                      Добавить связь
                    </button>
                  </div>
                </div>
              </div>
            )}
          </div>
        </div>
        )}

        {store.tab === 'overview' && store.suggestions.length > 0 && (
          <div className="border-t border-white/[0.06] p-3">
            <h3 className="text-[11px] uppercase tracking-widest text-slate-500">
              Предложения Core Memory
            </h3>
            {store.suggestions.map((suggestion) => (
              <div key={suggestion.id} className="mt-2 flex items-center gap-2 text-[11px]">
                <span className="min-w-0 flex-1 truncate text-slate-300">
                  {String(suggestion.payload.content ?? suggestion.id)}
                </span>
                <button
                  type="button"
                  className={secondary}
                  onClick={() => void store.resolveSuggestion(suggestion.id, true)}
                  disabled={store.busy}
                >
                  Принять
                </button>
                <button
                  type="button"
                  className={secondary}
                  onClick={() => void store.resolveSuggestion(suggestion.id, false)}
                  disabled={store.busy}
                >
                  Отклонить
                </button>
              </div>
            ))}
          </div>
        )}

        {store.contextPreview && (
          <div
            role="region"
            aria-label="Предпросмотр контекста памяти"
            className="border-t border-indigo-400/15 bg-indigo-400/[0.05] px-4 py-3"
          >
            <div className="flex items-center gap-2">
              <p className="flex-1 text-xs text-slate-200">
                Контекст для «{store.contextPreview.query}»: записей{' '}
                {store.contextPreview.items.length}, токенов ~{store.contextPreview.estimated_tokens}{' '}
                из {store.contextPreview.token_budget}.
              </p>
              <button
                type="button"
                className={secondary}
                onClick={store.clearContextPreview}
              >
                Закрыть контекст
              </button>
            </div>
            <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap rounded-lg bg-black/30 p-2 text-[11px] text-slate-300">
              {store.contextPreview.prompt_block || 'Контекст пуст.'}
            </pre>
          </div>
        )}

        {store.tab === 'overview' && (store.audit.length > 0 || store.runs.length > 0) && (
          <div className="border-t border-white/[0.06] px-4 py-3">
            <div className="grid gap-3 md:grid-cols-2">
              {store.audit.length > 0 && (
                <div>
                  <h3 className="text-[11px] uppercase tracking-widest text-slate-500">
                    Журнал памяти
                  </h3>
                  <ul className="mt-1 space-y-0.5 text-[11px] text-slate-400">
                    {store.audit.slice(0, 5).map((entry) => (
                      <li key={entry.id}>
                        {entry.action} · {entry.actor} · {entry.created_at.slice(0, 19)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {store.runs.length > 0 && (
                <div>
                  <h3 className="text-[11px] uppercase tracking-widest text-slate-500">
                    Прогоны консолидации
                  </h3>
                  <ul className="mt-1 space-y-0.5 text-[11px] text-slate-400">
                    {store.runs.slice(0, 5).map((run) => (
                      <li key={run.id}>
                        {run.status} · {run.started_at.slice(0, 19)}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
        )}

        {store.importPreview && (
          <div
            role="region"
            aria-label="Предпросмотр импорта памяти"
            className="border-t border-indigo-400/15 bg-indigo-400/[0.05] px-4 py-3"
          >
            <p className="text-xs text-slate-200">
              Импорт памяти: записей {store.importPreview.items}, связей{' '}
              {store.importPreview.relations}. После подтверждения записи добавятся в локальную
              память; дубликаты будут пропущены.
            </p>
            <div className="mt-2 flex flex-wrap gap-2">
              <button
                type="button"
                className={primary}
                disabled={store.busy}
                onClick={() => void store.confirmImport()}
              >
                Подтвердить импорт
              </button>
              <button
                type="button"
                className={secondary}
                disabled={store.busy}
                onClick={store.cancelImport}
              >
                Отменить импорт
              </button>
            </div>
          </div>
        )}

        <div className="border-t border-white/[0.06] px-4 py-2 text-[10px] text-slate-500">
          {store.diagnosticsError && (
            <p role="alert" className="mb-1 text-rose-300">
              Ошибка диагностики: {store.diagnosticsError}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            {store.diagnostics ? (
              <>
                <span>FTS5: {store.diagnostics.fts_available ? 'вкл' : 'выкл'}</span>
                <span>Embeddings: {store.diagnostics.embedding_model || 'выкл'}</span>
                <span>Векторов: {store.diagnostics.vectors}</span>
                <span>Без embeddings: {store.diagnostics.items_without_embedding}</span>
                <span>В очереди: {store.diagnostics.embed_jobs_queued}</span>
                <span>Выполняется: {store.diagnostics.embed_jobs_running}</span>
                <span>Завершено: {store.diagnostics.embed_jobs_completed}</span>
                <span>Ошибки: {store.diagnostics.embed_jobs_failed}</span>
                <span>Индексация: пропущено {store.diagnostics.embed_jobs_skipped}</span>
              </>
            ) : (
              <span>Диагностика памяти недоступна.</span>
            )}
            <button
              type="button"
              className={secondary}
              onClick={() => void store.loadDiagnostics()}
              disabled={store.diagnosticsLoading}
            >
              {store.diagnosticsLoading ? 'Обновляем…' : 'Обновить'}
            </button>
            <button
              type="button"
              className={secondary}
              onClick={() => void store.reindex()}
              disabled={store.busy}
            >
              Переиндексировать
            </button>
            <button
              type="button"
              className={secondary}
              onClick={() => void store.runConsolidation()}
              disabled={store.busy}
            >
              Консолидация сейчас
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
