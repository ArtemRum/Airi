import type {
  Conversation,
  HealthResponse,
  Message,
  ModelInfo,
} from '../types'
import type { TranscriptionResponse, VoiceStatus } from '../voice/types'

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
  voiceStatus: () => request<VoiceStatus>('/voice/status'),
  transcribe: (blob: Blob) => {
    const form = new FormData()
    form.append('file', blob, 'speech.wav')
    return request<TranscriptionResponse>('/voice/transcribe', {
      method: 'POST',
      body: form,
    })
  },
}
