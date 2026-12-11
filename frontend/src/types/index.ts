export type Role = 'user' | 'assistant'
export type MessageStatus = 'pending' | 'completed' | 'failed'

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

export interface ChatSendMessage {
  type: 'chat.send'
  request_id: string
  session_id: string
  content: string
  model: string
}

export type ConnectionStatus = 'connecting' | 'connected' | 'disconnected'
export type OllamaStatus = 'checking' | 'available' | 'unavailable'
export type AppStatus = 'loading' | 'empty' | 'ready' | 'generating' | 'error'
