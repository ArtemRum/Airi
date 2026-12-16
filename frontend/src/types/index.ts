export type Role = 'user' | 'assistant'
export type MessageStatus = 'pending' | 'completed' | 'failed' | 'interrupted'

export interface Message {
  id: string
  session_id: string
  role: Role
  content: string
  status: MessageStatus
  model: string | null
  created_at: string
}

export interface Conversation {
  id: string
  title: string
  created_at: string
  updated_at: string
}

export interface ModelInfo {
  name: string
  size: number | null
  modified_at: string | null
}

export interface HealthResponse {
  status: string
  app: string
  ollama: {
    available: boolean
    base_url: string
  }
}

export type ChatEvent =
  | {
      type: 'chat.started'
      request_id: string
      payload: { user_message_id: string; assistant_message_id: string }
    }
  | {
      type: 'chat.delta'
      request_id: string
      payload: { content: string }
    }
  | {
      type: 'chat.completed'
      request_id: string
      payload: { message_id: string; content: string }
    }
  | {
      type: 'chat.error'
      request_id: string
      payload: { code: string; message: string }
    }
  | {
      type: 'chat.interrupted'
      request_id: string
      payload: { message_id: string; spoken_text: string; status: 'interrupted' }
    }
  | {
      type: 'voice.segment.started'
      request_id: string
      payload: {
        segment_id: string
        text: string
        emotion?: string
        delivery?: string
        filler?: boolean
      }
    }
  | {
      type: 'voice.audio_segment'
      request_id: string
      payload: {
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
    }
  | {
      type: 'voice.segment.end'
      request_id: string
      payload: { segment_id: string; chunk_count: number }
    }
  | {
      type: 'voice.playback.finished'
      request_id: string
      payload: { message_id: string; spoken_text: string; status: 'completed' }
    }
  | {
      type: 'voice.unavailable'
      request_id: string
      payload: { code: string; message: string }
    }

export interface VoiceSettings {
  speed: number
  volume: number
  profile_id: string
}

export interface ChatSendMessage {
  type: 'chat.send'
  request_id: string
  session_id: string
  content: string
  model: string
  response_mode?: 'text' | 'voice'
  voice_settings?: VoiceSettings
}

export interface ChatInterruptMessage {
  type: 'chat.interrupt'
  request_id: string
}

export interface PlaybackAckMessage {
  type: 'voice.playback.ack'
  request_id: string
  payload: { segment_id: string }
}

export type OutgoingMessage = ChatSendMessage | ChatInterruptMessage | PlaybackAckMessage

export interface AiriProfile {
  name: string
  persona: string
  preferences: string
  voice_description: string
  onboarding_completed: boolean
  updated_at: string
}

export type ConnectionStatus = 'connecting' | 'connected' | 'disconnected'
export type OllamaStatus = 'checking' | 'available' | 'unavailable'
export type AppStatus = 'loading' | 'empty' | 'ready' | 'generating' | 'error'
