import { create } from 'zustand'

import { api, ApiError } from '../api/client'
import { ChatSocket } from '../api/ws'
import type {
  AppStatus,
  ChatEvent,
  ConnectionStatus,
  Conversation,
  Message,
  ModelInfo,
  OllamaStatus,
} from '../types'

interface ChatState {
  initialized: boolean
  connection: ConnectionStatus
  ollama: OllamaStatus
  models: ModelInfo[]
  model: string | null
  sessions: Conversation[]
  activeSessionId: string | null
  messages: Message[]
  status: AppStatus
  error: string | null
  loadingMessages: boolean
  activeRequestId: string | null
  activeAssistantId: string | null
  localUserId: string | null
  socket: ChatSocket | null

  initialize: () => Promise<void>
  refreshOllama: () => Promise<void>
  newSession: () => Promise<string | null>
  selectSession: (id: string) => Promise<void>
  deleteSession: (id: string) => Promise<void>
  setModel: (model: string) => void
  clearError: () => void
  send: (content: string) => void
  onSocketStatus: (status: ConnectionStatus) => void
  onEvent: (event: ChatEvent) => void
}

function errorMessage(error: unknown): string {
  if (error instanceof ApiError) return error.message
  if (error instanceof Error) return error.message
  return 'Неизвестная ошибка.'
}

function patchMessage(messages: Message[], id: string, patch: Partial<Message>): Message[] {
  return messages.map((message) => (message.id === id ? { ...message, ...patch } : message))
}

function localId(prefix: string): string {
  return `${prefix}-${crypto.randomUUID()}`
}

