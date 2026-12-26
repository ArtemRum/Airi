export type MemoryKind =
  | 'short_term'
  | 'working'
  | 'episodic'
  | 'semantic'
  | 'procedural'
  | 'prospective'
  | 'core'

export type MemoryStatus = 'candidate' | 'active' | 'superseded' | 'archived'
export type MemoryEvidence = 'explicit' | 'observed' | 'inferred'

export interface MemoryMetadata {
  tags: string[]
  details: Record<string, string>
}

export interface MemorySource {
  id: string
  memory_item_id: string
  source_type: string
  source_id: string | null
  source_excerpt: string | null
  evidence_type: MemoryEvidence
  created_at: string
}

export interface MemoryRelation {
  id: string
  source_item_id: string
  target_item_id: string
  relation_type: string
  confidence: number
  created_at: string
}

export interface MemoryItem {
  id: string
  kind: MemoryKind
  title: string | null
  content: string
  summary: string | null
  importance: number
  confidence: number
  status: MemoryStatus
  created_at: string
  updated_at: string
  occurred_at: string | null
  last_accessed_at: string | null
  expires_at: string | null
  session_id: string | null
  metadata: MemoryMetadata
}

export interface MemoryItemDetail extends MemoryItem {
  sources: MemorySource[]
  relations: MemoryRelation[]
}

export interface MemoryContextItem {
  id: string
  kind: MemoryKind
  title: string | null
  content: string
  importance: number
  confidence: number
  sources: MemorySource[]
  score: number
  details: Record<string, string>
}

export interface MemoryContextPreview {
  session_id: string
  query: string
  items: MemoryContextItem[]
  prompt_block: string
  estimated_tokens: number
  token_budget: number
}

export interface MemorySuggestion {
  id: string
  target: string
  item_id: string | null
  payload: Record<string, unknown>
  created_at: string
}

export interface MemoryAudit {
  id: string
  item_id: string | null
  action: string
  actor: string
  source: string | null
  detail: Record<string, unknown>
  created_at: string
}

export interface MemoryJob {
  id: string
  kind: string
  status: string
  attempts: number
  run_after: string
  last_error: string | null
  result: Record<string, unknown> | null
}

export interface MemoryRun {
  id: string
  status: string
  stats: Record<string, unknown>
  started_at: string
  finished_at: string | null
  error: string | null
}

export interface MemoryDiagnostics {
  fts_available: boolean
  fts_probe: boolean
  embedding_enabled: boolean
  embedding_model: string
  embedding_dimension: number
  vectors: number
  items_total: number
  items_active: number
  items_archived: number
  items_candidate: number
  items_searchable: number
  items_excluded_from_search: number
  items_with_embedding: number
  items_without_embedding: number
  items_with_stale_embedding: number
  orphan_embeddings: number
  fts_rows: number
  items_without_fts: number
  jobs: Record<string, number>
  embed_jobs_queued: number
  embed_jobs_running: number
  embed_jobs_completed: number
  embed_jobs_failed: number
  embed_jobs_indexed: number
  embed_jobs_skipped: number
}

export interface MemoryActionResult {
  ok: boolean
  detail: Record<string, unknown>
}

export interface MemoryImportResult {
  imported: number
  duplicates: number
  invalid: number
  relations: number
}

export interface MemoryDiaryEntry {
  id: string
  entry_date: string
  content: string
  source_count: number
  model: string | null
  created_at: string
  updated_at: string
}

export interface MemoryCreatePayload {
  kind: MemoryKind
  content: string
  title?: string | null
  summary?: string | null
  importance?: number
  confidence?: number
  status?: MemoryStatus
  expires_at?: string | null
  session_id?: string | null
  metadata?: Partial<MemoryMetadata>
}

export type MemoryUpdatePayload = Partial<MemoryCreatePayload>
