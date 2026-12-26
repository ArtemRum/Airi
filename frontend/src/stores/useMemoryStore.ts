import { create } from 'zustand'

import { api, ApiError } from '../api/client'
import type {
  MemoryAudit,
  MemoryContextItem,
  MemoryContextPreview,
  MemoryCreatePayload,
  MemoryDiagnostics,
  MemoryDiaryEntry,
  MemoryImportResult,
  MemoryItem,
  MemoryItemDetail,
  MemoryJob,
  MemoryRun,
  MemorySuggestion,
  MemoryUpdatePayload,
} from '../memory/types'

export interface MemoryImportPreview {
  data: Record<string, unknown>
  items: number
  relations: number
}

export type MemoryTab =
  | 'overview'
  | 'goals'
  | 'diary'
  | 'episodic'
  | 'semantic'
  | 'working'
  | 'procedural'
  | 'prospective'
  | 'core'
  | 'archived'
  | 'candidates'

function message(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message
  return 'Неизвестная ошибка памяти.'
}

// Защита от параллельных запросов диагностики при периодическом опросе.
let diagnosticsInFlight = false

function fromContext(item: MemoryContextItem): MemoryItem {
  return {
    id: item.id,
    kind: item.kind,
    title: item.title,
    content: item.content,
    summary: null,
    importance: item.importance,
    confidence: item.confidence,
    status: 'active',
    created_at: '',
    updated_at: '',
    occurred_at: null,
    last_accessed_at: null,
    expires_at: null,
    session_id: null,
    metadata: { tags: [], details: item.details },
  }
}

interface MemoryState {
  open: boolean
  tab: MemoryTab
  query: string
  minImportance: number
  items: MemoryItem[]
  selected: MemoryItemDetail | null
  suggestions: MemorySuggestion[]
  diagnostics: MemoryDiagnostics | null
  diagnosticsLoading: boolean
  diagnosticsError: string | null
  jobs: MemoryJob[]
  audit: MemoryAudit[]
  runs: MemoryRun[]
  diary: MemoryDiaryEntry[]
  contextPreview: MemoryContextPreview | null
  contextLoading: boolean
  loading: boolean
  busy: boolean
  error: string | null
  notice: string | null
  importPreview: MemoryImportPreview | null
  setOpen: (open: boolean) => void
  setTab: (tab: MemoryTab) => void
  setQuery: (query: string) => void
  setMinImportance: (value: number) => void
  clearError: () => void
  load: () => Promise<void>
  search: () => Promise<void>
  select: (id: string) => Promise<void>
  create: (payload: MemoryCreatePayload) => Promise<boolean>
  update: (id: string, payload: MemoryUpdatePayload) => Promise<boolean>
  remove: (id: string) => Promise<boolean>
  archive: (id: string) => Promise<boolean>
  restore: (id: string) => Promise<boolean>
  setProspectiveState: (id: string, state: string) => Promise<boolean>
  addRelation: (
    id: string,
    payload: { target_id: string; relation_type: string; confidence?: number },
  ) => Promise<boolean>
  deleteRelation: (relationId: string) => Promise<boolean>
  exportMemory: () => Promise<Record<string, unknown> | null>
  prepareImport: (data: unknown) => boolean
  confirmImport: () => Promise<MemoryImportResult | null>
  cancelImport: () => void
  loadSuggestions: () => Promise<void>
  resolveSuggestion: (id: string, accept: boolean) => Promise<void>
  loadDiagnostics: () => Promise<void>
  consolidate: () => Promise<void>
  runConsolidation: () => Promise<void>
  reindex: () => Promise<void>
  forgetAll: () => Promise<boolean>
  previewContext: (sessionId: string, query: string) => Promise<void>
  clearContextPreview: () => void
}

