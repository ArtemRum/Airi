import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import App from './App'
import { useChatStore } from './stores/useChatStore'

describe('App', () => {
  beforeEach(() => {
    useChatStore.setState({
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
    })
  })

  it('показывает боковую панель, статусы и пустой чат', async () => {
    render(<App />)

    expect(screen.getAllByText('Airi').length).toBeGreaterThan(0)
    await waitFor(() => expect(screen.getByText('Начните разговор')).toBeInTheDocument())
    expect(screen.getByText('AI Companion')).toBeInTheDocument()
    expect(screen.getByLabelText('Модель')).toBeInTheDocument()
    expect(screen.getAllByText('Новый разговор').length).toBeGreaterThan(1)
  })

  it('создаёт разговор по кнопке', async () => {
    render(<App />)
    await screen.findAllByText('Начните разговор')

    fireEvent.click(screen.getAllByRole('button', { name: 'Новый разговор' })[0])

    await waitFor(() => expect(useChatStore.getState().activeSessionId).toBe('session-1'))
    expect(useChatStore.getState().sessions).toHaveLength(1)
  })
})
