import { describe, expect, it, vi } from 'vitest'

import type { ChatSocket } from '../api/ws'
import type { ChatSendMessage, Message } from '../types'
import { useChatStore } from './useChatStore'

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
  })

  return { send }
}

function messages(): Message[] {
  return useChatStore.getState().messages
}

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
