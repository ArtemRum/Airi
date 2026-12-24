import { create } from 'zustand'

import { api, ApiError } from '../api/client'
import { TRAIT_FALLBACKS } from '../persona/types'
import type {
  AdaptationConfig,
  AffectConfig,
  AffectState,
  InitiativeConfig,
  PersonaConfig,
  PersonaHistoryEntry,
  PersonaIdentity,
  PersonaProposal,
  PersonaSection,
  PersonaSnapshot,
  TraitName,
  TraitState,
} from '../persona/types'

function message(error: unknown): string {
  if (error instanceof ApiError || error instanceof Error) return error.message
  return 'Неизвестная ошибка.'
}

function clone<T>(value: T): T {
  return JSON.parse(JSON.stringify(value)) as T
}

function deepEqual(left: unknown, right: unknown): boolean {
  if (left === right) return true
  if (Array.isArray(left) || Array.isArray(right)) {
    if (!Array.isArray(left) || !Array.isArray(right) || left.length !== right.length) return false
    return left.every((item, index) => deepEqual(item, right[index]))
  }
  if (left && right && typeof left === 'object' && typeof right === 'object') {
    const leftKeys = Object.keys(left).sort()
    const rightKeys = Object.keys(right).sort()
    if (leftKeys.length !== rightKeys.length) return false
    return leftKeys.every(
      (key, index) =>
        key === rightKeys[index] &&
        deepEqual((left as Record<string, unknown>)[key], (right as Record<string, unknown>)[key]),
    )
  }
  return false
}

export function isPersonaDirty(config: PersonaConfig | null, draft: PersonaConfig | null): boolean {
  if (!config || !draft) return false
  return !deepEqual(config, draft)
}

function record(value: unknown): Record<string, unknown> {
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : {}
}

function text(value: unknown, fallback = ''): string {
  return typeof value === 'string' ? value : fallback
}

function number(value: unknown, fallback: number): number {
  return typeof value === 'number' && Number.isFinite(value) ? value : fallback
}

function bool(value: unknown, fallback: boolean): boolean {
  return typeof value === 'boolean' ? value : fallback
}

function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === 'string') : []
}

function numbers(value: unknown): Record<string, number> {
  const result: Record<string, number> = {}
  for (const [key, item] of Object.entries(record(value))) {
    if (typeof item === 'number' && Number.isFinite(item)) result[key] = item
  }
  return result
}

// Fallback-значения синхронизированы с backend (policies.py, repository.py).
// Backend остаётся источником истины; эти значения нужны только при неполном ответе API.
const AFFECT_DEFAULTS: AffectState = {
  valence: 0.25,
  arousal: 0.35,
  engagement: 0.6,
  tension: 0.15,
  energy: 0.5,
  updated_at: '',
}

const INITIATIVE_DEFAULTS: InitiativeConfig = {
  level: 'balanced',
  cooldown_seconds: 600,
  max_per_hour: 3,
  paused: false,
  categories: { conversational: true, contextual: true, memory: true, task: false },
}

const ADAPTATION_DEFAULTS: AdaptationConfig = {
  enabled: true,
  mode: 'manual',
  max_change_per_period: 0.05,
  period_days: 7,
}

function affect(value: unknown): AffectState {
  const raw = record(value)
  return {
    valence: number(raw.valence, AFFECT_DEFAULTS.valence),
    arousal: number(raw.arousal, AFFECT_DEFAULTS.arousal),
    engagement: number(raw.engagement, AFFECT_DEFAULTS.engagement),
    tension: number(raw.tension, AFFECT_DEFAULTS.tension),
    energy: number(raw.energy, AFFECT_DEFAULTS.energy),
    updated_at: text(raw.updated_at),
  }
}

function affectConfig(value: unknown): AffectConfig {
  const raw = record(value)
  const baseline = affect({ ...AFFECT_DEFAULTS, ...record(raw.baseline) })
  return {
    enabled: bool(raw.enabled, true),
    decay_rate: number(raw.decay_rate, 0.4),
    transition_limit: number(raw.transition_limit, 0.25),
    min_delta: number(raw.min_delta, 0.01),
    baseline: {
      valence: baseline.valence,
      arousal: baseline.arousal,
      engagement: baseline.engagement,
      tension: baseline.tension,
      energy: baseline.energy,
    },
  }
}

