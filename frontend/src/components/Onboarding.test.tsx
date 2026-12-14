import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it } from 'vitest'

import { useChatStore } from '../stores/useChatStore'
import { Onboarding } from './Onboarding'

const profile = {
  name: 'Airi',
  persona: 'Тестовый компаньон',
  preferences: '',
  voice_description: 'Тёплый голос',
  onboarding_completed: false,
  updated_at: new Date().toISOString(),
}

describe('Onboarding', () => {
  beforeEach(() => {
    useChatStore.setState({ profile, settingsOpen: false, error: null, voiceStatus: null })
  })

  it('показывает мастера и сохраняет изменения', async () => {
    render(<Onboarding />)

    expect(screen.getByText('Знакомство с Airi')).toBeInTheDocument()
    const name = screen.getByDisplayValue('Airi') as HTMLInputElement
    fireEvent.change(name, { target: { value: 'Аэри' } })

    fireEvent.click(screen.getByRole('button', { name: 'Сохранить и продолжить' }))

    await waitFor(() => expect(useChatStore.getState().profile?.name).toBe('Аэри'))
    expect(useChatStore.getState().profile?.onboarding_completed).toBe(true)
  })

  it('позволяет пропустить настройку', async () => {
    render(<Onboarding />)

    fireEvent.click(screen.getByRole('button', { name: 'Пропустить (по умолчанию)' }))

    await waitFor(() => expect(useChatStore.getState().profile?.onboarding_completed).toBe(true))
    expect(useChatStore.getState().profile?.name).toBe('Airi')
  })

  it('не появляется после завершения настройки', () => {
    useChatStore.setState({ profile: { ...profile, onboarding_completed: true } })
    const { container } = render(<Onboarding />)
    expect(container).toBeEmptyDOMElement()
  })
})