export const useMemoryStore = create<MemoryState>((set, get) => ({
  open: false,
  tab: 'overview',
  query: '',
  minImportance: 0,
  items: [],
  selected: null,
  suggestions: [],
  diagnostics: null,
  diagnosticsLoading: false,
  diagnosticsError: null,
  jobs: [],
  audit: [],
  runs: [],
  diary: [],
  contextPreview: null,
  contextLoading: false,
  loading: false,
  busy: false,
  error: null,
  notice: null,
  importPreview: null,

  setOpen: (open) => set({ open, ...(open ? {} : { importPreview: null }) }),
  setTab: (tab) => {
    set({ tab, selected: null, notice: null })
    void get().load()
  },
  setQuery: (query) => set({ query }),
  setMinImportance: (value) => {
    set({ minImportance: Math.max(0, Math.min(1, value)) })
    void get().load()
  },
  clearError: () => set({ error: null }),

  load: async () => {
    set({ loading: true, error: null })
    try {
      const tab = get().tab
      let items: MemoryItem[]
      if (tab === 'diary') {
        const diary = await api.memoryDiary()
        set({ diary, items: [], loading: false })
        return
      }
      if (tab === 'core') {
        items = await api.memoryCore()
      } else if (tab === 'prospective') {
        items = await api.memoryProspective()
      } else {
        const params = new URLSearchParams({ limit: '100' })
        if (tab === 'goals') {
          // Отдельный раздел целей (working) и задач (prospective).
          params.set('limit', '200')
          params.append('kind', 'working')
          params.append('kind', 'prospective')
        } else if (tab === 'archived') params.set('status', 'archived')
        else if (tab === 'candidates') params.set('status', 'candidate')
        else if (tab !== 'overview') params.set('kind', tab)
        const minImportance = get().minImportance
        if (minImportance > 0 && tab !== 'goals') {
          params.set('min_importance', minImportance.toFixed(2))
        }
        items = await api.memoryList(params)
      }
      set({ items, loading: false })
    } catch (error) {
      set({ loading: false, error: message(error) })
    }
  },

  search: async () => {
    const query = get().query.trim()
    if (!query) {
      await get().load()
      return
    }
    set({ loading: true, error: null })
    try {
      const found = await api.memorySearch(query)
      set({ items: found.map(fromContext), loading: false })
    } catch (error) {
      set({ loading: false, error: message(error) })
    }
  },

  select: async (id) => {
    set({ error: null })
    try {
      set({ selected: await api.memoryGet(id) })
    } catch (error) {
      set({ error: message(error) })
    }
  },

  create: async (payload) => {
    set({ busy: true, error: null })
    try {
      const created = await api.memoryCreate(payload)
      set({ busy: false, selected: await api.memoryGet(created.id) })
      await get().load()
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  update: async (id, payload) => {
    set({ busy: true, error: null })
    try {
      await api.memoryUpdate(id, payload)
      set({ busy: false, selected: await api.memoryGet(id) })
      await get().load()
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  remove: async (id) => {
    set({ busy: true, error: null })
    try {
      await api.memoryDelete(id)
      set({ busy: false, selected: null })
      await get().load()
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  archive: async (id) => {
    set({ busy: true, error: null })
    try {
      await api.memoryArchive(id)
      set({ busy: false, selected: null })
      await get().load()
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  restore: async (id) => {
    set({ busy: true, error: null })
    try {
      await api.memoryRestore(id)
      set({ busy: false, selected: null })
      await get().load()
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  setProspectiveState: async (id, state) => {
    set({ busy: true, error: null })
    try {
      const updated = await api.memorySetProspective(id, state)
      set({ busy: false, selected: { ...(get().selected ?? ({} as MemoryItemDetail)), ...updated } })
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  addRelation: async (id, payload) => {
    set({ busy: true, error: null, notice: null })
    try {
      await api.memoryAddRelation(id, payload)
      set({ busy: false, selected: await api.memoryGet(id), notice: 'Связь добавлена.' })
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  deleteRelation: async (relationId) => {
    set({ busy: true, error: null, notice: null })
    try {
      await api.memoryDeleteRelation(relationId)
      const selectedId = get().selected?.id
      const selected = selectedId ? await api.memoryGet(selectedId) : null
      set({ busy: false, selected, notice: 'Связь удалена.' })
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  exportMemory: async () => {
    set({ busy: true, error: null, notice: null })
    try {
      const data = await api.memoryExport()
      const count = Array.isArray(data.items) ? data.items.length : 0
      set({ busy: false, notice: `Экспортировано записей: ${count}.` })
      return data
    } catch (error) {
      set({ busy: false, error: message(error) })
      return null
    }
  },

  prepareImport: (data) => {
    set({ error: null, notice: null })
    if (
      typeof data !== 'object' ||
      data === null ||
      (data as Record<string, unknown>).version !== 1 ||
      !Array.isArray((data as Record<string, unknown>).items)
    ) {
      set({ error: 'Неподдерживаемый формат импорта: нужен JSON версии 1 с массивом items.' })
      return false
    }
    const raw = data as Record<string, unknown>
    const items = raw.items as unknown[]
    let relations = 0
    for (const entry of items) {
      if (typeof entry === 'object' && entry !== null) {
        const rels = (entry as Record<string, unknown>).relations
        if (Array.isArray(rels)) relations += rels.length
      }
    }
    set({ importPreview: { data: raw, items: items.length, relations } })
    return true
  },

  confirmImport: async () => {
    const preview = get().importPreview
    if (!preview) return null
    set({ busy: true, error: null, notice: null })
    try {
      const result = await api.memoryImport(preview.data)
      set({
        busy: false,
        importPreview: null,
        notice: `Импорт завершён: добавлено ${result.imported}, дубликатов ${result.duplicates}, пропущено ${result.invalid}, связей ${result.relations}.`,
      })
      await get().load()
      await get().loadSuggestions()
      await get().loadDiagnostics()
      return result
    } catch (error) {
      set({ busy: false, error: message(error) })
      return null
    }
  },

  cancelImport: () => set({ importPreview: null }),

  loadSuggestions: async () => {
    try {
      set({ suggestions: await api.memorySuggestions() })
    } catch (error) {
      set({ error: message(error) })
    }
  },

  resolveSuggestion: async (id, accept) => {
    set({ busy: true, error: null })
    try {
      if (accept) await api.memoryAcceptSuggestion(id)
      else await api.memoryRejectSuggestion(id)
      await get().loadSuggestions()
      await get().load()
      set({ busy: false })
    } catch (error) {
      set({ busy: false, error: message(error) })
    }
  },

  loadDiagnostics: async () => {
    if (diagnosticsInFlight) return
    diagnosticsInFlight = true
    set({ diagnosticsLoading: true, diagnosticsError: null })
    try {
      const [diagnostics, jobs, audit, runs] = await Promise.all([
        api.memoryDiagnostics(),
        api.memoryJobs(),
        api.memoryAudit(),
        api.memoryRuns(),
      ])
      set({ diagnostics, jobs, audit, runs })
    } catch (error) {
      const detail = message(error)
      // Ранее загруженную диагностику не затираем: она всё ещё актуальна.
      set({ diagnosticsError: detail, error: detail })
    } finally {
      diagnosticsInFlight = false
      set({ diagnosticsLoading: false })
    }
  },

  consolidate: async () => {
    set({ busy: true, error: null })
    try {
      await api.memoryConsolidate()
      await get().load()
      await get().loadDiagnostics()
      set({ busy: false })
    } catch (error) {
      set({ busy: false, error: message(error) })
    }
  },

  runConsolidation: async () => {
    set({ busy: true, error: null, notice: null })
    try {
      await api.memoryRunConsolidation()
      await get().load()
      await get().loadDiagnostics()
      set({ busy: false, notice: 'Консолидация выполнена.' })
    } catch (error) {
      set({ busy: false, error: message(error) })
    }
  },

  reindex: async () => {
    set({ busy: true, error: null, notice: null })
    try {
      const result = await api.memoryReindex()
      await get().loadDiagnostics()
      const detail = result.detail as Record<string, unknown> | undefined
      const indexed = typeof detail?.indexed === 'number' ? detail.indexed : null
      set({
        busy: false,
        notice:
          indexed === null
            ? 'Переиндексация поставлена в очередь.'
            : `Переиндексировано записей: ${indexed}.`,
      })
    } catch (error) {
      set({ busy: false, error: message(error) })
    }
  },

  forgetAll: async () => {
    set({ busy: true, error: null, notice: null })
    try {
      await api.memoryForgetAll()
      set({ busy: false, selected: null, items: [], notice: 'Вся память удалена.' })
      await get().loadSuggestions()
      await get().loadDiagnostics()
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  previewContext: async (sessionId, query) => {
    const trimmed = query.trim()
    if (!trimmed) return
    set({ contextLoading: true, error: null })
    try {
      const contextPreview = await api.memoryContext(sessionId, trimmed)
      set({ contextPreview, contextLoading: false })
    } catch (error) {
      set({ contextLoading: false, error: message(error) })
    }
  },

  clearContextPreview: () => set({ contextPreview: null }),
}))