function initiative(value: unknown): InitiativeConfig {
  const raw = record(value)
  const categories = record(raw.categories)
  const level = text(raw.level, INITIATIVE_DEFAULTS.level)
  return {
    level:
      level === 'low' || level === 'balanced' || level === 'high' || level === 'off'
        ? level
        : INITIATIVE_DEFAULTS.level,
    cooldown_seconds: number(raw.cooldown_seconds, INITIATIVE_DEFAULTS.cooldown_seconds),
    max_per_hour: number(raw.max_per_hour, INITIATIVE_DEFAULTS.max_per_hour),
    paused: bool(raw.paused, INITIATIVE_DEFAULTS.paused),
    categories: {
      conversational: bool(categories.conversational, INITIATIVE_DEFAULTS.categories.conversational),
      contextual: bool(categories.contextual, INITIATIVE_DEFAULTS.categories.contextual),
      memory: bool(categories.memory, INITIATIVE_DEFAULTS.categories.memory),
      task: bool(categories.task, INITIATIVE_DEFAULTS.categories.task),
    },
  }
}

function adaptation(value: unknown): AdaptationConfig {
  const raw = record(value)
  const mode = text(raw.mode, ADAPTATION_DEFAULTS.mode)
  return {
    enabled: bool(raw.enabled, ADAPTATION_DEFAULTS.enabled),
    mode: mode === 'auto_small' || mode === 'manual' ? mode : ADAPTATION_DEFAULTS.mode,
    max_change_per_period: number(raw.max_change_per_period, ADAPTATION_DEFAULTS.max_change_per_period),
    period_days: number(raw.period_days, ADAPTATION_DEFAULTS.period_days),
  }
}

function identity(value: unknown): PersonaIdentity {
  const raw = record(value)
  return {
    name: text(raw.name, 'Airi'),
    self_description: text(raw.self_description),
    role: text(raw.role),
    values: strings(raw.values),
    principles: strings(raw.principles),
    boundaries: strings(raw.boundaries),
    quirks: strings(raw.quirks),
    self_concept: text(raw.self_concept),
  }
}

function trait(value: unknown, fallbackTrait?: TraitName): TraitState {
  const raw = record(value)
  const resolved =
    typeof raw.trait === 'string' &&
    TRAIT_FALLBACKS.some((item) => item.trait === raw.trait)
      ? (raw.trait as TraitName)
      : (fallbackTrait ?? 'warmth')
  const preset = TRAIT_FALLBACKS.find((item) => item.trait === resolved)
  const baseline = number(raw.baseline, 0.5)
  const learned = number(raw.learned_adjustment, 0)
  return {
    trait: resolved,
    label: text(raw.label, preset?.label ?? resolved),
    description: text(raw.description, preset?.description ?? ''),
    baseline,
    learned_adjustment: learned,
    effective_value: number(raw.effective_value, Math.min(1, Math.max(0, baseline + learned))),
    locked: bool(raw.locked, false),
    initial_baseline: number(raw.initial_baseline, baseline),
  }
}

function traits(value: unknown): TraitState[] {
  if (!Array.isArray(value)) {
    return TRAIT_FALLBACKS.map((preset) => trait({}, preset.trait))
  }
  const items = value.map((item) => trait(item))
  const seen = new Set(items.map((item) => item.trait))
  return [
    ...items,
    ...TRAIT_FALLBACKS.filter((preset) => !seen.has(preset.trait)).map((preset) =>
      trait({}, preset.trait),
    ),
  ]
}

function proposal(value: unknown): PersonaProposal {
  const raw = record(value)
  const status = text(raw.status, 'pending')
  const traitValue = raw.trait
  return {
    id: text(raw.id),
    kind: text(raw.kind),
    trait:
      typeof traitValue === 'string' && TRAIT_FALLBACKS.some((item) => item.trait === traitValue)
        ? (traitValue as TraitName)
        : null,
    delta: number(raw.delta, 0),
    reason: text(raw.reason),
    sources: strings(raw.sources),
    confidence: number(raw.confidence, 0),
    status:
      status === 'accepted' || status === 'rejected' || status === 'applied' || status === 'pending'
        ? status
        : 'pending',
    created_at: text(raw.created_at),
    resolved_at: typeof raw.resolved_at === 'string' ? raw.resolved_at : null,
  }
}

