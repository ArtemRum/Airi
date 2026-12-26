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

export type TTSProviderId = 'qwen3_tts' | 'piper'

export interface VoiceProviderOption {
  id: TTSProviderId
  name: string
  available: boolean
  detail: string | null
}

export interface VoiceStatus {
  enabled: boolean
  stt: VoiceComponentStatus
  tts: VoiceComponentStatus
  max_recording_seconds: number
  max_upload_mb: number
  tts_providers?: VoiceProviderOption[]
  selected_tts_provider?: TTSProviderId | null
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

/** Один полный PCM-аудиоблок, соответствующий целой фразе или филлеру. */
export interface AudioSegmentMeta {
  segment_id: string
  sample_format: string
  sample_rate: number
  channels: number
  byte_length: number
  loop?: boolean
  fade_in_ms?: number
  fade_out_ms?: number
  volume?: number
}

export type MicrophonePermission = 'prompt' | 'granted' | 'denied' | 'unsupported'


export interface VoiceProfileOption {
  id: string
  name: string
}

export interface VoiceProfilesResponse {
  profiles: VoiceProfileOption[]
  default_profile: string
  error?: string
}

export interface VoiceProfileCreatedResponse extends VoiceProfileOption {
  description: string
}

export interface VoiceMetrics {
  enabled?: boolean
  counters?: Record<string, number>
  last?: Record<string, unknown> | null
  profile_id?: string
  fillers?: Record<string, unknown>
}
