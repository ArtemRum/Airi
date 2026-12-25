import { afterEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/client'
import type { ChatSocket } from '../api/ws'
import type { AudioPlayer } from '../voice/audio/audioPlayer'
import type { ChatSendMessage, Message } from '../types'
import { isChatModel, useChatStore } from './useChatStore'

afterEach(() => vi.restoreAllMocks())

function setup(sendResult = true) {
  const send = vi.fn((_message: ChatSendMessage) => sendResult)
  const socket = { send } as unknown as ChatSocket

  useChatStore.setState({
    activeSessionId: 'session-1',
    model: 'fake:latest',
    status: 'ready',
    messages: [],
    error: null,
    activeRequestId: null,
    activeAssistantId: null,
    localUserId: null,
    socket,
    responseMode: 'text',
    activeResponseMode: 'text',
    voiceState: 'idle',
    voiceError: null,
    pendingAudioMeta: null,
    recognizedText: null,
  })

  return { send }
}

function messages(): Message[] {
  return useChatStore.getState().messages
}

describe('useChatStore voice', () => {
  function voiceSetup() {
    const send = vi.fn((_message: ChatSendMessage) => true)
    const socket = { send, sendInterrupt: vi.fn() } as unknown as ChatSocket
    const enqueue = vi.fn(async () => undefined)
    const markSegmentEnd = vi.fn()
    const stop = vi.fn()
    const audioPlayer = { enqueue, markSegmentEnd, stop } as unknown as AudioPlayer

    useChatStore.setState({
      activeSessionId: 'session-1',
      model: 'fake:latest',
      status: 'ready',
      messages: [],
      error: null,
      activeRequestId: null,
      activeAssistantId: null,
      localUserId: null,
      socket,
      audioPlayer,
      responseMode: 'voice',
      activeResponseMode: 'text',
      voiceState: 'idle',
      pendingAudioMeta: null,
    })
    return { send, enqueue, markSegmentEnd, stop }
  }

  it('сохраняет только произнесённый текст после playback.finished', () => {
    const { send } = voiceSetup()
    useChatStore.getState().send('Привет')
    const requestId = send.mock.calls[0][0].request_id as string
    const { onEvent } = useChatStore.getState()

    onEvent({
      type: 'chat.started',
      request_id: requestId,
      payload: { user_message_id: 'u1', assistant_message_id: 'a1' },
    })
    onEvent({ type: 'chat.delta', request_id: requestId, payload: { content: 'Длинный ответ' } })
    onEvent({
      type: 'voice.segment.started',
      request_id: requestId,
      payload: { segment_id: 's1', text: 'Коротко.' },
    })
    onEvent({
      type: 'chat.completed',
      request_id: requestId,
      payload: { message_id: 'a1', content: 'Длинный ответ' },
    })

    expect(useChatStore.getState().status).toBe('generating')
    expect(useChatStore.getState().voiceState).toBe('speaking')

    onEvent({
      type: 'voice.playback.finished',
      request_id: requestId,
      payload: { message_id: 'a1', spoken_text: 'Коротко.', status: 'completed' },
    })

    expect(messages()[1].content).toBe('Коротко.')
    expect(messages()[1].status).toBe('completed')
    expect(useChatStore.getState().status).toBe('ready')
    expect(useChatStore.getState().voiceState).toBe('idle')
  })

  it('после interrupted остаётся только подтверждённая часть', () => {
    const { send, stop } = voiceSetup()
    useChatStore.getState().send('Привет')
    const requestId = send.mock.calls[0][0].request_id as string
    const { onEvent } = useChatStore.getState()

    onEvent({
      type: 'chat.started',
      request_id: requestId,
      payload: { user_message_id: 'u1', assistant_message_id: 'a1' },
    })
    onEvent({ type: 'chat.delta', request_id: requestId, payload: { content: 'Не произнесено' } })
    onEvent({
      type: 'chat.interrupted',
      request_id: requestId,
      payload: { message_id: 'a1', spoken_text: '', status: 'interrupted' },
    })

    expect(stop).toHaveBeenCalled()
    expect(messages()[1].content).toBe('')
    expect(messages()[1].status).toBe('interrupted')
    expect(useChatStore.getState().status).toBe('ready')
  })

  it('передаёт бинарный фрейм в AudioPlayer по метаданным', async () => {
    const { enqueue } = voiceSetup()
    useChatStore.getState().send('Привет')
    const requestId = useChatStore.getState().activeRequestId!
    const meta = {
      segment_id: 's1',
      sample_format: 'pcm_s16le',
      sample_rate: 22050,
      channels: 1,
      byte_length: 4,
    }

    useChatStore.getState().onEvent({
      type: 'voice.audio_segment',
      request_id: requestId,
      payload: meta,
    })
    const data = new ArrayBuffer(4)
    useChatStore.getState().onBinary(data)

    expect(enqueue).toHaveBeenCalledWith(meta, data)
    expect(useChatStore.getState().pendingAudioMeta).toBeNull()
  })
})

describe('useChatStore', () => {
  it('обработывает потоковую последовательность событий', () => {
    const { send } = setup()
    useChatStore.getState().send('Привет')

    expect(send).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'chat.send',
        session_id: 'session-1',
        content: 'Привет',
        model: 'fake:latest',
      }),
    )

    const requestId = send.mock.calls[0][0].request_id as string
    const { onEvent } = useChatStore.getState()

    onEvent({
      type: 'chat.started',
      request_id: requestId,
      payload: { user_message_id: 'user-1', assistant_message_id: 'assistant-1' },
    })
    expect(messages().map((message) => message.id)).toEqual(['user-1', 'assistant-1'])

    onEvent({ type: 'chat.delta', request_id: requestId, payload: { content: 'Привет' } })
    onEvent({ type: 'chat.delta', request_id: requestId, payload: { content: ', мир!' } })
    expect(messages()[1].content).toBe('Привет, мир!')
    expect(useChatStore.getState().status).toBe('generating')

    onEvent({
      type: 'chat.completed',
      request_id: requestId,
      payload: { message_id: 'assistant-1', content: 'Привет, мир!' },
    })
    expect(messages()[1].status).toBe('completed')
    expect(useChatStore.getState().status).toBe('ready')
    expect(useChatStore.getState().activeRequestId).toBeNull()
  })

  it('показывает ошибку генерации и помечает ответ неудачным', () => {
    setup()
    useChatStore.getState().send('Привет')
    const requestId = useChatStore.getState().activeRequestId!

    useChatStore.getState().onEvent({
      type: 'chat.error',
      request_id: requestId,
      payload: { code: 'OLLAMA_UNAVAILABLE', message: 'Не удалось подключиться к Ollama.' },
    })

    expect(messages()[1].status).toBe('failed')
    expect(useChatStore.getState().status).toBe('error')
    expect(useChatStore.getState().error).toContain('OLLAMA_UNAVAILABLE')
  })

  it('помечает генерацию неудачной при потере соединения', () => {
    setup()
    useChatStore.getState().send('Привет')

    useChatStore.getState().onSocketStatus('disconnected')

    expect(messages()[1].status).toBe('failed')
    expect(useChatStore.getState().status).toBe('error')
    expect(useChatStore.getState().connection).toBe('disconnected')
  })

  it('не отправляет сообщение без подключения', () => {
    setup(false)

    useChatStore.getState().send('Привет')

    expect(messages()[1].status).toBe('failed')
    expect(useChatStore.getState().error).toContain('Нет соединения')
  })
})

