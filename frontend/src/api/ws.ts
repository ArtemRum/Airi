import type { ChatEvent, ChatSendMessage, ConnectionStatus } from '../types'

interface SocketHandlers {
  onStatus: (status: ConnectionStatus) => void
  onEvent: (event: ChatEvent) => void
}

function socketUrl(): string {
  const scheme = window.location.protocol === 'https:' ? 'wss' : 'ws'
  return `${scheme}://${window.location.host}/api/v1/ws`
}

/** Отдельный WebSocket-клиент с восстановлением соединения. */
export class ChatSocket {
  private socket: WebSocket | null = null
  private reconnectTimer: ReturnType<typeof setTimeout> | null = null
  private attempt = 0
  private stopped = false

  constructor(private readonly handlers: SocketHandlers) {}

  connect(): void {
    if (this.stopped) return
    this.handlers.onStatus('connecting')

    const socket = new WebSocket(socketUrl())
    this.socket = socket

    socket.onopen = () => {
      this.attempt = 0
      this.handlers.onStatus('connected')
    }

    socket.onmessage = (message) => {
      try {
        const event = JSON.parse(String(message.data)) as ChatEvent
        if (event && typeof event.type === 'string') this.handlers.onEvent(event)
      } catch {
        // игнорируем некорректные события от сервера
      }
    }

    socket.onerror = () => socket.close()

    socket.onclose = () => {
      if (this.socket !== socket) return
      this.socket = null
      if (this.stopped) return
      this.handlers.onStatus('disconnected')
      const delay = Math.min(1000 * 2 ** this.attempt, 10_000)
      this.attempt += 1
      this.reconnectTimer = setTimeout(() => this.connect(), delay)
    }
  }

  send(message: ChatSendMessage): boolean {
    if (!this.socket || this.socket.readyState !== WebSocket.OPEN) return false
    this.socket.send(JSON.stringify(message))
    return true
  }

  close(): void {
    this.stopped = true
    if (this.reconnectTimer) clearTimeout(this.reconnectTimer)
    this.socket?.close()
    this.socket = null
  }
}
