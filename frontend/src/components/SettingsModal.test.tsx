import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import { useChatStore } from '../stores/useChatStore'
import type { VoiceInputController } from '../voice/hooks/useVoiceInput'
import { SettingsModal } from './SettingsModal'

const profile = {
  name: 'Airi',
  persona: 'Тестовый компаньон',
  preferences: '',
  voice_description: 'Тёплый голос',
  onboarding_completed: true,
  updated_at: new Date().toISOString(),
}

function fakeInput(overrides: Partial<VoiceInputController> = {}): VoiceInputController {
  return {
    selectedDevice: '',
    setSelectedDevice: vi.fn(),
    devices: [],
    permission: 'granted',
    handsFreeEnabled: false,
    startHandsFree: vi.fn(async () => undefined),
    stopHandsFree: vi.fn(),
    ...overrides,
  } as unknown as VoiceInputController
}

describe('SettingsModal', () => {
  beforeEach(() => {
    useChatStore.setState({
      profile,
      settingsOpen: true,
      voiceStatus: {
        enabled: true,
        stt: { available: true, provider: 'sherpa_onnx', model: 'stt', detail: null },
        tts: { available: true, provider: 'qwen3_tts', model: 'qwen', detail: null },
        max_recording_seconds: 60,
        max_upload_mb: 10,
      },
      voiceSettings: { speed: 1, volume: 1, profile_id: 'standard' },
      responseMode: 'text',
      error: null,
    })
  })

  it('показывает разделы и сохраняет профиль', async () => {
    render(<SettingsModal input={fakeInput()} />)

    expect(screen.getByText('Личность')).toBeInTheDocument()
    expect(screen.getByText('Голос')).toBeInTheDocument()
    expect(screen.getByText('Аудио')).toBeInTheDocument()
    expect(screen.getByText('Приложение')).toBeInTheDocument()

    const name = screen.getByDisplayValue('Airi') as HTMLInputElement
    fireEvent.change(name, { target: { value: 'Аэри' } })
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить' }))

    await waitFor(() => expect(useChatStore.getState().settingsOpen).toBe(false))
    expect(useChatStore.getState().profile?.name).toBe('Аэри')
  })

  it('позволяет выбрать пользовательский голосовой профиль', async () => {
    render(<SettingsModal input={fakeInput()} />)

    const selector = await screen.findByLabelText('Активный голосовой профиль')
    fireEvent.change(selector, { target: { value: 'custom-01' } })

    expect(useChatStore.getState().voiceSettings.profile_id).toBe('custom-01')
  })

  it('создаёт образец VoiceDesign и сохраняет его как новый профиль', async () => {
    render(<SettingsModal input={fakeInput()} />)

    fireEvent.click(screen.getByRole('button', { name: 'Сгенерировать образец' }))
    await screen.findByText('Эталон готов и ожидает подтверждения.')
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить этот голос' }))

    await waitFor(() => {
      expect(useChatStore.getState().voiceSettings.profile_id).toBe('custom-created')
    })
    expect(await screen.findByText('Голосовой профиль «Новый голос» сохранён и выбран.')).toBeInTheDocument()
  })

  it('переключает режим ответа и hands-free реальными действиями', () => {
    const input = fakeInput()
    render(<SettingsModal input={input} />)

    fireEvent.click(screen.getByRole('button', { name: 'Голосовой ответ' }))
    fireEvent.click(screen.getByRole('button', { name: 'Hands-free: выкл' }))

    expect(useChatStore.getState().responseMode).toBe('voice')
    expect(input.startHandsFree).toHaveBeenCalled()
  })

  it('позволяет перепройти настройку', async () => {
    render(<SettingsModal input={fakeInput()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Пройти настройку заново' }))

    await waitFor(() => expect(useChatStore.getState().profile?.onboarding_completed).toBe(false))
  })
})
