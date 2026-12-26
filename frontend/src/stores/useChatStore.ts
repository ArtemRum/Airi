import { create } from 'zustand'

import { api, ApiError } from '../api/client'
import { ChatSocket } from '../api/ws'
import { AudioPlayer } from '../voice/audio/audioPlayer'
import type { TTSProviderId, VoiceState, VoiceStatus } from '../voice/types'
import type {
  AiriProfile,
  AppStatus,
  ChatEvent,
  ConnectionStatus,
  Conversation,
  Message,
  ModelInfo,
  OllamaStatus,
  VoiceSettings,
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

  responseMode: 'text' | 'voice'
  activeResponseMode: 'text' | 'voice'
  voiceState: VoiceState
  voiceStatus: VoiceStatus | null
  ttsProvider: TTSProviderId | null
  voiceError: string | null
  recognizedText: string | null
  voiceSettings: VoiceSettings
  pendingAudioMeta: import('../voice/types').AudioSegmentMeta | null
  audioPlayer: AudioPlayer | null
  profile: AiriProfile | null
  settingsOpen: boolean

  initialize: () => Promise<void>
  refreshProfile: () => Promise<void>
  saveProfile: (patch: Partial<AiriProfile>) => Promise<boolean>
  setSettingsOpen: (open: boolean) => void
  refreshOllama: () => Promise<void>
  refreshVoiceStatus: () => Promise<void>
  selectTtsProvider: (provider: TTSProviderId) => Promise<void>
  newSession: () => Promise<string | null>
  selectSession: (id: string) => Promise<void>
  deleteSession: (id: string) => Promise<void>
  setModel: (model: string) => void
  setResponseMode: (mode: 'text' | 'voice') => void
  setVoiceSettings: (settings: Partial<VoiceSettings>) => void
  setVoiceState: (state: VoiceState) => void
  setVoiceError: (message: string | null) => void
  setRecognizedText: (text: string | null) => void
  clearError: () => void
  send: (content: string, mode?: 'text' | 'voice') => void
  interrupt: () => void
  ackSegment: (segmentId: string) => void
  onBinary: (data: ArrayBuffer) => void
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

function loadVoiceSettings(): VoiceSettings {
  try {
    const raw = localStorage.getItem('airi.voice.settings')
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<VoiceSettings>
      return {
        speed: typeof parsed.speed === 'number' ? parsed.speed : 1,
        volume: typeof parsed.volume === 'number' ? parsed.volume : 1,
        profile_id: typeof parsed.profile_id === 'string' ? parsed.profile_id : 'standard',
      }
    }
  } catch {
    // локальные настройки необязательны
  }
  return { speed: 1, volume: 1, profile_id: 'standard' }
}

function loadTtsProvider(): TTSProviderId | null {
  try {
    const raw = localStorage.getItem('airi.tts.provider')
    if (raw === 'qwen3_tts' || raw === 'piper') return raw
  } catch {
    // локальные настройки необязательны
  }
  return null
}

export const DEFAULT_PERSONA =
  'Ты — Airi, дружелюбный и любознательный ИИ-компаньон. Общайся естественно и непринуждённо, ' +
  'будь внимательной к собеседнику, проявляй искренний интерес к его идеям. Используй лёгкий ' +
  'юмор, когда он уместен. Не соглашайся автоматически: имей собственную аргументированную ' +
  'позицию и спокойно указывай на ошибки. Будь честной, не выдумывай факты и признавай ' +
  'неопределённость. В обычном общении будь живой и естественной, а в технических вопросах — ' +
  'точной и последовательной.'

export function isChatModel(name: string): boolean {
  // Embedding-модели Ollama не поддерживают /api/chat и не должны выбираться для диалога.
  return !/embed/i.test(name)
}

