import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api, ApiError } from '../api/client'
import type { MemoryDiagnostics } from '../memory/types'
import { useMemoryStore } from '../stores/useMemoryStore'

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

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((res) => {
    resolve = res
  })
  return { promise, resolve }
}

describe('useMemoryStore — диагностика', () => {
  beforeEach(() => {
    useMemoryStore.setState({
      diagnostics: null,
      diagnosticsLoading: false,
      diagnosticsError: null,
      error: null,
    })
  })

  afterEach(() => {
    vi.restoreAllMocks()
  })

  it('не запускает параллельный запрос, пока предыдущий в полёте', async () => {
    const pending = deferred<MemoryDiagnostics>()
    const diagnosticsSpy = vi.spyOn(api, 'memoryDiagnostics').mockReturnValue(pending.promise)
    const jobsSpy = vi.spyOn(api, 'memoryJobs').mockResolvedValue([])

    const first = useMemoryStore.getState().loadDiagnostics()
    expect(useMemoryStore.getState().diagnosticsLoading).toBe(true)

    await useMemoryStore.getState().loadDiagnostics()
    expect(diagnosticsSpy).toHaveBeenCalledTimes(1)
    expect(jobsSpy).toHaveBeenCalledTimes(1)

    pending.resolve(diagnostics)
    await first
    expect(useMemoryStore.getState().diagnosticsLoading).toBe(false)
    expect(useMemoryStore.getState().diagnostics).toEqual(diagnostics)
  })

  it('при ошибке сохраняет загруженную диагностику и показывает diagnosticsError', async () => {
    useMemoryStore.setState({ diagnostics })
    vi.spyOn(api, 'memoryDiagnostics').mockRejectedValue(new ApiError(500, 'Диагностика недоступна'))
    vi.spyOn(api, 'memoryJobs').mockResolvedValue([])

    await useMemoryStore.getState().loadDiagnostics()

    expect(useMemoryStore.getState().diagnosticsError).toBe('Диагностика недоступна')
    expect(useMemoryStore.getState().diagnostics).toEqual(diagnostics)
    expect(useMemoryStore.getState().diagnosticsLoading).toBe(false)
  })
})
