import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../../App'
import { api } from '../../api/client'
import { useChatStore } from '../../stores/useChatStore'
import { useSetupStore } from '../../stores/useSetupStore'
import { SettingsModal } from '../SettingsModal'
import { normalizeAnswers } from './types'
import { AiriSetupWizard } from './AiriSetupWizard'

const completedProfile = {
  name: 'Airi',
  persona: 'Тестовый компаньон',
  preferences: '',
  voice_description: 'Тёплый голос',
  onboarding_completed: true,
  updated_at: new Date().toISOString(),
}

beforeEach(() => {
  localStorage.clear()
  useSetupStore.setState({
    status: null,
    answers: normalizeAnswers(null),
    step: 0,
    open: false,
    mode: 'first_run',
    preview: null,
    loading: false,
    saving: false,
    error: null,
    notice: null,
    invitationDismissed: false,
  })
  useChatStore.setState({
    initialized: true,
    status: 'empty',
    profile: completedProfile,
    settingsOpen: false,
    voiceStatus: null,
    voiceSettings: { speed: 1, volume: 1, profile_id: 'standard' },
    error: null,
  })
})

describe('AiriSetupWizard', () => {
  it('показывает приветствие и позволяет начать знакомство', async () => {
    await useSetupStore.getState().openWizard('first_run')
    render(<AiriSetupWizard />)

    expect(screen.getByRole('dialog', { name: 'Airi Setup Wizard' })).toBeInTheDocument()
    expect(screen.getByText(/Привет! Давай немного познакомимся/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Начать знакомство' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Настроить позже' })).toBeInTheDocument()
    expect(screen.getByRole('progressbar', { name: 'Прогресс настройки Airi' })).toHaveAttribute(
      'aria-valuenow',
      '0',
    )

    fireEvent.click(screen.getByRole('button', { name: 'Начать знакомство' }))
    expect(screen.getByText('Какую роль ты представляешь для меня?')).toBeInTheDocument()
    expect(useSetupStore.getState().step).toBe(1)
  })

  it('пропуск сохраняет статус и не меняет рабочие настройки', async () => {
    const skip = vi.spyOn(api, 'skipSetup')
    await useSetupStore.getState().openWizard('first_run')
    render(<AiriSetupWizard />)

    fireEvent.click(screen.getByRole('button', { name: 'Настроить позже' }))

    await waitFor(() => expect(skip).toHaveBeenCalledOnce())
    expect(useSetupStore.getState().open).toBe(false)
    expect(useSetupStore.getState().status?.status).toBe('skipped')
    expect(useChatStore.getState().profile?.onboarding_completed).toBe(true)
  })

  it('поддерживает несколько ответов, приоритет, возврат назад и пропуск вопроса', async () => {
    await useSetupStore.getState().openWizard('first_run')
    render(<AiriSetupWizard />)
    fireEvent.click(screen.getByRole('button', { name: 'Начать знакомство' }))

    fireEvent.click(screen.getByRole('button', { name: /Близкий компаньон/ }))
    const creativeCard = screen.getByText('Партнёр по творчеству').closest('div.rounded-xl')
    expect(creativeCard).not.toBeNull()
    fireEvent.click(within(creativeCard as HTMLElement).getByRole('button', { name: /\+ Доп. роль/ }))
    expect(useSetupStore.getState().answers.role.primary).toBe('close_companion')
    expect(useSetupStore.getState().answers.role.secondary).toContain('creative_partner')

    fireEvent.click(screen.getByRole('button', { name: 'Далее' }))
    expect(screen.getByText('Какой характер тебе хотелось бы во мне видеть?')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /Тёплая и заботливая/ }))
    fireEvent.click(screen.getByRole('button', { name: '☆ Отметить важной' }))
    expect(useSetupStore.getState().answers.personality.priority).toEqual(['warm'])

    fireEvent.click(screen.getByRole('button', { name: 'Назад' }))
    expect(screen.getByText('Какую роль ты представляешь для меня?')).toBeInTheDocument()
    expect(useSetupStore.getState().answers.role.primary).toBe('close_companion')

    fireEvent.click(screen.getByRole('button', { name: 'Далее' }))
    fireEvent.click(screen.getByRole('button', { name: 'Пропустить вопрос' }))
    expect(useSetupStore.getState().step).toBe(10)
    expect(screen.getByText(/Вот какой компаньон получился/)).toBeInTheDocument()
  })

  it('показывает статусы возможностей, ограничения, редактирование и применяет настройки', async () => {
    const applySpy = vi.spyOn(api, 'applySetup')
    await useSetupStore.getState().openWizard('first_run')
    render(<AiriSetupWizard />)
    await useSetupStore.getState().setStep(7)

    fireEvent.click(screen.getByRole('button', { name: /Общаться голосом/ }))
    fireEvent.click(screen.getByRole('button', { name: /Иметь анимированный аватар/ }))
    expect(screen.getByText('Пока не поддерживается')).toBeInTheDocument()

    useSetupStore.getState().patchAnswer('role', { primary: 'close_companion' })
    await useSetupStore.getState().setStep(10)
    await screen.findByText(/Похоже, тебе нужен компаньон/)
    expect(screen.getByText('Чему она должна научиться')).toBeInTheDocument()
    expect(screen.getByText('Важные ограничения')).toBeInTheDocument()
    expect(screen.getAllByText(/Иметь анимированный аватар/).length).toBeGreaterThan(0)

    fireEvent.click(screen.getByRole('button', { name: 'Вернуться к вопросам' }))
    expect(useSetupStore.getState().step).toBe(1)
    await useSetupStore.getState().setStep(10)
    await screen.findByText(/Похоже, тебе нужен компаньон/)

    fireEvent.click(screen.getByRole('button', { name: 'Сохранить настройки' }))
    await waitFor(() => expect(applySpy).toHaveBeenCalledOnce())
    expect(useSetupStore.getState().open).toBe(false)
    expect(useSetupStore.getState().status?.status).toBe('completed')
    expect(useSetupStore.getState().status?.applied?.capabilities.desired_ids).toEqual([
      'voice_chat',
      'animated_avatar',
    ])
  })

  it('сохраняет и восстанавливает черновик после закрытия', async () => {
    const draftSpy = vi.spyOn(api, 'saveSetupDraft')
    await useSetupStore.getState().openWizard('first_run')
    const { unmount } = render(<AiriSetupWizard />)
    fireEvent.click(screen.getByRole('button', { name: 'Начать знакомство' }))
    fireEvent.click(screen.getByRole('button', { name: /Умный помощник/ }))
    await waitFor(() => expect(draftSpy).toHaveBeenCalled())

    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(useSetupStore.getState().open).toBe(false))
    unmount()

    await useSetupStore.getState().openWizard('first_run')
    render(<AiriSetupWizard />)
    expect(useSetupStore.getState().step).toBe(1)
    expect(useSetupStore.getState().answers.role.primary).toBe('smart_assistant')
    expect(screen.getByRole('button', { name: /Умный помощник/ })).toHaveAttribute(
      'aria-pressed',
      'true',
    )
  })

  it('показывает ошибки API и позволяет повторить', async () => {
    vi.spyOn(api, 'previewSetup').mockRejectedValueOnce(new Error('Сервер недоступен'))
    await useSetupStore.getState().openWizard('first_run')
    render(<AiriSetupWizard />)
    await useSetupStore.getState().setStep(10)

    expect(await screen.findByRole('alert')).toHaveTextContent('Сервер недоступен')
    fireEvent.click(screen.getByRole('button', { name: 'Повторить' }))
    await screen.findByText(/Похоже, тебе нужен компаньон|Давай знакомиться/)

    vi.spyOn(api, 'applySetup').mockRejectedValueOnce(new Error('Не удалось сохранить'))
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить настройки' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось сохранить')
    expect(useSetupStore.getState().open).toBe(true)
  })

  it('сохраняет ответы при сбое сохранения черновика на backend', async () => {
    vi.spyOn(api, 'saveSetupDraft').mockRejectedValueOnce(new Error('Нет связи'))
    await useSetupStore.getState().openWizard('first_run')
    render(<AiriSetupWizard />)
    fireEvent.click(screen.getByRole('button', { name: 'Начать знакомство' }))
    fireEvent.click(screen.getByRole('button', { name: /Близкий компаньон/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Далее' }))

    expect(useSetupStore.getState().answers.role.primary).toBe('close_companion')
    await waitFor(() =>
      expect(screen.getByRole('status')).toHaveTextContent('Черновик сохранён локально'),
    )
    expect(localStorage.getItem('airi.setup.draft')).toContain('close_companion')
  })

  it('корректно работает при узком окне и с клавиатурным закрытием', async () => {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 360 })
    await useSetupStore.getState().openWizard('first_run')
    render(<AiriSetupWizard />)
    expect(screen.getByRole('dialog')).toBeInTheDocument()
    fireEvent.keyDown(window, { key: 'Escape' })
    await waitFor(() => expect(useSetupStore.getState().open).toBe(false))
  })
})