export const useChatStore = create<ChatState>((set, get) => ({
  initialized: false,
  connection: 'connecting',
  ollama: 'checking',
  models: [],
  model: null,
  sessions: [],
  activeSessionId: null,
  messages: [],
  status: 'loading',
  error: null,
  loadingMessages: false,
  activeRequestId: null,
  activeAssistantId: null,
  localUserId: null,
  socket: null,

  initialize: async () => {
    if (get().initialized) return
    set({ initialized: true })

    const socket = new ChatSocket({
      onStatus: (status) => get().onSocketStatus(status),
      onEvent: (event) => get().onEvent(event),
    })
    set({ socket })
    socket.connect()

    await get().refreshOllama()

    try {
      const sessions = await api.sessions()
      set({ sessions })
      if (sessions.length > 0) await get().selectSession(sessions[0].id)
      else set({ status: 'empty' })
    } catch (error) {
      set({ status: 'error', error: errorMessage(error) })
    }
  },

  refreshOllama: async () => {
    try {
      const health = await api.health()
      const available = health.ollama.available
      set({ ollama: available ? 'available' : 'unavailable' })
      if (!available) {
        set({ models: [], model: null })
        return
      }

      const models = await api.models()
      const current = get().model
      const model = models.some((item) => item.name === current)
        ? current
        : (models[0]?.name ?? null)
      set({
        models,
        model,
        error: models.length === 0 ? 'В Ollama нет установленных моделей.' : get().error,
      })
    } catch (error) {
      set({
        ollama: 'unavailable',
        models: [],
        model: null,
        error: errorMessage(error),
      })
    }
  },

  newSession: async () => {
    if (get().status === 'generating') return null
    try {
      const session = await api.createSession()
      set((state) => ({
        sessions: [session, ...state.sessions],
        activeSessionId: session.id,
        messages: [],
        status: 'empty',
        error: null,
      }))
      return session.id
    } catch (error) {
      set({ status: 'error', error: errorMessage(error) })
      return null
    }
  },

  selectSession: async (id) => {
    if (get().status === 'generating' && get().activeSessionId !== id) return
    set({ activeSessionId: id, loadingMessages: true })
    try {
      const messages = await api.messages(id)
      set({
        messages,
        loadingMessages: false,
        status: messages.length > 0 ? 'ready' : 'empty',
        error: null,
      })
    } catch (error) {
      set({ loadingMessages: false, status: 'error', error: errorMessage(error) })
    }
  },

  deleteSession: async (id) => {
    if (get().status === 'generating') return
    try {
      await api.deleteSession(id)
      const sessions = get().sessions.filter((session) => session.id !== id)
      const isActive = get().activeSessionId === id
      const nextId = isActive ? (sessions[0]?.id ?? null) : get().activeSessionId
      const messages = isActive && nextId ? await api.messages(nextId) : get().messages
      set({
        sessions,
        activeSessionId: nextId,
        messages: isActive ? messages : get().messages,
        status: isActive ? (messages.length > 0 ? 'ready' : 'empty') : get().status,
      })
    } catch (error) {
      set({ error: errorMessage(error) })
    }
  },

  setModel: (model) => set({ model }),

  clearError: () => set({ error: null }),

  send: (content) => {
    const text = content.trim()
    const { activeSessionId, model, socket, status } = get()
    if (!text || !activeSessionId || !model || status === 'generating') return

    const requestId = crypto.randomUUID()
    const now = new Date().toISOString()
    const userMessage: Message = {
      id: localId('local-user'),
      session_id: activeSessionId,
      role: 'user',
      content: text,
      status: 'completed',
      model: null,
      created_at: now,
    }
    const assistantMessage: Message = {
      id: localId('local-assistant'),
      session_id: activeSessionId,
      role: 'assistant',
      content: '',
      status: 'pending',
      model,
      created_at: now,
    }

    set((state) => ({
      messages: [...state.messages, userMessage, assistantMessage],
      status: 'generating',
      error: null,
      activeRequestId: requestId,
      activeAssistantId: assistantMessage.id,
      localUserId: userMessage.id,
    }))

    const sent = socket?.send({
      type: 'chat.send',
      request_id: requestId,
      session_id: activeSessionId,
      content: text,
      model,
    })

    if (!sent) {
      set((state) => ({
        messages: patchMessage(state.messages, assistantMessage.id, { status: 'failed' }),
        status: 'error',
        error: 'Нет соединения с backend. Отправка невозможна.',
        activeRequestId: null,
        activeAssistantId: null,
        localUserId: null,
      }))
    }
  },

  onSocketStatus: (connection) => {
    set({ connection })
    if ((connection === 'disconnected' || connection === 'connecting') && get().status === 'generating') {
      const assistantId = get().activeAssistantId
      set((state) => ({
        messages: assistantId
          ? patchMessage(state.messages, assistantId, { status: 'failed' })
          : state.messages,
        status: 'error',
        error: 'Соединение с backend потеряно. Повторное подключение…',
        activeRequestId: null,
        activeAssistantId: null,
        localUserId: null,
      }))
    }
  },

  onEvent: (event) => {
    if (event.request_id !== get().activeRequestId) return

    switch (event.type) {
      case 'chat.started': {
        const localUserId = get().localUserId
        const localAssistantId = get().activeAssistantId
        set((state) => ({
          messages: state.messages.map((message) => {
            if (message.id === localUserId) {
              return { ...message, id: event.payload.user_message_id }
            }
            if (message.id === localAssistantId) {
              return { ...message, id: event.payload.assistant_message_id }
            }
            return message
          }),
          activeAssistantId: event.payload.assistant_message_id,
          localUserId: null,
        }))
        break
      }
      case 'chat.delta': {
        const id = get().activeAssistantId
        if (!id) return
        set((state) => {
          const current = state.messages.find((message) => message.id === id)
          if (!current) return state
          return {
            messages: patchMessage(state.messages, id, {
              content: current.content + event.payload.content,
            }),
          }
        })
        break
      }
      case 'chat.completed': {
        set((state) => ({
          messages: patchMessage(state.messages, event.payload.message_id, {
            content: event.payload.content,
            status: 'completed',
          }),
          status: 'ready',
          activeRequestId: null,
          activeAssistantId: null,
          localUserId: null,
        }))
        void api
          .sessions()
          .then((sessions) => set({ sessions }))
          .catch(() => undefined)
        break
      }
      case 'chat.error': {
        const id = get().activeAssistantId
        set((state) => ({
          messages: id
            ? patchMessage(state.messages, id, {
                status: 'failed',
                content: state.messages.find((message) => message.id === id)?.content ?? '',
              })
            : state.messages,
          status: 'error',
          error: `${event.payload.code}: ${event.payload.message}`,
          activeRequestId: null,
          activeAssistantId: null,
          localUserId: null,
        }))
        break
      }
    }
  },
}))
