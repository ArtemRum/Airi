import { act, fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/client'
import type { MemoryDiagnostics } from '../memory/types'
import { MemoryBrowser } from './MemoryBrowser'
import { useMemoryStore } from '../stores/useMemoryStore'

const item = {
  id: 'memory-1',
  kind: 'semantic' as const,
  title: 'Проект Airi',
  content: 'Пользователь работает над проектом Airi',
  summary: null,
  importance: 0.8,
  confidence: 0.9,
  status: 'active' as const,
  created_at: '2026-12-15T10:00:00',
  updated_at: '2026-12-15T10:00:00',
  occurred_at: null,
  last_accessed_at: null,
  expires_at: null,
  session_id: null,
  metadata: { tags: [], details: {} },
}

const diagnostics: MemoryDiagnostics = {
  fts_available: true,
  fts_probe: true,
  embedding_enabled: true,
  embedding_model: 'local-embed',
  embedding_dimension: 384,
  vectors: 3,
  items_total: 7,
  items_active: 5,
  items_archived: 1,
  items_candidate: 1,
  items_searchable: 5,
  items_excluded_from_search: 2,
  items_with_embedding: 3,
  items_without_embedding: 4,
  items_with_stale_embedding: 1,
  orphan_embeddings: 0,
  fts_rows: 5,
  items_without_fts: 2,
  jobs: { queued: 0, running: 0, completed: 5, failed: 2 },
  embed_jobs_queued: 0,
  embed_jobs_running: 1,
  embed_jobs_completed: 5,
  embed_jobs_failed: 2,
  embed_jobs_indexed: 5,
  embed_jobs_skipped: 1,
}

async function flushPromises() {
  await act(async () => {
    await Promise.resolve()
    await Promise.resolve()
    await Promise.resolve()
  })
}

describe('MemoryBrowser', () => {
  beforeEach(() => {
    useMemoryStore.setState({
      open: true,
      tab: 'overview',
      query: '',
      items: [item],
      selected: null,
      suggestions: [],
      diagnostics: null,
      diagnosticsLoading: false,
      diagnosticsError: null,
      jobs: [],
      loading: false,
      busy: false,
      error: null,
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('показывает разделы, список и действия выбранной записи', async () => {
    render(<MemoryBrowser />)
    expect(screen.getByRole('dialog', { name: 'Управление памятью' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Эпизоды' })).toBeInTheDocument()
    expect(screen.getByText('Проект Airi')).toBeInTheDocument()

    fireEvent.click(screen.getByText('Проект Airi'))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Редактировать' })).toBeInTheDocument(),
    )
    expect(screen.getByRole('button', { name: 'В архив' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Удалить' })).toBeInTheDocument()
  })

  it('позволяет редактировать содержимое и сохранять запись', async () => {
    render(<MemoryBrowser />)
    fireEvent.click(screen.getByText('Проект Airi'))
    await waitFor(() =>
      expect(screen.getByRole('button', { name: 'Редактировать' })).toBeInTheDocument(),
    )
    fireEvent.click(screen.getByRole('button', { name: 'Редактировать' }))
    const input = screen.getByLabelText('Редактирование содержимого')
    fireEvent.change(input, { target: { value: 'Изменённый факт' } })
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить' }))
    await waitFor(() =>
      expect(useMemoryStore.getState().selected?.content).toBe('Изменённый факт'),
    )
  })

  it('показывает пустое состояние и ошибки', async () => {
    vi.spyOn(api, 'memoryList').mockResolvedValueOnce([])
    useMemoryStore.setState({ items: [] })
    render(<MemoryBrowser />)
    await waitFor(() =>
      expect(screen.getByText('В этом разделе пока пусто.')).toBeInTheDocument(),
    )
    useMemoryStore.setState({ error: 'Память недоступна' })
    await waitFor(() =>
      expect(screen.getByRole('alert')).toHaveTextContent('Память недоступна'),
    )
  })

  it('показывает отдельные счётчики диагностики вместо одной суммы задач', async () => {
    vi.spyOn(api, 'memoryDiagnostics').mockResolvedValue(diagnostics)
    render(<MemoryBrowser />)

    await waitFor(() => expect(screen.getByText('Векторов: 3')).toBeInTheDocument())
    expect(screen.getByText('FTS5: вкл')).toBeInTheDocument()
    expect(screen.getByText('Embeddings: local-embed')).toBeInTheDocument()
    expect(screen.getByText('Без embeddings: 4')).toBeInTheDocument()
    expect(screen.getByText('В очереди: 0')).toBeInTheDocument()
    expect(screen.getByText('Выполняется: 1')).toBeInTheDocument()
    expect(screen.getByText('Завершено: 5')).toBeInTheDocument()
    expect(screen.getByText('Ошибки: 2')).toBeInTheDocument()
    expect(screen.getByText('Индексация: пропущено 1')).toBeInTheDocument()
    expect(screen.queryByText(/задач в очереди/)).not.toBeInTheDocument()
  })

  it('кнопка «Обновить» повторно запрашивает диагностику', async () => {
    const spy = vi.spyOn(api, 'memoryDiagnostics').mockResolvedValue(diagnostics)
    render(<MemoryBrowser />)

    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1))
    fireEvent.click(screen.getByRole('button', { name: 'Обновить' }))
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(2))
  })

  it('останавливает периодический опрос после закрытия Memory Browser', async () => {
    vi.useFakeTimers()
    try {
      const spy = vi.spyOn(api, 'memoryDiagnostics').mockResolvedValue(diagnostics)
      render(<MemoryBrowser />)
      await flushPromises()
      expect(spy).toHaveBeenCalledTimes(1)

      await act(async () => {
        await vi.advanceTimersByTimeAsync(20_000)
      })
      expect(spy).toHaveBeenCalledTimes(2)

      await act(async () => {
        useMemoryStore.getState().setOpen(false)
      })
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument()

      await act(async () => {
        await vi.advanceTimersByTimeAsync(60_000)
      })
      expect(spy).toHaveBeenCalledTimes(2)
    } finally {
      vi.useRealTimers()
    }
  })
})
