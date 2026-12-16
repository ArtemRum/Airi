import '@testing-library/jest-dom/vitest'
import { cleanup } from '@testing-library/react'
import { afterEach, beforeEach, vi } from 'vitest'

// jsdom может не предоставлять randomUUID — он нужен для request_id
if (!globalThis.crypto?.randomUUID) {
  let counter = 0
  Object.defineProperty(globalThis.crypto ?? {}, 'randomUUID', {
    configurable: true,
    value: () => `00000000-0000-4000-8000-${String(counter++).padStart(12, '0')}`,
  })
}

class FakeWebSocket {
  static readonly OPEN = 1
  readonly readyState = 1
  onopen: (() => void) | null = null
  onmessage: ((event: { data: string }) => void) | null = null
  onerror: (() => void) | null = null
  onclose: (() => void) | null = null
  send = vi.fn()
  close = vi.fn(() => this.onclose?.())

  constructor(readonly url: string) {
    queueMicrotask(() => this.onopen?.())
  }
}

interface Session {
  id: string
  title: string
  created_at: string
  updated_at: string
}

let sessions: Session[] = []

let memoryItem = {
  id: 'memory-1',
  kind: 'semantic',
  title: 'Проект Airi',
  content: 'Пользователь работает над проектом Airi',
  summary: null,
  importance: 0.8,
  confidence: 0.9,
  status: 'active',
  created_at: new Date().toISOString(),
  updated_at: new Date().toISOString(),
  occurred_at: null,
  last_accessed_at: null,
  expires_at: null,
  session_id: null,
  metadata: { tags: [], details: {} },
}

function memoryResponse(
  url: string,
  method: string,
  respond: (data: unknown, status?: number) => Response,
  init?: RequestInit,
): Response {
  const body = (init?.body as string | undefined) ?? '{}'
  if (url.includes('/memory/diagnostics')) {
    return respond({
      fts_available: true,
      fts_probe: true,
      embedding_enabled: false,
      embedding_model: '',
      embedding_dimension: 0,
      vectors: 0,
      jobs: { completed: 1 },
    })
  }
  if (url.includes('/memory/suggestions')) {
    if (method === 'POST' || url.includes('/accept') || url.includes('/reject')) {
      return respond({ ok: true, detail: {} })
    }
    return respond([])
  }
  if (url.includes('/memory/jobs') || url.includes('/memory/runs')) return respond([])
  if (url.includes('/memory/audit')) return respond([])
  if (url.includes('/memory/core') || url.includes('/memory/prospective')) return respond([memoryItem])
  if (url.includes('/memory/search')) return respond([memoryItem])
  if (url.includes('/memory/context')) {
    return respond({
      session_id: 'session-1',
      query: '',
      items: [memoryItem],
      prompt_block: '<memory_context></memory_context>',
      estimated_tokens: 10,
      token_budget: 600,
    })
  }
  if (url.includes('/memory/') && method === 'GET') {
    return respond({ ...memoryItem, sources: [], relations: [] })
  }
  if (url.includes('/memory/consolidations') || url.includes('/memory/reindex')) {
    return respond({ ok: true, detail: {} })
  }
  if (url.includes('/memory/export')) return respond({ version: 1, items: [memoryItem] })
  if (url.includes('/memory/import')) return respond({ imported: 1, duplicates: 0, invalid: 0, relations: 0 })
  if (url.includes('/memory') && method === 'DELETE') return respond(undefined, 204)
  if (url.includes('/memory') && (method === 'PATCH' || method === 'POST')) {
    memoryItem = { ...memoryItem, ...(JSON.parse(body) as typeof memoryItem) }
    return respond(memoryItem)
  }
  return respond([memoryItem])
}

afterEach(() => cleanup())

beforeEach(() => {
  sessions = []
  memoryItem = {
    id: 'memory-1',
    kind: 'semantic',
    title: 'Проект Airi',
    content: 'Пользователь работает над проектом Airi',
    summary: null,
    importance: 0.8,
    confidence: 0.9,
    status: 'active',
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    occurred_at: null,
    last_accessed_at: null,
    expires_at: null,
    session_id: null,
    metadata: { tags: [], details: {} },
  }

  const response = (data: unknown, status = 200) =>
    ({ ok: status < 400, status, json: async () => data }) as Response

  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: string | URL | Request, init?: RequestInit) => {
      const url = String(input)
      const method = init?.method ?? 'GET'

      if (url.includes('/health')) {
        return response({
          status: 'ok',
          app: 'companion',
          ollama: { available: true, base_url: 'http://127.0.0.1:11434' },
        })
      }
      if (url.endsWith('/profile') && method === 'PUT') {
        return response({
          name: 'Airi',
          persona: 'Тестовый компаньон',
          preferences: '',
          voice_description: 'Тёплый голос',
          onboarding_completed: true,
          updated_at: new Date().toISOString(),
          ...(JSON.parse((init?.body as string) ?? '{}') as object),
        })
      }
      if (url.endsWith('/profile')) {
        return response({
          name: 'Airi',
          persona: 'Тестовый компаньон',
          preferences: '',
          voice_description: 'Тёплый голос',
          onboarding_completed: true,
          updated_at: new Date().toISOString(),
        })
      }
      if (url.includes('/voice/preview')) {
        return new Response(new Blob(['wav'], { type: 'audio/wav' }), { status: 200 })
      }
      if (url.includes('/voice/design/preview')) {
        return new Response(new Blob(['designed-wav'], { type: 'audio/wav' }), { status: 200 })
      }
      if (url.endsWith('/voice/profiles') && method === 'POST') {
        return response({ id: 'custom-created', name: 'Новый голос', description: 'Мягкий голос.' }, 201)
      }
      if (url.includes('/voice/profiles')) {
        return response({
          profiles: [
            { id: 'standard', name: 'Стандартный голос' },
            { id: 'custom-01', name: 'Мой голос' },
          ],
          default_profile: 'standard',
        })
      }
      if (url.includes('/voice/status')) {
        return response({
          enabled: true,
          stt: { available: true, provider: 'sherpa_onnx', model: 'stt', detail: null },
          tts: { available: true, provider: 'piper', model: 'voice.onnx', detail: null },
          max_recording_seconds: 60,
          max_upload_mb: 10,
        })
      }
      if (url.includes('/voice/transcribe')) {
        return response({
          success: true,
          data: { text: 'Привет', language: 'ru', duration_ms: 1000, processing_time_ms: 5 },
          error: null,
        })
      }
      if (url.includes('/models')) {
        return response([{ name: 'fake:latest', size: 1000, modified_at: null }])
      }
      if (url.includes('/memory')) return memoryResponse(url, method, response, init)
      if (url.endsWith('/sessions') && method === 'POST') {
        const session: Session = {
          id: `session-${sessions.length + 1}`,
          title: 'Новый разговор',
          created_at: new Date().toISOString(),
          updated_at: new Date().toISOString(),
        }
        sessions = [session, ...sessions]
        return response(session, 201)
      }
      if (url.endsWith('/sessions')) return response(sessions)
      if (url.includes('/messages')) return response([])
      return response({})
    }),
  )

  vi.stubGlobal('WebSocket', FakeWebSocket)
})
