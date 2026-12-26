import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../api/client'
import type { MemoryDiagnostics, MemoryDiaryEntry } from '../memory/types'
import { useMemoryStore } from '../stores/useMemoryStore'
import { MemoryDiaryPanel } from './MemoryDiaryPanel'

const entry: MemoryDiaryEntry = {
  id: 'diary-1',
  entry_date: '2026-12-25',
  content: 'Сегодня мы говорили о проекте Airi и улучшили память.',
  source_count: 3,
  model: 'chat-model:latest',
  created_at: '2026-12-26T03:00:00',
  updated_at: '2026-12-26T03:00:00',
}

const diagnostics: MemoryDiagnostics = {
  fts_available: true,
  fts_probe: true,
  embedding_enabled: false,
  embedding_model: '',
  embedding_dimension: 0,
  vectors: 0,
  items_total: 0,
  items_active: 0,
  items_archived: 0,
  items_candidate: 0,
  items_searchable: 0,
  items_excluded_from_search: 0,
  items_with_embedding: 0,
  items_without_embedding: 0,
  items_with_stale_embedding: 0,
  orphan_embeddings: 0,
  fts_rows: 0,
  items_without_fts: 0,
  jobs: { queued: 0, running: 0, completed: 0, failed: 0 },
  embed_jobs_queued: 0,
  embed_jobs_running: 0,
  embed_jobs_completed: 0,
  embed_jobs_failed: 0,
  embed_jobs_indexed: 0,
  embed_jobs_skipped: 0,
}

describe('MemoryDiaryPanel', () => {
  beforeEach(() => {
    useMemoryStore.setState({
      open: true,
      tab: 'diary',
      diary: [entry],
      loading: false,
      busy: false,
      error: null,
      notice: null,
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('показывает записи дневника и обновляет его через консолидацию', async () => {
    const diarySpy = vi.spyOn(api, 'memoryDiary').mockResolvedValue([entry])
    const runSpy = vi
      .spyOn(api, 'memoryRunConsolidation')
      .mockResolvedValue({ ok: true, detail: {} })
    vi.spyOn(api, 'memoryDiagnostics').mockResolvedValue(diagnostics)
    vi.spyOn(api, 'memoryJobs').mockResolvedValue([])
    vi.spyOn(api, 'memoryAudit').mockResolvedValue([])
    vi.spyOn(api, 'memoryRuns').mockResolvedValue([])
    render(<MemoryDiaryPanel />)

    expect(screen.getByRole('region', { name: 'Дневник Airi' })).toBeInTheDocument()
    expect(screen.getByText('2026-12-25')).toBeInTheDocument()
    expect(screen.getByText(/улучшили память/)).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'Обновить дневник' }))

    await waitFor(() => expect(runSpy).toHaveBeenCalledOnce())
    await waitFor(() => expect(diarySpy).toHaveBeenCalled())
  })

  it('показывает пустое состояние', () => {
    useMemoryStore.setState({ diary: [] })
    render(<MemoryDiaryPanel />)
    expect(screen.getByText(/Дневник пока пуст/)).toBeInTheDocument()
  })
})
