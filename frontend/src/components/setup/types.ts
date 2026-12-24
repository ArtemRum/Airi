export interface SetupOption {
  id: string
  label: string
  description: string
  group: string
  capability_id?: string
}

export type CapabilityStatus = 'available' | 'in_development' | 'unsupported'

export interface CapabilityView {
  id: string
  name: string
  description: string
  status: CapabilityStatus
  status_label: string
  related_components: string[]
  availability: string
  requirements: string[]
}

export interface CapabilityGroup {
  id: string
  label: string
  capabilities: string[]
}

export interface SetupCatalog {
  roles: SetupOption[]
  traits: SetupOption[]
  communication_styles: SetupOption[]
  emotion_styles: SetupOption[]
  initiative_levels: SetupOption[]
  initiative_categories: SetupOption[]
  memory_categories: SetupOption[]
  memory_capture_modes: SetupOption[]
  boundary_options: SetupOption[]
  autonomy_options: SetupOption[]
  capability_groups: CapabilityGroup[]
  capabilities: CapabilityView[]
  preferences: Record<string, string[]>
}

export interface RoleAnswers {
  primary: string | null
  secondary: string[]
  custom_description: string
}

export interface PersonalityAnswers {
  selected: string[]
  priority: string[]
  free_text: string
}

export interface CommunicationAnswers {
  styles: string[]
  question_frequency: string | null
  emoji: string | null
  structure: string | null
  explanations: string | null
  long_messages: string | null
}

export interface EmotionAnswers {
  style: string | null
  voice_visual_importance: string | null
}

export interface InitiativeCategoriesAnswers {
  conversational: boolean | null
  contextual: boolean | null
  memory: boolean | null
  task: boolean | null
}

export interface InitiativeAnswers {
  level: string | null
  categories: InitiativeCategoriesAnswers | null
}

export interface MemoryAnswers {
  categories: string[]
  capture_mode: string | null
}

export interface CapabilityAnswers {
  desired_ids: string[]
  priority_ids: string[]
}

export interface BoundariesAnswers {
  choices: string[]
  autonomy: string | null
  require_confirmation: boolean | null
}

export interface SetupAnswers {
  schema_version: 1
  role: RoleAnswers
  personality: PersonalityAnswers
  communication: CommunicationAnswers
  emotion: EmotionAnswers
  initiative: InitiativeAnswers
  memory: MemoryAnswers
  capabilities: CapabilityAnswers
  boundaries: BoundariesAnswers
  free_description: string
}

export type SetupStatusValue = 'not_started' | 'in_progress' | 'completed' | 'skipped'

export interface SetupStatus {
  status: SetupStatusValue
  schema_version: number
  has_draft: boolean
  draft_step: number
  draft: SetupAnswers | null
  applied: SetupAnswers | null
  applied_at: string | null
  updated_at: string | null
  catalog: SetupCatalog
  suggested_answers: SetupAnswers
}

export interface DesiredCapability {
  id: string
  name: string
  status: CapabilityStatus
  status_label: string
  priority: boolean
  source: string
  grants_permission: false
}

export interface SetupPreview {
  schema_version: number
  intro: string
  sections: Record<string, string[]>
  changes: Record<string, unknown>
  capabilities: DesiredCapability[]
  limitations: string[]
  warnings: string[]
}

export interface SetupApplyResult {
  status: 'completed'
  schema_version: number
  applied_at: string
  config_version: number
  idempotent: boolean
  preview: SetupPreview
}

export const EMPTY_ANSWERS: SetupAnswers = {
  schema_version: 1,
  role: { primary: null, secondary: [], custom_description: '' },
  personality: { selected: [], priority: [], free_text: '' },
  communication: {
    styles: [],
    question_frequency: null,
    emoji: null,
    structure: null,
    explanations: null,
    long_messages: null,
  },
  emotion: { style: null, voice_visual_importance: null },
  initiative: { level: null, categories: null },
  memory: { categories: [], capture_mode: null },
  capabilities: { desired_ids: [], priority_ids: [] },
  boundaries: { choices: [], autonomy: null, require_confirmation: null },
  free_description: '',
}

export function normalizeAnswers(value: Partial<SetupAnswers> | null | undefined): SetupAnswers {
  if (!value) return structuredClone(EMPTY_ANSWERS)
  return {
    ...structuredClone(EMPTY_ANSWERS),
    ...value,
    role: { ...EMPTY_ANSWERS.role, ...value.role },
    personality: { ...EMPTY_ANSWERS.personality, ...value.personality },
    communication: { ...EMPTY_ANSWERS.communication, ...value.communication },
    emotion: { ...EMPTY_ANSWERS.emotion, ...value.emotion },
    initiative: { ...EMPTY_ANSWERS.initiative, ...value.initiative },
    memory: { ...EMPTY_ANSWERS.memory, ...value.memory },
    capabilities: { ...EMPTY_ANSWERS.capabilities, ...value.capabilities },
    boundaries: { ...EMPTY_ANSWERS.boundaries, ...value.boundaries },
  }
}