export const DEFAULT_VOICE_DESCRIPTION =
  'Молодой женский голос с лёгким, чистым и немного высоким тембром. Тёплая, дружелюбная и ' +
  'выразительная манера речи. Естественное русское произношение, мягкая интонация, умеренная ' +
  'эмоциональная выразительность. Голос вдохновлён эстетикой аниме, но не должен звучать ' +
  'чрезмерно детским или карикатурным.'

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

  responseMode: 'text',
  activeResponseMode: 'text',
  voiceState: 'idle',
  voiceStatus: null,
  ttsProvider: loadTtsProvider(),
  voiceError: null,
  recognizedText: null,
  voiceSettings: loadVoiceSettings(),
  pendingAudioMeta: null,
  audioPlayer: null,
  profile: null,
  settingsOpen: false,

  initialize: async () => {
    if (get().initialized) return
    set({ initialized: true })

    const audioPlayer = new AudioPlayer({
      onSegmentPlayed: (segmentId) => get().ackSegment(segmentId),
      onError: (message) => set({ voiceError: message }),
    })
    set({ audioPlayer })

    const socket = new ChatSocket({
      onStatus: (status) => get().onSocketStatus(status),
      onEvent: (event) => get().onEvent(event),
      onBinary: (data) => get().onBinary(data),
    })
    set({ socket })
    socket.connect()

    await get().refreshProfile()
    await get().refreshVoiceStatus()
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

  refreshProfile: async () => {
    try {
      set({ profile: await api.profile() })
    } catch (error) {
      set({ error: errorMessage(error) })
    }
  },

  saveProfile: async (patch) => {
    const current = get().profile
    const payload = {
      name: patch.name ?? current?.name ?? 'Airi',
      persona: patch.persona ?? current?.persona ?? DEFAULT_PERSONA,
      preferences: patch.preferences ?? current?.preferences ?? '',
      voice_description:
        patch.voice_description ?? current?.voice_description ?? DEFAULT_VOICE_DESCRIPTION,
      onboarding_completed: patch.onboarding_completed ?? true,
    }
    try {
      const profile = await api.updateProfile(payload)
      set({ profile, error: null })
      return true
    } catch (error) {
      set({ error: errorMessage(error) })
      return false
    }
  },

  setSettingsOpen: (settingsOpen) => set({ settingsOpen }),

  refreshOllama: async () => {
    try {
      const health = await api.health()
      const available = health.ollama.available
      set({ ollama: available ? 'available' : 'unavailable' })
      if (!available) {
        set({ models: [], model: null })
        return
      }

      const installed = await api.models()
      const models = installed.filter((item) => isChatModel(item.name))
      const current = get().model
      const model = models.some((item) => item.name === current)
        ? current
        : (models[0]?.name ?? null)
      set({
        models,
        model,
        error:
          models.length === 0
            ? 'В Ollama нет установленных чат-моделей.'
            : get().error,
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

  refreshVoiceStatus: async () => {
    try {
      let status = await api.voiceStatus()
      const saved = get().ttsProvider
      const available = status.tts_providers?.some((item) => item.id === saved && item.available)
      if (saved && available && status.tts.provider !== saved) {
        status = await api.selectVoiceProvider(saved)
      }
      set({ ttsProvider: (status.tts.provider as TTSProviderId | undefined) ?? null })
      const ttsProblem = status.enabled && !status.tts.available
      set({
        voiceStatus: status,
        voiceError: ttsProblem
          ? `TTS недоступен: ${status.tts.detail ?? 'модель не настроена'}. Текстовый режим работает.`
          : null,
      })
    } catch (error) {
      set({ voiceStatus: null, voiceError: errorMessage(error) })
    }
  },

  selectTtsProvider: async (provider) => {
    const status = await api.selectVoiceProvider(provider)
    try {
      localStorage.setItem('airi.tts.provider', provider)
    } catch {
      // локальные настройки необязательны
    }
    const ttsProblem = status.enabled && !status.tts.available
    set({
      voiceStatus: status,
      ttsProvider: provider,
      voiceError: ttsProblem
        ? `TTS недоступен: ${status.tts.detail ?? 'модель не настроена'}. Текстовый режим работает.`
        : null,
    })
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

  setResponseMode: (mode) => {
    if (get().status === 'generating') return
    set({ responseMode: mode, voiceState: 'idle' })
  },

  setVoiceSettings: (settings) => {
    const next = { ...get().voiceSettings, ...settings }
    try {
      localStorage.setItem('airi.voice.settings', JSON.stringify(next))
    } catch {
      // localStorage может быть недоступен
    }
    set({ voiceSettings: next })
  },

  setVoiceState: (voiceState) => set({ voiceState }),
  setVoiceError: (voiceError) => set({ voiceError }),
  setRecognizedText: (recognizedText) => set({ recognizedText }),

  clearError: () => set({ error: null }),

  send: (content, mode) => {
    const text = content.trim()
    const responseMode = mode ?? get().responseMode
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
      activeResponseMode: responseMode,
      voiceState: responseMode === 'voice' ? 'processing' : 'idle',
      pendingAudioMeta: null,
    }))

    const sent = socket?.send({
      type: 'chat.send',
      request_id: requestId,
      session_id: activeSessionId,
      content: text,
      model,
      response_mode: responseMode,
      voice_settings: responseMode === 'voice' ? get().voiceSettings : undefined,
    })

    if (!sent) {
      get().audioPlayer?.stop()
      set((state) => ({
        messages: patchMessage(state.messages, assistantMessage.id, { status: 'failed' }),
        status: 'error',
        error: 'Нет соединения с backend. Отправка невозможна.',
        activeRequestId: null,
        activeAssistantId: null,
        localUserId: null,
        voiceState: 'error',
      }))
    }
  },

  interrupt: () => {
    const requestId = get().activeRequestId
    if (!requestId) return
    get().audioPlayer?.stop()
    set({ pendingAudioMeta: null })
    get().socket?.sendInterrupt(requestId)
  },

  ackSegment: (segmentId) => {
    const requestId = get().activeRequestId
    if (!requestId) return
    get().socket?.send({
      type: 'voice.playback.ack',
      request_id: requestId,
      payload: { segment_id: segmentId },
    })
  },

  onBinary: (data) => {
    const meta = get().pendingAudioMeta
    if (!meta) return
    void get().audioPlayer?.enqueue(meta, data)
    set({ pendingAudioMeta: null })
  },

  onSocketStatus: (connection) => {
    set({ connection })
    if ((connection === 'disconnected' || connection === 'connecting') && get().status === 'generating') {
      get().audioPlayer?.stop()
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
        voiceState: 'idle',
        pendingAudioMeta: null,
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
        // В голосовом режиме LLM закончила, но воспроизведение ещё может идти
        if (get().activeResponseMode === 'voice') break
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
        get().audioPlayer?.stop()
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
          voiceState: 'error',
          pendingAudioMeta: null,
        }))
        break
      }
      case 'chat.interrupted': {
        get().audioPlayer?.stop()
        set((state) => ({
          messages: patchMessage(state.messages, event.payload.message_id, {
            content: event.payload.spoken_text,
            status: 'interrupted',
          }),
          status: 'ready',
          activeRequestId: null,
          activeAssistantId: null,
          localUserId: null,
          voiceState: 'idle',
          pendingAudioMeta: null,
        }))
        void api
          .sessions()
          .then((sessions) => set({ sessions }))
          .catch(() => undefined)
        break
      }
      case 'voice.segment.started':
        set({ voiceState: 'speaking' })
        break
      case 'voice.audio_segment':
        set({ pendingAudioMeta: event.payload })
        break
      case 'voice.segment.end':
        get().audioPlayer?.markSegmentEnd(event.payload.segment_id)
        break
      case 'voice.playback.finished': {
        set((state) => ({
          messages: patchMessage(state.messages, event.payload.message_id, {
            content: event.payload.spoken_text,
            status: 'completed',
          }),
          status: 'ready',
          activeRequestId: null,
          activeAssistantId: null,
          localUserId: null,
          voiceState: 'idle',
          pendingAudioMeta: null,
        }))
        void api
          .sessions()
          .then((sessions) => set({ sessions }))
          .catch(() => undefined)
        break
      }
      case 'voice.unavailable':
        // Backend продолжит в текстовом режиме и не пришлёт voice.playback.finished
        set({
          voiceError: `${event.payload.code}: ${event.payload.message}`,
          activeResponseMode: 'text',
          voiceState: 'idle',
        })
        break
    }
  },
}))