describe('useChatStore model selection', () => {
  it('исключает embedding-модели из выбора для чата', async () => {
    vi.spyOn(api, 'health').mockResolvedValue({
      status: 'ok',
      app: 'companion',
      ollama: { available: true, base_url: 'http://127.0.0.1:11434' },
    })
    vi.spyOn(api, 'models').mockResolvedValue([
      { name: 'qwen3-embedding:0.6b', size: 1, modified_at: null },
      { name: 'qwen3.5:4b', size: 2, modified_at: null },
    ])
    useChatStore.setState({ model: null, models: [] })

    await useChatStore.getState().refreshOllama()

    expect(isChatModel('qwen3-embedding:0.6b')).toBe(false)
    expect(isChatModel('qwen3.5:4b')).toBe(true)
    expect(useChatStore.getState().models.map((item) => item.name)).toEqual(['qwen3.5:4b'])
    expect(useChatStore.getState().model).toBe('qwen3.5:4b')
  })

  it('сообщает, если установлены только embedding-модели', async () => {
    vi.spyOn(api, 'health').mockResolvedValue({
      status: 'ok',
      app: 'companion',
      ollama: { available: true, base_url: 'http://127.0.0.1:11434' },
    })
    vi.spyOn(api, 'models').mockResolvedValue([
      { name: 'qwen3-embedding:0.6b', size: 1, modified_at: null },
    ])
    useChatStore.setState({ model: null, models: [] })

    await useChatStore.getState().refreshOllama()

    expect(useChatStore.getState().models).toEqual([])
    expect(useChatStore.getState().model).toBeNull()
    expect(useChatStore.getState().error).toContain('чат-моделей')
  })
})
