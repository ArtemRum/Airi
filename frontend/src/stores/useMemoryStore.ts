import { create } from 'zustand'

import { api, ApiError } from '../api/client'
import type {
  MemoryContextItem,
  MemoryCreatePayload,
  MemoryDiagnostics,
  MemoryItem,
  MemoryItemDetail,
  MemoryJob,
  MemorySuggestion,
  MemoryUpdatePayload,
} from '../memory/types'

export type MemoryTab =
  | 'overview'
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
  items: MemoryItem[]
  selected: MemoryItemDetail | null
  suggestions: MemorySuggestion[]
  diagnostics: MemoryDiagnostics | null
  diagnosticsLoading: boolean
  diagnosticsError: string | null
  jobs: MemoryJob[]
  loading: boolean
  busy: boolean
  error: string | null
  setOpen: (open: boolean) => void
  setTab: (tab: MemoryTab) => void
  setQuery: (query: string) => void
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
  loadSuggestions: () => Promise<void>
  resolveSuggestion: (id: string, accept: boolean) => Promise<void>
  loadDiagnostics: () => Promise<void>
  consolidate: () => Promise<void>
}

export const useMemoryStore = create<MemoryState>((set, get) => ({
  open: false,
  tab: 'overview',
  query: '',
  items: [],
  selected: null,
  suggestions: [],
  diagnostics: null,
  diagnosticsLoading: false,
  diagnosticsError: null,
  jobs: [],
  loading: false,
  busy: false,
  error: null,

  setOpen: (open) => set({ open }),
  setTab: (tab) => {
    set({ tab, selected: null })
    void get().load()
  },
  setQuery: (query) => set({ query }),
  clearError: () => set({ error: null }),

  load: async () => {
    set({ loading: true, error: null })
    try {
      const params = new URLSearchParams({ limit: '100' })
      const tab = get().tab
      if (tab === 'archived') params.set('status', 'archived')
      else if (tab === 'candidates') params.set('status', 'candidate')
      else if (tab !== 'overview') params.set('kind', tab)
      const items = await api.memoryList(params)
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
      const [diagnostics, jobs] = await Promise.all([
        api.memoryDiagnostics(),
        api.memoryJobs(),
      ])
      set({ diagnostics, jobs })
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
}))
