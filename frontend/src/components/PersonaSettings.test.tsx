import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/client'
import { TRAIT_FALLBACKS } from '../persona/types'
import type { PersonaConfig, PersonaIdentity } from '../persona/types'
import { useChatStore } from '../stores/useChatStore'
import { usePersonaStore } from '../stores/usePersonaStore'
import type { VoiceInputController } from '../voice/hooks/useVoiceInput'
import { PersonaSettings } from './PersonaSettings'
import { SettingsModal } from './SettingsModal'

function makeConfig(): PersonaConfig {
  const identity: PersonaIdentity = {
    name: 'Airi',
    self_description: 'Дружелюбный компаньон',
    role: 'Помощница и собеседница',
    values: ['Честность'],
    principles: ['Не выдумывать факты'],
    boundaries: ['Не хранить секреты'],
    quirks: ['Любит метафоры'],
    self_concept: 'Я рядом, когда нужна помощь',
  }
  const traits = TRAIT_FALLBACKS.map((preset, index) => ({
    ...preset,
    baseline: 0.5,
    learned_adjustment: index === 0 ? 0.1 : 0,
    effective_value: index === 0 ? 0.6 : 0.5,
    locked: false,
    initial_baseline: 0.5,
  }))
  const affect = {
    current: {
      valence: 0.2,
      arousal: 0.4,
      engagement: 0.6,
      tension: 0.1,
      energy: 0.5,
      updated_at: '2026-01-01T10:00:00Z',
    },
    config: {
      enabled: true,
      decay_rate: 0.1,
      transition_limit: 0.3,
      min_delta: 0.05,
      baseline: {
        valence: 0,
        arousal: 0.35,
        engagement: 0.55,
        tension: 0.2,
        energy: 0.45,
      },
    },
  }
  const initiative = {
    level: 'balanced' as const,
    cooldown_seconds: 60,
    max_per_hour: 3,
    paused: false,
    categories: {
      conversational: true,
      contextual: true,
      memory: false,
      task: true,
    },
  }
  const adaptation = {
    enabled: false,
    mode: 'manual' as const,
    max_change_per_period: 0.05,
    period_days: 7,
  }
  const proposals: PersonaConfig['proposals'] = [
    {
      id: 'p1',
      kind: 'trait_change',
      trait: 'warmth',
      delta: 0.05,
      reason: 'Предложение по теплоте',
      sources: ['разговор 1', 'разговор 2'],
      confidence: 0.8,
      status: 'pending',
      created_at: '2026-01-01T10:00:00Z',
      resolved_at: null,
    },
    {
      id: 'p2',
      kind: 'trait_change',
      trait: 'curiosity',
      delta: -0.03,
      reason: 'Предложение по любопытству',
      sources: ['разговор 3'],
      confidence: 0.6,
      status: 'pending',
      created_at: '2026-01-02T10:00:00Z',
      resolved_at: null,
    },
  ]
  const config: PersonaConfig = {
    identity,
    traits,
    affect,
    initiative,
    adaptation,
    proposals,
    history: [],
    config_version: 1,
    identity_warnings: [],
    snapshot: {
      identity,
      personality: {
        baseline: { warmth: 0.5 },
        learned_adjustment: { warmth: 0.1 },
        effective_traits: { warmth: 0.6 },
      },
      affective_state: affect.current,
      expression_context: {
        emotion: 'спокойствие',
        intensity: 0.4,
        delivery: 'ровно',
        confidence: 0.7,
      },
      interaction_preferences: '',
      initiative_policy: initiative,
      config_version: 1,
    },
  }
  return config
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

describe('PersonaSettings', () => {
  beforeEach(() => {
    vi.spyOn(api, 'persona').mockResolvedValue(makeConfig())
    usePersonaStore.setState({
      loaded: false,
      loading: false,
      busy: false,
      error: null,
      notice: null,
      config: null,
      draft: null,
      section: 'identity',
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('загружает настройки из backend и показывает состояние загрузки', async () => {
    let resolve!: (value: PersonaConfig) => void
    vi.spyOn(api, 'persona').mockReturnValue(
      new Promise<PersonaConfig>((resolvePromise) => {
        resolve = resolvePromise
      }),
    )

    render(<PersonaSettings />)
    expect(screen.getByRole('status')).toHaveTextContent('Загружаем настройки личности')
    expect(api.persona).toHaveBeenCalledTimes(1)

    resolve(makeConfig())
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')

    fireEvent.click(screen.getByRole('button', { name: 'Характер' }))
    expect(screen.getByLabelText('Теплота (базовое значение)')).toBeInTheDocument()
    expect(screen.getByText('Привычка: +10%')).toBeInTheDocument()
  })

  it('показывает ошибку загрузки и повторяет запрос', async () => {
    vi.spyOn(api, 'persona')
      .mockRejectedValueOnce(new Error('Сервер недоступен'))
      .mockResolvedValueOnce(makeConfig())

    render(<PersonaSettings />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Сервер недоступен')

    fireEvent.click(screen.getByRole('button', { name: 'Повторить загрузку' }))
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    expect(api.persona).toHaveBeenCalledTimes(2)
  })

  it('редактирует идентичность, сохраняет её и сохраняет после повторной загрузки', async () => {
    const initial = makeConfig()
    const saved = { ...initial, identity: { ...initial.identity, name: 'Аэри' } }
    vi.spyOn(api, 'persona').mockResolvedValueOnce(initial).mockResolvedValue(saved)
    vi.spyOn(api, 'patchPersonaIdentity').mockImplementation(
      async (patch) => ({ ...saved.identity, ...patch }),
    )

    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')

    fireEvent.change(screen.getByLabelText('Имя Airi'), { target: { value: 'Аэри' } })
    expect(screen.getByText('Несохранённые изменения')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить идентичность' }))

    await waitFor(() =>
      expect(api.patchPersonaIdentity).toHaveBeenCalledWith(
        expect.objectContaining({ name: 'Аэри' }),
      ),
    )
    expect(await screen.findByText('Идентичность сохранена.')).toBeInTheDocument()
    expect(screen.queryByText('Несохранённые изменения')).not.toBeInTheDocument()

    await act(async () => {
      await usePersonaStore.getState().load()
    })
    expect(screen.getByLabelText('Имя Airi')).toHaveValue('Аэри')
  })

  it('изменяет черту и сохраняет базовое значение в 0..1', async () => {
    const initial = makeConfig()
    vi.spyOn(api, 'patchPersonaTrait').mockImplementation(async (name, patch) => ({
      ...initial.traits[0],
      trait: name,
      ...patch,
      effective_value: 0.8,
    }))

    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Характер' }))

    fireEvent.change(screen.getByLabelText('Теплота (базовое значение)'), {
      target: { value: '70' },
    })
    expect(screen.getByText('Задано: 70%')).toBeInTheDocument()
    expect(screen.getByText('Несохранённые изменения')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Сохранить изменения' }))
    await waitFor(() =>
      expect(api.patchPersonaTrait).toHaveBeenCalledWith('warmth', {
        baseline: 0.7,
        locked: false,
      }),
    )
    expect(await screen.findByText('Изменения характера сохранены.')).toBeInTheDocument()
  })

  it('сбрасывает приобретённое изменение черты', async () => {
    const initial = makeConfig()
    vi.spyOn(api, 'resetPersonaTrait').mockResolvedValue({
      ...initial.traits[0],
      learned_adjustment: 0,
      effective_value: 0.5,
    })

    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Характер' }))

    fireEvent.click(screen.getByRole('button', { name: 'Сбросить приобретённое: Теплота' }))
    await waitFor(() => expect(api.resetPersonaTrait).toHaveBeenCalledWith('warmth'))
    const warmthCard = screen.getByLabelText('Теплота (базовое значение)').closest('div')
    expect(warmthCard).not.toBeNull()
    expect(within(warmthCard as HTMLElement).getByText('Привычка: 0%')).toBeInTheDocument()
    expect(await screen.findByText('Приобретённые изменения сброшены.')).toBeInTheDocument()
  })

  it('показывает эмоции и сохраняет их настройки и сброс состояния', async () => {
    const initial = makeConfig()
    vi.spyOn(api, 'patchPersonaAffectConfig').mockImplementation(async (patch) => ({
      ...initial.affect.config,
      ...patch,
      baseline: { ...initial.affect.config.baseline, ...patch.baseline },
    }))
    vi.spyOn(api, 'resetPersonaState').mockResolvedValue(initial.affect.current)

    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Эмоции' }))

    expect(screen.getAllByText('Валентность').length).toBeGreaterThan(0)
    expect(screen.getAllByText('Вовлечённость').length).toBeGreaterThan(0)
    expect(screen.queryByLabelText('Валентность')).not.toBeInTheDocument()

    fireEvent.click(screen.getByLabelText('Учитывать эмоциональное состояние'))
    fireEvent.change(screen.getByLabelText('Скорость затухания'), { target: { value: '0.5' } })
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить настройки эмоций' }))

    await waitFor(() =>
      expect(api.patchPersonaAffectConfig).toHaveBeenCalledWith(
        expect.objectContaining({ enabled: false, decay_rate: 0.5 }),
      ),
    )

    fireEvent.click(screen.getByRole('button', { name: 'Сбросить состояние к базовому' }))
    await waitFor(() => expect(api.resetPersonaState).toHaveBeenCalled())
    expect(await screen.findByText('Состояние возвращено к базовому.')).toBeInTheDocument()
  })

  it('сохраняет уровень инициативности, паузу и категории', async () => {
    const initial = makeConfig()
    vi.spyOn(api, 'patchPersonaInitiative').mockImplementation(async (patch) => ({
      ...initial.initiative,
      ...patch,
      categories: { ...initial.initiative.categories, ...patch.categories },
    }))

    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Инициатива' }))

    fireEvent.change(screen.getByLabelText('Общий уровень инициативы'), {
      target: { value: 'high' },
    })
    fireEvent.change(screen.getByLabelText('Пауза между инициативами'), {
      target: { value: '120' },
    })
    fireEvent.click(screen.getByLabelText('Поставить инициативу на паузу'))
    fireEvent.click(screen.getByLabelText('Инициатива: По воспоминаниям'))
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить инициативность' }))

    await waitFor(() =>
      expect(api.patchPersonaInitiative).toHaveBeenCalledWith(
        expect.objectContaining({
          level: 'high',
          cooldown_seconds: 120,
          paused: true,
          categories: expect.objectContaining({ memory: true }),
        }),
      ),
    )
    expect(await screen.findByText('Настройки инициативности сохранены.')).toBeInTheDocument()
  })

  it('принимает и отклоняет предложения и показывает историю', async () => {
    const initial = makeConfig()
    vi.spyOn(api, 'acceptPersonaProposal').mockResolvedValue({
      ...initial.proposals[0],
      status: 'accepted',
      resolved_at: '2026-01-03T10:00:00Z',
    })
    vi.spyOn(api, 'rejectPersonaProposal').mockResolvedValue({
      ...initial.proposals[1],
      status: 'rejected',
      resolved_at: '2026-01-03T10:00:00Z',
    })
    vi.spyOn(api, 'personaHistory').mockResolvedValue([
      {
        id: 'h1',
        entity: 'trait',
        action: 'accepted',
        source: 'proposal:p1',
        reason: 'Предложение принято пользователем',
        created_at: '2026-01-03T10:00:00Z',
        before: {},
        after: {},
      },
    ])

    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Адаптация' }))

    expect(screen.getByText('Предложение по теплоте')).toBeInTheDocument()
    expect(screen.getByText(/источники: разговор 1, разговор 2/i)).toBeInTheDocument()
    expect(screen.getByText('Изменений пока нет.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Принять предложение p1' }))
    await waitFor(() => expect(api.acceptPersonaProposal).toHaveBeenCalledWith('p1'))
    expect(await screen.findByText('Предложение принято.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Принять предложение p1' })).not.toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Отклонить предложение p2' }))
    await waitFor(() => expect(api.rejectPersonaProposal).toHaveBeenCalledWith('p2'))
    expect(await screen.findByText('Предложение отклонено.')).toBeInTheDocument()
    expect(await screen.findByText(/Предложение принято пользователем/)).toBeInTheDocument()
    expect(screen.getByText('Новых предложений нет.')).toBeInTheDocument()
  })

  it('сохраняет черновик при закрытии и восстанавливает его при повторном открытии', async () => {
    useChatStore.setState({
      profile: {
        name: 'Airi',
        persona: 'Тестовый компаньон',
        preferences: '',
        voice_description: 'Тёплый голос',
        onboarding_completed: true,
        updated_at: new Date().toISOString(),
      },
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

    render(<SettingsModal input={fakeInput()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Личность' }))
    const input = await screen.findByLabelText('Имя Airi')
    fireEvent.change(input, { target: { value: 'Черновик Айри' } })
    expect(usePersonaStore.getState().draft?.identity.name).toBe('Черновик Айри')

    fireEvent.click(screen.getByRole('button', { name: 'Закрыть настройки' }))
    expect(screen.queryByLabelText('Имя Airi')).not.toBeInTheDocument()
    expect(usePersonaStore.getState().draft?.identity.name).toBe('Черновик Айри')

    act(() => {
      useChatStore.setState({ settingsOpen: true })
    })
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Черновик Айри')
    expect(screen.getByText('Несохранённые изменения')).toBeInTheDocument()
    expect(api.persona).toHaveBeenCalledTimes(1)
  })

  it('предпросмотр показывает черновик поверх сохранённых данных', async () => {
    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')

    fireEvent.change(screen.getByLabelText('Имя Airi'), { target: { value: 'Черновик' } })
    fireEvent.click(screen.getByRole('button', { name: 'Предпросмотр' }))

    expect(screen.getByText('Черновик')).toBeInTheDocument()
    expect(screen.getByText('Черновик не сохранён')).toBeInTheDocument()
    expect(screen.getByText('Версия конфигурации:')).toBeInTheDocument()
    expect(screen.getByText('1')).toBeInTheDocument()
  })

  it('восстанавливает исходную черту и сбрасывает все приобретённые изменения', async () => {
    const initial = makeConfig()
    vi.spyOn(api, 'restorePersonaTraitBaseline').mockResolvedValue({
      ...initial.traits[0],
      baseline: 0.5,
      learned_adjustment: 0,
      effective_value: 0.5,
    })
    vi.spyOn(api, 'resetPersonaAdjustments').mockResolvedValue({ reset_count: 2 })
    vi.spyOn(api, 'personaTraits').mockResolvedValue(
      initial.traits.map((item) => ({
        ...item,
        learned_adjustment: 0,
        effective_value: item.baseline,
      })),
    )

    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Характер' }))

    fireEvent.click(screen.getByRole('button', { name: 'Вернуть исходное: Теплота' }))
    await waitFor(() => expect(api.restorePersonaTraitBaseline).toHaveBeenCalledWith('warmth'))
    expect(await screen.findByText('Исходное значение восстановлено.')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Адаптация' }))
    fireEvent.click(screen.getByRole('button', { name: 'Сбросить все приобретённые изменения' }))
    await waitFor(() => expect(api.resetPersonaAdjustments).toHaveBeenCalled())
    expect(api.personaTraits).toHaveBeenCalled()
    expect(await screen.findByText('Сброшено приобретённых изменений: 2.')).toBeInTheDocument()
  })

  it('сохраняет правила адаптации и показывает ошибку при неудачном запросе', async () => {
    const initial = makeConfig()
    vi.spyOn(api, 'patchPersonaAdaptation')
      .mockRejectedValueOnce(new Error('Не удалось сохранить адаптацию'))
      .mockImplementation(async (patch) => ({ ...initial.adaptation, ...patch }))

    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Адаптация' }))

    fireEvent.click(screen.getByLabelText('Разрешить адаптацию'))
    fireEvent.change(screen.getByLabelText('Режим адаптации'), {
      target: { value: 'auto_small' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить правила адаптации' }))

    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось сохранить адаптацию')
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить правила адаптации' }))

    await waitFor(() =>
      expect(api.patchPersonaAdaptation).toHaveBeenCalledWith(
        expect.objectContaining({ enabled: true, mode: 'auto_small' }),
      ),
    )
    expect(await screen.findByText('Правила адаптации сохранены.')).toBeInTheDocument()
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
  })

  it('fallback-значения совпадают с backend при неполном ответе API', async () => {
    vi.spyOn(api, 'persona').mockResolvedValue({} as PersonaConfig)
    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    const state = usePersonaStore.getState()
    expect(state.draft?.affect.current.valence).toBe(0.25)
    expect(state.draft?.affect.current.engagement).toBe(0.6)
    expect(state.draft?.affect.config.decay_rate).toBe(0.4)
    expect(state.draft?.affect.config.transition_limit).toBe(0.25)
    expect(state.draft?.affect.config.min_delta).toBe(0.01)
    expect(state.draft?.affect.config.baseline.tension).toBe(0.15)
    expect(state.draft?.initiative.cooldown_seconds).toBe(600)
    expect(state.draft?.initiative.categories.task).toBe(false)
    expect(state.draft?.adaptation.enabled).toBe(true)
    expect(state.draft?.snapshot.expression_context.emotion).toBe('neutral')
  })

  it('предпросмотр показывает self_description и пересчитывает черты и выражение из черновика', async () => {
    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Характер' }))
    fireEvent.change(screen.getByLabelText('Теплота (базовое значение)'), {
      target: { value: '85' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Предпросмотр' }))

    expect(screen.getByText('Дружелюбный компаньон')).toBeInTheDocument()
    expect(screen.getByText('Я рядом, когда нужна помощь')).toBeInTheDocument()
    expect(screen.getByText('Не выдумывать факты')).toBeInTheDocument()
    expect(screen.getByText('Любит метафоры')).toBeInTheDocument()
    expect(screen.getAllByText('95%').length).toBeGreaterThan(0)
    // Выражение пересчитано из черновика: высокая теплота даёт тёплую подачу.
    expect(screen.getByText('тепло')).toBeInTheDocument()
    expect(screen.queryByText(/Последнее выражение/)).not.toBeInTheDocument()
  })

  it('показывает длинные Identity-поля и предупреждения об ограничениях контекста', async () => {
    const initial = makeConfig()
    const longValue = 'Очень длинная ценность '.repeat(10).trim()
    const withWarnings: PersonaConfig = {
      ...initial,
      identity: { ...initial.identity, values: [longValue] },
      identity_warnings: ['values: 2 элем. не помещено в контекст.'],
    }
    vi.spyOn(api, 'persona').mockResolvedValue(withWarnings)
    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    expect(screen.getByRole('alert')).toHaveTextContent('values: 2 элем. не помещено')
    fireEvent.click(screen.getByRole('button', { name: 'Предпросмотр' }))
    expect(screen.getByText(longValue)).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('не поместится в контекст')
  })

  it('предпросмотр отражает черновик инициативы без сохранения', async () => {
    render(<PersonaSettings />)
    expect(await screen.findByLabelText('Имя Airi')).toHaveValue('Airi')
    fireEvent.click(screen.getByRole('button', { name: 'Инициатива' }))
    fireEvent.change(screen.getByLabelText('Общий уровень инициативы'), {
      target: { value: 'high' },
    })
    fireEvent.click(screen.getByLabelText('Поставить инициативу на паузу'))
    fireEvent.click(screen.getByRole('button', { name: 'Предпросмотр' }))
    expect(screen.getByText('Высокий')).toBeInTheDocument()
    expect(screen.getByText('на паузе')).toBeInTheDocument()
    expect(screen.getByText('Черновик не сохранён')).toBeInTheDocument()
  })
})
