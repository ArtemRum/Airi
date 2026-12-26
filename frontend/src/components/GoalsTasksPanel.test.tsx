import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/client'
import type { MemoryItem, MemoryItemDetail } from '../memory/types'
import { useMemoryStore } from '../stores/useMemoryStore'
import { GoalsTasksPanel } from './GoalsTasksPanel'

const base = {
  title: null,
  summary: null,
  importance: 0.6,
  confidence: 0.8,
  status: 'active' as const,
  created_at: '2026-12-26T10:00:00',
  updated_at: '2026-12-26T10:00:00',
  occurred_at: null,
  last_accessed_at: null,
  expires_at: null,
  session_id: null,
}

const goal: MemoryItem = {
  ...base,
  id: 'goal-1',
  kind: 'working',
  title: 'Финиш проекта',
  content: 'Закончить раздел памяти',
  metadata: { tags: [], details: {} },
}

const task: MemoryItem = {
  ...base,
  id: 'task-1',
  kind: 'prospective',
  title: 'Проверить тесты',
  content: 'Прогнать тесты памяти',
  metadata: {
    tags: [],
    details: { task_state: 'pending', due_at: '2026-12-27T09:00:00.000Z' },
  },
}

const detail = (item: MemoryItem): MemoryItemDetail => ({
  ...item,
  sources: [],
  relations: [],
})

describe('GoalsTasksPanel', () => {
  beforeEach(() => {
    useMemoryStore.setState({
      open: true,
      tab: 'goals',
      items: [goal, task],
      selected: null,
      loading: false,
      busy: false,
      error: null,
      notice: null,
      diary: [],
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('показывает цели и задачи раздельно', () => {
    render(<GoalsTasksPanel />)
    expect(screen.getByRole('region', { name: 'Цели и задачи' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Цели' })).toHaveTextContent(
      'Закончить раздел памяти',
    )
    expect(screen.getByRole('region', { name: 'Задачи' })).toHaveTextContent(
      'Прогнать тесты памяти',
    )
    expect(screen.getByText(/срок/)).toBeInTheDocument()
  })

  it('отмечает задачу выполненной', async () => {
    const stateSpy = vi
      .spyOn(api, 'memorySetProspective')
      .mockResolvedValue({ ...task, metadata: { tags: [], details: { task_state: 'completed' } } })
    vi.spyOn(api, 'memoryList').mockResolvedValue([])
    render(<GoalsTasksPanel />)

    fireEvent.click(screen.getByRole('button', { name: /Выполнено:/ }))

    await waitFor(() => expect(stateSpy).toHaveBeenCalledWith('task-1', 'completed'))
    await waitFor(() => expect(api.memoryList).toHaveBeenCalled())
  })

  it('создаёт задачу и цель с нужным kind', async () => {
    const createSpy = vi
      .spyOn(api, 'memoryCreate')
      .mockImplementation(async (payload) => ({ ...goal, ...payload } as MemoryItem))
    vi.spyOn(api, 'memoryGet').mockResolvedValue(detail(goal))
    vi.spyOn(api, 'memoryList').mockResolvedValue([goal, task])
    render(<GoalsTasksPanel />)

    fireEvent.change(screen.getByLabelText('Описание цели или задачи'), {
      target: { value: 'Купить продукты' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Добавить' }))
    await waitFor(() =>
      expect(createSpy).toHaveBeenCalledWith(
        expect.objectContaining({
          kind: 'prospective',
          content: 'Купить продукты',
          metadata: { details: { task_state: 'pending' } },
        }),
      ),
    )

    fireEvent.change(screen.getByLabelText('Тип записи'), { target: { value: 'goal' } })
    fireEvent.change(screen.getByLabelText('Описание цели или задачи'), {
      target: { value: 'Выучить Rust' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'Добавить' }))
    await waitFor(() =>
      expect(createSpy).toHaveBeenCalledWith(
        expect.objectContaining({ kind: 'working', content: 'Выучить Rust' }),
      ),
    )
  })

  it('завершает цель через архив', async () => {
    const archiveSpy = vi.spyOn(api, 'memoryArchive').mockResolvedValue(goal)
    vi.spyOn(api, 'memoryList').mockResolvedValue([task])
    render(<GoalsTasksPanel />)

    fireEvent.click(screen.getByRole('button', { name: /Завершить цель/ }))

    await waitFor(() => expect(archiveSpy).toHaveBeenCalledWith('goal-1'))
  })
})