function historyEntry(value: unknown): PersonaHistoryEntry {
  const raw = record(value)
  return {
    id: text(raw.id),
    entity: text(raw.entity),
    action: text(raw.action),
    source: text(raw.source),
    reason: text(raw.reason),
    created_at: text(raw.created_at),
    before: record(raw.before),
    after: record(raw.after),
  }
}

function snapshot(value: unknown, base: PersonaConfig): PersonaSnapshot {
  const raw = record(value)
  const baseline: Record<string, number> = {}
  const learnedAdjustment: Record<string, number> = {}
  const effective: Record<string, number> = {}
  for (const item of base.traits) {
    baseline[item.trait] = item.baseline
    learnedAdjustment[item.trait] = item.learned_adjustment
    effective[item.trait] = item.effective_value
  }
  const expression = record(raw.expression_context)
  return {
    identity: identity(raw.identity ?? base.identity),
    personality: {
      baseline: { ...baseline, ...numbers(record(raw.personality).baseline) },
      learned_adjustment: {
        ...learnedAdjustment,
        ...numbers(record(raw.personality).learned_adjustment),
      },
      effective_traits: { ...effective, ...numbers(record(raw.personality).effective_traits) },
    },
    affective_state: affect(raw.affective_state ?? base.affect.current),
    expression_context: {
      emotion: text(expression.emotion, 'neutral'),
      intensity: number(expression.intensity, 0.5),
      delivery: text(expression.delivery, 'normal'),
      confidence: number(expression.confidence, 0.5),
    },
    interaction_preferences: text(raw.interaction_preferences),
    initiative_policy: initiative(raw.initiative_policy ?? base.initiative),
    config_version: number(raw.config_version, base.config_version),
  }
}

function config(value: unknown): PersonaConfig {
  const raw = record(value)
  const base = {
    identity: identity(raw.identity),
    traits: traits(raw.traits),
    affect: {
      current: affect(record(raw.affect).current),
      config: affectConfig(record(raw.affect).config),
    },
    initiative: initiative(raw.initiative),
    adaptation: adaptation(raw.adaptation),
    proposals: Array.isArray(raw.proposals) ? raw.proposals.map(proposal) : [],
    history: Array.isArray(raw.history) ? raw.history.map(historyEntry) : [],
    config_version: number(raw.config_version, 0),
    identity_warnings: strings(raw.identity_warnings),
  } as PersonaConfig
  return { ...base, snapshot: snapshot(raw.snapshot, base) }
}

function upsertTrait(items: TraitState[], updated: TraitState): TraitState[] {
  const exists = items.some((item) => item.trait === updated.trait)
  return exists
    ? items.map((item) => (item.trait === updated.trait ? updated : item))
    : [...items, updated]
}

interface PersonaState {
  loaded: boolean
  loading: boolean
  busy: boolean
  error: string | null
  notice: string | null
  config: PersonaConfig | null
  draft: PersonaConfig | null
  section: PersonaSection
  load: () => Promise<void>
  setSection: (section: PersonaSection) => void
  clearNotice: () => void
  updateIdentity: (patch: Partial<PersonaIdentity>) => void
  updateTrait: (trait: TraitName, patch: Partial<Pick<TraitState, 'baseline' | 'locked'>>) => void
  updateAffectConfig: (patch: Partial<AffectConfig>) => void
  updateInitiative: (patch: Partial<InitiativeConfig>) => void
  updateAdaptation: (patch: Partial<AdaptationConfig>) => void
  saveIdentity: () => Promise<boolean>
  saveTraits: () => Promise<boolean>
  saveAffectConfig: () => Promise<boolean>
  saveInitiative: () => Promise<boolean>
  saveAdaptationConfig: () => Promise<boolean>
  resetTraitAdjustment: (trait: TraitName) => Promise<boolean>
  restoreTraitBaseline: (trait: TraitName) => Promise<boolean>
  resetAffectState: () => Promise<boolean>
  resetAllAdjustments: () => Promise<boolean>
  acceptProposal: (id: string) => Promise<boolean>
  rejectProposal: (id: string) => Promise<boolean>
  discardDraft: () => void
}

function mutateBoth(
  state: PersonaState,
  mutate: (saved: PersonaConfig, draft: PersonaConfig) => void,
): Partial<PersonaState> {
  if (!state.config || !state.draft) return {}
  const saved = clone(state.config)
  const draft = clone(state.draft)
  mutate(saved, draft)
  return { config: saved, draft }
}

