import type {
  Conversation,
  HealthResponse,
  Message,
  AiriProfile,
  ModelInfo,
} from '../types'
import type {
  TranscriptionResponse,
  VoiceMetrics,
  VoiceProfileCreatedResponse,
  VoiceProfilesResponse,
  VoiceStatus,
  TTSProviderId,
} from '../voice/types'
import type {
  MemoryActionResult,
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
  MemoryRelation,
  MemoryRun,
  MemorySuggestion,
  MemoryUpdatePayload,
} from '../memory/types'
import type {
  SetupAnswers,
  SetupApplyResult,
  SetupPreview,
  SetupStatus,
} from '../components/setup/types'
import type {
  AdaptationConfig,
  AffectConfig,
  AffectState,
  InitiativeConfig,
  PersonaConfig,
  PersonaHistoryEntry,
  PersonaIdentity,
  PersonaProposal,
  TraitName,
  TraitState,
} from '../persona/types'

const BASE_URL = '/api/v1'

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

async function responseError(response: Response, fallback: string): Promise<ApiError> {
  let message = fallback
  try {
    const body = (await response.json()) as {
      detail?: { message?: string } | string
      error?: string
    }
    if (typeof body.detail === 'string') message = body.detail
    else if (body.detail?.message) message = body.detail.message
    else if (typeof body.error === 'string') message = body.error
  } catch {
    // Keep the actionable fallback when the response is not JSON.
  }
  return new ApiError(response.status, message)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const isForm = init?.body instanceof FormData
  const response = await fetch(`${BASE_URL}${path}`, {
    ...init,
    headers: isForm ? init?.headers : { 'Content-Type': 'application/json', ...init?.headers },
  })

  if (!response.ok) {
    let message = `Ошибка сервера (${response.status})`
    try {
      const body = (await response.json()) as { detail?: { message?: string } | string }
      if (typeof body.detail === 'string') message = body.detail
      else if (body.detail?.message) message = body.detail.message
    } catch {
      // оставляем сообщение по умолчанию
    }
    throw new ApiError(response.status, message)
  }

  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

export const api = {
  health: () => request<HealthResponse>('/health'),
  models: () => request<ModelInfo[]>('/models'),
  sessions: () => request<Conversation[]>('/sessions'),
  createSession: (title?: string) =>
    request<Conversation>('/sessions', {
      method: 'POST',
      body: JSON.stringify(title ? { title } : {}),
    }),
  deleteSession: (id: string) => request<void>(`/sessions/${id}`, { method: 'DELETE' }),
  messages: (sessionId: string) => request<Message[]>(`/sessions/${sessionId}/messages`),
  profile: () => request<AiriProfile>('/profile'),
  updateProfile: (payload: Partial<AiriProfile>) =>
    request<AiriProfile>('/profile', {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  previewVoice: async (text: string, speed?: number, volume?: number, profileId = 'standard'): Promise<Blob> => {
    const response = await fetch(`${BASE_URL}/voice/preview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, speed, volume, profile_id: profileId }),
    })
    if (!response.ok) throw await responseError(response, 'Не удалось озвучить фразу.')
    return response.blob()
  },
  designVoice: async (text: string, instruct: string): Promise<Blob> => {
    const response = await fetch(`${BASE_URL}/voice/design/preview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, instruct }),
    })
    if (!response.ok) {
      throw await responseError(response, 'Не удалось сгенерировать образец голоса.')
    }
    return response.blob()
  },
  createVoiceProfile: async (payload: {
    name: string
    description: string
    referenceText: string
    referenceWav: Blob
  }): Promise<VoiceProfileCreatedResponse> => {
    const form = new FormData()
    form.append('name', payload.name)
    form.append('description', payload.description)
    form.append('reference_text', payload.referenceText)
    form.append('file', payload.referenceWav, 'voice-reference.wav')
    const response = await fetch(`${BASE_URL}/voice/profiles`, {
      method: 'POST',
      body: form,
    })
    if (!response.ok) {
      throw await responseError(response, 'Не удалось сохранить голосовой профиль.')
    }
    return (await response.json()) as VoiceProfileCreatedResponse
  },
  voiceStatus: () => request<VoiceStatus>('/voice/status'),
  selectVoiceProvider: (provider: TTSProviderId) =>
    request<VoiceStatus>('/voice/provider', {
      method: 'POST',
      body: JSON.stringify({ provider }),
    }),
  voiceProfiles: () => request<VoiceProfilesResponse>('/voice/profiles'),
  voiceMetrics: () => request<VoiceMetrics>('/voice/metrics'),
  transcribe: (blob: Blob) => {
    const form = new FormData()
    form.append('file', blob, 'speech.wav')
    return request<TranscriptionResponse>('/voice/transcribe', {
      method: 'POST',
      body: form,
    })
  },

  memoryList: (params: URLSearchParams = new URLSearchParams()) =>
    request<MemoryItem[]>(`/memory?${params.toString()}`),
  memorySearch: (query: string, limit = 20) =>
    request<MemoryContextItem[]>(
      `/memory/search?q=${encodeURIComponent(query)}&limit=${limit}`,
    ),
  memoryContext: (sessionId: string, query: string) =>
    request<MemoryContextPreview>(
      `/memory/context?session_id=${encodeURIComponent(sessionId)}&query=${encodeURIComponent(query)}`,
    ),
  memoryGet: (id: string) => request<MemoryItemDetail>(`/memory/${id}`),
  memoryCreate: (payload: MemoryCreatePayload) =>
    request<MemoryItem>('/memory', { method: 'POST', body: JSON.stringify(payload) }),
  memoryUpdate: (id: string, payload: MemoryUpdatePayload) =>
    request<MemoryItem>(`/memory/${id}`, { method: 'PATCH', body: JSON.stringify(payload) }),
  memoryDelete: (id: string) => request<void>(`/memory/${id}`, { method: 'DELETE' }),
  memoryAddRelation: (
    id: string,
    payload: { target_id: string; relation_type: string; confidence?: number },
  ) =>
    request<MemoryRelation>(`/memory/${id}/relations`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  memoryDeleteRelation: (relationId: string) =>
    request<void>(`/memory/relations/${relationId}`, { method: 'DELETE' }),
  memoryArchive: (id: string) => request<MemoryItem>(`/memory/${id}/archive`, { method: 'POST' }),
  memoryRestore: (id: string) => request<MemoryItem>(`/memory/${id}/restore`, { method: 'POST' }),
  memoryCore: () => request<MemoryItem[]>('/memory/core'),
  memoryProspective: () => request<MemoryItem[]>('/memory/prospective'),
  memoryDiary: (limit = 50) => request<MemoryDiaryEntry[]>(`/memory/diary?limit=${limit}`),
  memorySetProspective: (id: string, state: string) =>
    request<MemoryItem>(`/memory/prospective/${id}?state=${state}`, { method: 'PATCH' }),
  memorySuggestions: () => request<MemorySuggestion[]>('/memory/suggestions'),
  memoryAcceptSuggestion: (id: string) =>
    request<MemoryActionResult>(`/memory/suggestions/${id}/accept`, { method: 'POST' }),
  memoryRejectSuggestion: (id: string) =>
    request<MemoryActionResult>(`/memory/suggestions/${id}/reject`, { method: 'POST' }),
  memoryAudit: () => request<MemoryAudit[]>('/memory/audit'),
  memoryJobs: () => request<MemoryJob[]>('/memory/jobs'),
  memoryRuns: () => request<MemoryRun[]>('/memory/runs'),
  memoryDiagnostics: () => request<MemoryDiagnostics>('/memory/diagnostics'),
  memoryConsolidate: () => request<MemoryActionResult>('/memory/consolidations', { method: 'POST' }),
  memoryRunConsolidation: () =>
    request<MemoryActionResult>('/memory/consolidations/run', { method: 'POST' }),
  memoryReindex: () => request<MemoryActionResult>('/memory/reindex', { method: 'POST' }),
  memoryForgetAll: () => request<MemoryActionResult>('/memory/all', { method: 'DELETE' }),
  memoryExport: () => request<Record<string, unknown>>('/memory/export'),
  memoryImport: (data: Record<string, unknown>) =>
    request<MemoryImportResult>('/memory/import', { method: 'POST', body: JSON.stringify(data) }),

  persona: () => request<PersonaConfig>('/persona'),
  patchPersonaIdentity: (payload: Partial<PersonaIdentity>) =>
    request<PersonaIdentity>('/persona/identity', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  personaTraits: () => request<TraitState[]>('/persona/traits'),
  patchPersonaTrait: (
    trait: TraitName,
    payload: Partial<Pick<TraitState, 'baseline' | 'locked'>>,
  ) =>
    request<TraitState>(`/persona/traits/${encodeURIComponent(trait)}`, {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  resetPersonaTrait: (trait: TraitName) =>
    request<TraitState>(`/persona/traits/${encodeURIComponent(trait)}/reset`, { method: 'POST' }),
  restorePersonaTraitBaseline: (trait: TraitName) =>
    request<TraitState>(`/persona/traits/${encodeURIComponent(trait)}/restore-baseline`, {
      method: 'POST',
    }),
  resetPersonaState: () => request<AffectState>('/persona/state/reset', { method: 'POST' }),
  patchPersonaAffectConfig: (payload: Partial<AffectConfig>) =>
    request<AffectConfig>('/persona/affect/config', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  patchPersonaInitiative: (payload: Partial<InitiativeConfig>) =>
    request<InitiativeConfig>('/persona/initiative', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),
  acceptPersonaProposal: (id: string) =>
    request<PersonaProposal>(`/persona/proposals/${encodeURIComponent(id)}/accept`, {
      method: 'POST',
    }),
  rejectPersonaProposal: (id: string) =>
    request<PersonaProposal>(`/persona/proposals/${encodeURIComponent(id)}/reject`, {
      method: 'POST',
    }),
  personaHistory: () => request<PersonaHistoryEntry[]>('/persona/history'),
  resetPersonaAdjustments: () =>
    request<{ reset_count: number }>('/persona/reset-adjustments', { method: 'POST' }),
  // Эндпоинта для адаптации в исходном контракте нет; backend реализует /persona/adaptation/config.
  patchPersonaAdaptation: (payload: Partial<AdaptationConfig>) =>
    request<AdaptationConfig>('/persona/adaptation/config', {
      method: 'PATCH',
      body: JSON.stringify(payload),
    }),

  setupStatus: () => request<SetupStatus>('/setup'),
  saveSetupDraft: (answers: SetupAnswers, step: number) =>
    request<SetupStatus>('/setup/draft', {
      method: 'PATCH',
      body: JSON.stringify({ answers, step }),
    }),
  clearSetupDraft: () => request<SetupStatus>('/setup/draft', { method: 'DELETE' }),
  skipSetup: () => request<SetupStatus>('/setup/skip', { method: 'POST' }),
  previewSetup: (answers: SetupAnswers) =>
    request<SetupPreview>('/setup/preview', {
      method: 'POST',
      body: JSON.stringify({ answers }),
    }),
  applySetup: (answers: SetupAnswers) =>
    request<SetupApplyResult>('/setup', {
      method: 'POST',
      body: JSON.stringify({ answers }),
    }),
}