describe('Интеграция с первым запуском и Settings', () => {
  it('при первом запуске открывает знакомство и возвращает к классической настройке голоса', async () => {
    useChatStore.setState({
      profile: { ...completedProfile, onboarding_completed: false },
    })
    render(<App />)

    await screen.findByRole('dialog', { name: 'Airi Setup Wizard' })
    fireEvent.click(screen.getByRole('button', { name: 'Настроить позже' }))

    await waitFor(() =>
      expect(screen.queryByRole('dialog', { name: 'Airi Setup Wizard' })).not.toBeInTheDocument(),
    )
    expect(screen.getByRole('heading', { name: 'Знакомство с Airi' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Прослушать фразу' })).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Пропустить (по умолчанию)' }))
    await waitFor(() => expect(useChatStore.getState().profile?.onboarding_completed).toBe(true))
  })

  it('повторный проход из Settings загружает текущие ответы и сохраняет вкладку «Личность»', async () => {
    const applied = normalizeAnswers(null)
    applied.role.primary = 'smart_assistant'
    applied.personality.selected = ['calm']
    useSetupStore.setState({
      status: {
        status: 'completed',
        schema_version: 1,
        has_draft: false,
        draft_step: 0,
        draft: null,
        applied,
        applied_at: new Date().toISOString(),
        updated_at: new Date().toISOString(),
        catalog: (await api.setupStatus()).catalog,
        suggested_answers: applied,
      },
    })
    useChatStore.setState({ settingsOpen: true })
    const input = {
      selectedDevice: '',
      setSelectedDevice: vi.fn(),
      devices: [],
      permission: 'granted',
      handsFreeEnabled: false,
      startHandsFree: vi.fn(),
      stopHandsFree: vi.fn(),
    } as unknown as Parameters<typeof SettingsModal>[0]['input']

    render(
      <>
        <SettingsModal input={input} />
        <AiriSetupWizard />
      </>,
    )

    expect(screen.getByRole('button', { name: 'Личность' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Настроить Airi заново' }))

    await waitFor(() => expect(useSetupStore.getState().open).toBe(true))
    expect(useSetupStore.getState().mode).toBe('rerun')
    expect(useSetupStore.getState().step).toBe(1)
    expect(useSetupStore.getState().answers.role.primary).toBe('smart_assistant')
    expect(screen.getByText(/Текущие настройки уже загружены/)).toBeInTheDocument()
  })

  it('не блокирует чат при пропущенном знакомстве и предлагает продолжить позже', async () => {
    await useSetupStore.getState().skip()
    render(<App />)
    await screen.findByText('Начните разговор')
    expect(screen.getByRole('button', { name: 'Продолжить знакомство' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Продолжить знакомство' }))
    await screen.findByRole('dialog', { name: 'Airi Setup Wizard' })
  })
})
