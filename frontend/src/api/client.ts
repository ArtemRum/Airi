import type {
  Conversation,
  HealthResponse,
  Message,
  AiriProfile,
  ModelInfo,
} from '../types'
import type {
  TranscriptionResponse,
  VoiceProfileCreatedResponse,
  VoiceProfilesResponse,
  VoiceStatus,
} from '../voice/types'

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
  voiceProfiles: () => request<VoiceProfilesResponse>('/voice/profiles'),
  transcribe: (blob: Blob) => {
    const form = new FormData()
    form.append('file', blob, 'speech.wav')
    return request<TranscriptionResponse>('/voice/transcribe', {
      method: 'POST',
      body: form,
    })
  },
}
