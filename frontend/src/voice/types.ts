export type VoiceState =
  | 'idle'
  | 'recording'
  | 'transcribing'
  | 'processing'
  | 'speaking'
  | 'error'

export interface VoiceComponentStatus {
  available: boolean
  provider: string
  model: string | null
  detail: string | null
}

export interface VoiceStatus {
  enabled: boolean
  stt: VoiceComponentStatus
  tts: VoiceComponentStatus
  max_recording_seconds: number
  max_upload_mb: number
}

export interface TranscriptionResult {
  text: string
  language: string
  duration_ms: number
  processing_time_ms: number
}

export interface TranscriptionResponse {
  success: boolean
  data: TranscriptionResult
  error: null
}

export interface AudioChunkMeta {
  segment_id: string
  chunk_index: number
  sample_format: string
  sample_rate: number
  channels: number
}

export type MicrophonePermission = 'prompt' | 'granted' | 'denied' | 'unsupported'
