import { create } from 'zustand'

import { api, ApiError } from '../api/client'
import {
  EMPTY_ANSWERS,
  normalizeAnswers,
  type SetupAnswers,
  type SetupPreview,
  type SetupStatus,
} from '../components/setup/types'
import { useChatStore } from './useChatStore'

const DRAFT_KEY = 'airi.setup.draft'

export type SetupMode = 'first_run' | 'rerun'

interface LocalDraft {
  answers: SetupAnswers
  step: number
}

function readLocalDraft(): LocalDraft | null {
  try {
    const raw = localStorage.getItem(DRAFT_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw) as Partial<LocalDraft>
    if (!parsed.answers) return null
    return {
      answers: normalizeAnswers(parsed.answers),
      step: typeof parsed.step === 'number' ? Math.max(0, Math.min(9, parsed.step)) : 0,
    }
  } catch {
    return null
  }
}

function writeLocalDraft(draft: LocalDraft | null): void {
  try {
    if (!draft) localStorage.removeItem(DRAFT_KEY)
    else localStorage.setItem(DRAFT_KEY, JSON.stringify(draft))
  } catch {
    // localStorage может быть недоступен; backend остаётся источником истины
  }
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return 'Не удалось выполнить запрос.'
}

interface SetupState {
  status: SetupStatus | null
  answers: SetupAnswers
  step: number // 0 — приветствие, 1..9 — вопросы, 10 — результат
  open: boolean
  mode: SetupMode
  preview: SetupPreview | null
  loading: boolean
  saving: boolean
  error: string | null
  notice: string | null
  invitationDismissed: boolean

  load: () => Promise<void>
  openWizard: (mode: SetupMode) => Promise<void>
  closeWizard: () => Promise<void>
  setStep: (step: number) => Promise<void>
  patchAnswer: <K extends keyof SetupAnswers>(section: K, patch: Partial<SetupAnswers[K]>) => void
  setFreeDescription: (text: string) => void
  saveDraft: () => Promise<void>
  clearDraft: () => Promise<void>
  loadPreview: () => Promise<void>
  apply: () => Promise<boolean>
  skip: () => Promise<void>
  dismissInvitation: () => void
  clearError: () => void
}

export const useSetupStore = create<SetupState>((set, get) => ({
  status: null,
  answers: structuredClone(EMPTY_ANSWERS),
  step: 0,
  open: false,
  mode: 'first_run',
  preview: null,
  loading: false,
  saving: false,
  error: null,
  notice: null,
  invitationDismissed: false,

  load: async () => {
    set({ loading: true, error: null })
    try {
      const status = await api.setupStatus()
      set({ status, loading: false })
    } catch (error) {
      // Незавершённый опрос и сбой API не блокируют обычный чат.
      set({ loading: false, error: errorMessage(error) })
    }
  },

  openWizard: async (mode) => {
    let status = get().status
    if (!status) {
      await get().load()
      status = get().status
    }
    const local = readLocalDraft()
    const base = status?.draft ?? status?.applied ?? status?.suggested_answers
    const answers = normalizeAnswers(base ?? local?.answers)
    const step =
      mode === 'rerun'
        ? 1
        : status?.has_draft
          ? Math.max(0, Math.min(9, status.draft_step || local?.step || 1))
          : local && status?.status !== 'completed'
            ? local.step
            : 0
    set({ mode, answers, step, open: true, preview: null, error: null, notice: null })
  },

  closeWizard: async () => {
    if (get().step >= 1 && get().step <= 9) {
      await get().saveDraft()
    }
    set({ open: false })
  },

  setStep: async (step) => {
    const clamped = Math.max(0, Math.min(10, step))
    set({ step: clamped, preview: null, error: null })
    if (clamped >= 1 && clamped <= 9) {
      await get().saveDraft()
    }
  },

  patchAnswer: (section, patch) => {
    const current = get().answers
    const nextSection = { ...(current[section] as object), ...(patch as object) }
    const answers = { ...current, [section]: nextSection } as SetupAnswers
    set({ answers })
    writeLocalDraft({ answers, step: Math.min(9, Math.max(1, get().step)) })
  },

  setFreeDescription: (text) => {
    const answers = { ...get().answers, free_description: text }
    set({ answers })
    writeLocalDraft({ answers, step: Math.min(9, Math.max(1, get().step)) })
  },

  saveDraft: async () => {
    const { answers, step } = get()
    writeLocalDraft({ answers, step: Math.min(9, Math.max(1, step)) })
    set({ saving: true })
    try {
      const status = await api.saveSetupDraft(answers, Math.min(9, Math.max(0, step)))
      set({ status, saving: false, notice: null })
    } catch (error) {
      set({
        saving: false,
        notice: `Черновик сохранён локально: ${errorMessage(error)}`,
      })
    }
  },

  clearDraft: async () => {
    try {
      const status = await api.clearSetupDraft()
      writeLocalDraft(null)
      set({ status, answers: normalizeAnswers(status.suggested_answers), step: 1, preview: null })
    } catch (error) {
      set({ error: errorMessage(error) })
    }
  },

  loadPreview: async () => {
    set({ loading: true, error: null })
    try {
      const preview = await api.previewSetup(get().answers)
      set({ preview, loading: false })
    } catch (error) {
      set({ preview: null, loading: false, error: errorMessage(error) })
    }
  },

  apply: async () => {
    set({ saving: true, error: null })
    try {
      const result = await api.applySetup(get().answers)
      const status = await api.setupStatus()
      writeLocalDraft(null)
      set({
        status,
        preview: result.preview,
        saving: false,
        open: false,
        error: null,
        notice: 'Настройки Airi сохранены и применены.',
      })
      await useChatStore.getState().refreshProfile()
      return true
    } catch (error) {
      set({ saving: false, error: errorMessage(error) })
      return false
    }
  },

  skip: async () => {
    try {
      const status = await api.skipSetup()
      set({ status, open: false, error: null })
    } catch (error) {
      set({ error: errorMessage(error) })
    }
  },

  dismissInvitation: () => set({ invitationDismissed: true }),
  clearError: () => set({ error: null }),
}))
