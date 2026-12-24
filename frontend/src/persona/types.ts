export type TraitName =
  | 'warmth'
  | 'curiosity'
  | 'playfulness'
  | 'initiative'
  | 'expressiveness'
  | 'directness'
  | 'reflectiveness'
  | 'sociability'

export interface TraitState {
  trait: TraitName
  label: string
  description: string
  baseline: number
  learned_adjustment: number
  effective_value: number
  locked: boolean
  initial_baseline: number
}

export interface AffectState {
  valence: number
  arousal: number
  engagement: number
  tension: number
  energy: number
  updated_at: string
}

export interface AffectConfig {
  enabled: boolean
  decay_rate: number
  transition_limit: number
  min_delta: number
  baseline: {
    valence: number
    arousal: number
    engagement: number
    tension: number
    energy: number
  }
}

export type InitiativeLevel = 'low' | 'balanced' | 'high' | 'off'

export interface InitiativeConfig {
  level: InitiativeLevel
  cooldown_seconds: number
  max_per_hour: number
  paused: boolean
  categories: {
    conversational: boolean
    contextual: boolean
    memory: boolean
    task: boolean
  }
}

export interface AdaptationConfig {
  enabled: boolean
  mode: 'manual' | 'auto_small'
  max_change_per_period: number
  period_days: number
}

export interface PersonaProposal {
  id: string
  kind: string
  trait: TraitName | null
  delta: number
  reason: string
  sources: string[]
  confidence: number
  status: 'pending' | 'accepted' | 'rejected' | 'applied'
  created_at: string
  resolved_at: string | null
}

export interface PersonaHistoryEntry {
  id: string
  entity: string
  action: string
  source: string
  reason: string
  created_at: string
  before: Record<string, unknown>
  after: Record<string, unknown>
}

export interface PersonaIdentity {
  name: string
  self_description: string
  role: string
  values: string[]
  principles: string[]
  boundaries: string[]
  quirks: string[]
  self_concept: string
}

export interface PersonaSnapshot {
  identity: PersonaIdentity
  personality: {
    baseline: Record<string, number>
    learned_adjustment: Record<string, number>
    effective_traits: Record<string, number>
  }
  affective_state: AffectState
  expression_context: {
    emotion: string
    intensity: number
    delivery: string
    confidence: number
  }
  interaction_preferences: string
  initiative_policy: InitiativeConfig
  config_version: number
}

export interface PersonaConfig {
  identity: PersonaIdentity
  traits: TraitState[]
  affect: { current: AffectState; config: AffectConfig }
  initiative: InitiativeConfig
  adaptation: AdaptationConfig
  proposals: PersonaProposal[]
  history: PersonaHistoryEntry[]
  snapshot: PersonaSnapshot
  config_version: number
  identity_warnings: string[]
}

export type PersonaSection =
  | 'identity'
  | 'personality'
  | 'affect'
  | 'initiative'
  | 'adaptation'
  | 'preview'

export const TRAIT_FALLBACKS: { trait: TraitName; label: string; description: string }[] = [
  {
    trait: 'warmth',
    label: 'Теплота',
    description: 'Насколько часто Airi проявляет поддержку и участие.',
  },
  {
    trait: 'curiosity',
    label: 'Любопытство',
    description: 'Насколько живой интерес она проявляет к твоим идеям.',
  },
  {
    trait: 'playfulness',
    label: 'Игривость',
    description: 'Как часто использует лёгкий юмор и игру слов.',
  },
  {
    trait: 'initiative',
    label: 'Инициативность',
    description: 'Готовность первой предложить тему или продолжить разговор.',
  },
  {
    trait: 'expressiveness',
    label: 'Выразительность',
    description: 'Насколько ярко показывает эмоции в речи.',
  },
  {
    trait: 'directness',
    label: 'Прямолинейность',
    description: 'Как прямо она говорит о своём мнении и замечает ошибки.',
  },
  {
    trait: 'reflectiveness',
    label: 'Вдумчивость',
    description: 'Склонность уточнять, размышлять и объяснять подробнее.',
  },
  {
    trait: 'sociability',
    label: 'Общительность',
    description: 'Насколько ей комфортно в диалоге и разговоре на разные темы.',
  },
]