export const usePersonaStore = create<PersonaState>((set, get) => ({
  loaded: false,
  loading: false,
  busy: false,
  error: null,
  notice: null,
  config: null,
  draft: null,
  section: 'identity',

  load: async () => {
    set({ loading: true, error: null })
    try {
      const loaded = config(await api.persona())
      const current = get()
      // Несохранённый черновик переживает закрытие настроек и повторную загрузку.
      const keepDraft = isPersonaDirty(current.config, current.draft)
      set({
        config: loaded,
        draft: keepDraft && current.draft ? current.draft : clone(loaded),
        loaded: true,
        loading: false,
      })
    } catch (error) {
      set({ loading: false, error: message(error) })
    }
  },

  setSection: (section) => set({ section }),
  clearNotice: () => set({ notice: null }),

  updateIdentity: (patch) =>
    set((state) =>
      state.draft
        ? { draft: { ...state.draft, identity: { ...state.draft.identity, ...patch } } }
        : {},
    ),

  updateTrait: (name, patch) =>
    set((state) =>
      state.draft
        ? {
            draft: {
              ...state.draft,
              traits: state.draft.traits.map((item) =>
                item.trait === name ? { ...item, ...patch } : item,
              ),
            },
          }
        : {},
    ),

  updateAffectConfig: (patch) =>
    set((state) =>
      state.draft
        ? {
            draft: {
              ...state.draft,
              affect: {
                ...state.draft.affect,
                config: {
                  ...state.draft.affect.config,
                  ...patch,
                  baseline: { ...state.draft.affect.config.baseline, ...patch.baseline },
                },
              },
            },
          }
        : {},
    ),

  updateInitiative: (patch) =>
    set((state) =>
      state.draft
        ? {
            draft: {
              ...state.draft,
              initiative: {
                ...state.draft.initiative,
                ...patch,
                categories: { ...state.draft.initiative.categories, ...patch.categories },
              },
            },
          }
        : {},
    ),

  updateAdaptation: (patch) =>
    set((state) =>
      state.draft
        ? { draft: { ...state.draft, adaptation: { ...state.draft.adaptation, ...patch } } }
        : {},
    ),

  saveIdentity: async () => {
    const draft = get().draft
    if (!draft) return false
    set({ busy: true, error: null, notice: null })
    try {
      const saved = identity(await api.patchPersonaIdentity(draft.identity))
      set((state) => ({
        ...mutateBoth(state, (nextSaved, nextDraft) => {
          nextSaved.identity = saved
          nextDraft.identity = clone(saved)
        }),
        busy: false,
        notice: 'Идентичность сохранена.',
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  saveTraits: async () => {
    const state = get()
    if (!state.draft || !state.config) return false
    const changed = state.draft.traits.filter((item) => {
      const saved = state.config?.traits.find((candidate) => candidate.trait === item.trait)
      return saved && (saved.baseline !== item.baseline || saved.locked !== item.locked)
    })
    if (changed.length === 0) {
      set({ notice: 'Несохранённых изменений характера нет.' })
      return true
    }
    set({ busy: true, error: null, notice: null })
    try {
      const updated: TraitState[] = []
      for (const item of changed) {
        const saved = await api.patchPersonaTrait(item.trait, {
          baseline: item.baseline,
          locked: item.locked,
        })
        updated.push(trait(saved, item.trait))
      }
      set((current) => ({
        ...mutateBoth(current, (nextSaved, nextDraft) => {
          for (const item of updated) {
            nextSaved.traits = upsertTrait(nextSaved.traits, item)
            nextDraft.traits = upsertTrait(nextDraft.traits, item)
          }
        }),
        busy: false,
        notice: 'Изменения характера сохранены.',
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  resetTraitAdjustment: async (name) => {
    set({ busy: true, error: null, notice: null })
    try {
      const updated = trait(await api.resetPersonaTrait(name), name)
      set((state) => ({
        ...mutateBoth(state, (saved, draft) => {
          saved.traits = upsertTrait(saved.traits, updated)
          draft.traits = upsertTrait(draft.traits, updated)
        }),
        busy: false,
        notice: 'Приобретённые изменения сброшены.',
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  restoreTraitBaseline: async (name) => {
    set({ busy: true, error: null, notice: null })
    try {
      const updated = trait(await api.restorePersonaTraitBaseline(name), name)
      set((state) => ({
        ...mutateBoth(state, (saved, draft) => {
          saved.traits = upsertTrait(saved.traits, updated)
          draft.traits = upsertTrait(draft.traits, updated)
        }),
        busy: false,
        notice: 'Исходное значение восстановлено.',
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  saveAffectConfig: async () => {
    const draft = get().draft
    if (!draft) return false
    set({ busy: true, error: null, notice: null })
    try {
      const saved = affectConfig(await api.patchPersonaAffectConfig(draft.affect.config))
      set((state) => ({
        ...mutateBoth(state, (nextSaved, nextDraft) => {
          nextSaved.affect.config = saved
          nextDraft.affect.config = clone(saved)
        }),
        busy: false,
        notice: 'Настройки эмоционального состояния сохранены.',
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  saveInitiative: async () => {
    const draft = get().draft
    if (!draft) return false
    set({ busy: true, error: null, notice: null })
    try {
      const saved = initiative(await api.patchPersonaInitiative(draft.initiative))
      set((state) => ({
        ...mutateBoth(state, (nextSaved, nextDraft) => {
          nextSaved.initiative = saved
          nextDraft.initiative = clone(saved)
        }),
        busy: false,
        notice: 'Настройки инициативности сохранены.',
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  saveAdaptationConfig: async () => {
    const draft = get().draft
    if (!draft) return false
    set({ busy: true, error: null, notice: null })
    try {
      const saved = adaptation(await api.patchPersonaAdaptation(draft.adaptation))
      set((state) => ({
        ...mutateBoth(state, (nextSaved, nextDraft) => {
          nextSaved.adaptation = saved
          nextDraft.adaptation = clone(saved)
        }),
        busy: false,
        notice: 'Правила адаптации сохранены.',
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  resetAffectState: async () => {
    set({ busy: true, error: null, notice: null })
    try {
      const current = affect(await api.resetPersonaState())
      set((state) => ({
        ...mutateBoth(state, (saved, draft) => {
          saved.affect.current = current
          draft.affect.current = clone(current)
        }),
        busy: false,
        notice: 'Состояние возвращено к базовому.',
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  resetAllAdjustments: async () => {
    set({ busy: true, error: null, notice: null })
    try {
      const result = await api.resetPersonaAdjustments()
      const updated = traits(await api.personaTraits())
      set((state) => ({
        ...mutateBoth(state, (saved, draft) => {
          saved.traits = clone(updated)
          draft.traits = clone(updated)
        }),
        busy: false,
        notice: `Сброшено приобретённых изменений: ${result.reset_count}.`,
      }))
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  acceptProposal: async (id) => {
    set({ busy: true, error: null, notice: null })
    try {
      const updated = proposal(await api.acceptPersonaProposal(id))
      set((state) => ({
        ...mutateBoth(state, (saved, draft) => {
          saved.proposals = saved.proposals.map((item) => (item.id === id ? updated : item))
          draft.proposals = draft.proposals.map((item) => (item.id === id ? updated : item))
        }),
        busy: false,
        notice: 'Предложение принято.',
      }))
      try {
        const history = (await api.personaHistory()).map(historyEntry)
        set((state) => ({
          ...mutateBoth(state, (saved, draft) => {
            saved.history = history
            draft.history = clone(history)
          }),
        }))
      } catch {
        // История — информационный раздел; основное действие уже выполнено.
      }
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  rejectProposal: async (id) => {
    set({ busy: true, error: null, notice: null })
    try {
      const updated = proposal(await api.rejectPersonaProposal(id))
      set((state) => ({
        ...mutateBoth(state, (saved, draft) => {
          saved.proposals = saved.proposals.map((item) => (item.id === id ? updated : item))
          draft.proposals = draft.proposals.map((item) => (item.id === id ? updated : item))
        }),
        busy: false,
        notice: 'Предложение отклонено.',
      }))
      try {
        const history = (await api.personaHistory()).map(historyEntry)
        set((state) => ({
          ...mutateBoth(state, (saved, draft) => {
            saved.history = history
            draft.history = clone(history)
          }),
        }))
      } catch {
        // История — информационный раздел; основное действие уже выполнено.
      }
      return true
    } catch (error) {
      set({ busy: false, error: message(error) })
      return false
    }
  },

  discardDraft: () =>
    set((state) => ({
      draft: state.config ? clone(state.config) : null,
      notice: 'Несохранённые изменения отменены.',
      error: null,
    })),
}))
