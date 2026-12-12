import { act, renderHook } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { ChatSocket } from '../../api/ws'
import { useChatStore } from '../../stores/useChatStore'
import { AudioCapture } from '../audio/audioCapture'
import { useVoiceInput } from './useVoiceInput'

vi.mock('../audio/audioCapture', () => {
  class FakeAudioCapture {
    static instances: FakeAudioCapture[] = []
    static fail = false
    onLimit: (() => void) | null = null
    isRecording = false

    constructor() {
      FakeAudioCapture.instances.push(this)
    }

    async start() {
      if (FakeAudioCapture.fail) throw new Error('NotAllowedError')
      this.isRecording = true
    }

    stop() {
      this.isRecording = false
      return { blob: new Blob(['x']), sampleRate: 16000, durationMs: 1000 }
    }

    cancel() {
      this.isRecording = false
    }

    static async listDevices() {
      return []
    }
  }
  return { AudioCapture: FakeAudioCapture }
})

describe('useVoiceInput', () => {
  beforeEach(() => {
    Object.defineProperty(navigator, 'permissions', {
      configurable: true,
      value: {
        query: vi.fn(async () => ({ state: 'granted', onchange: null })),
      },
    })
    const send = vi.fn(() => true)
    useChatStore.setState({
      activeSessionId: 'session-1',
      model: 'fake:latest',
      status: 'ready',
      ollama: 'available',
      connection: 'connected',
      voiceState: 'idle',
      voiceError: null,
      recognizedText: null,
      activeRequestId: null,
      socket: { send, sendInterrupt: vi.fn(), close: vi.fn() } as unknown as ChatSocket,
    })
    ;(AudioCapture as unknown as { instances: unknown[] }).instances = []
    ;(AudioCapture as unknown as { fail: boolean }).fail = false
  })

  it('записывает, распознаёт и отправляет текст в чат', async () => {
    const { result } = renderHook(() => useVoiceInput())

    await act(async () => {
      await result.current.start()
    })
    expect(useChatStore.getState().voiceState).toBe('recording')

    await act(async () => {
      await result.current.stop()
    })

    expect(useChatStore.getState().voiceState).toBe('processing')
    expect(useChatStore.getState().recognizedText).toBe('Привет')
    const send = useChatStore.getState().socket!.send as ReturnType<typeof vi.fn>
    expect(send).toHaveBeenCalledWith(
      expect.objectContaining({ type: 'chat.send', content: 'Привет', response_mode: 'voice' }),
    )
  })

  it('показывает ошибку при отказе в доступе к микрофону', async () => {
    ;(AudioCapture as unknown as { fail: boolean }).fail = true
    const { result } = renderHook(() => useVoiceInput())

    await act(async () => {
      await result.current.start()
    })

    expect(useChatStore.getState().voiceState).toBe('error')
    expect(useChatStore.getState().voiceError).toContain('NotAllowedError')
  })
})
