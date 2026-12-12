import { act, renderHook, waitFor } from '@testing-library/react'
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
    onSpeechStart: (() => void) | null = null
    onSpeechEnd: ((
      recording: {
        blob: Blob
        sampleRate: number
        durationMs: number
      },
    ) => void) | null = null

    startArgs: unknown[] = []

    constructor() {
      FakeAudioCapture.instances.push(this)
    }

    async start(...args: unknown[]) {
      this.startArgs = args

      if (FakeAudioCapture.fail) {
        throw new Error('NotAllowedError')
      }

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
  it('автоматически отправляет распознанную фразу в голосовой чат', async () => {
    const { result } = renderHook(() => useVoiceInput())

    await act(async () => {
      await result.current.startHandsFree()
    })

    expect(useChatStore.getState().voiceState).toBe('recording')

    const capture = (
      AudioCapture as unknown as {
        instances: Array<{
          startArgs: unknown[]
          onSpeechEnd: ((recording: {
            blob: Blob
            sampleRate: number
            durationMs: number
          }) => void) | null
        }>
      }
    ).instances[0]

    expect(capture.startArgs).toEqual([
      undefined,
      0,
      { detectSpeech: true },
    ])

    expect(capture.onSpeechEnd).not.toBeNull()

    await act(async () => {
      capture.onSpeechEnd?.({
        blob: new Blob(['audio']),
        sampleRate: 16000,
        durationMs: 1200,
      })
    })

    await waitFor(() => {
      expect(useChatStore.getState().recognizedText).toBe('Привет')
    })

    expect(useChatStore.getState().voiceState).toBe('processing')

    const send = useChatStore.getState().socket!.send as ReturnType<typeof vi.fn>

    expect(send).toHaveBeenCalledWith(
      expect.objectContaining({
        type: 'chat.send',
        content: 'Привет',
        response_mode: 'voice',
      }),
    )
  })
  
  it('возобновляет прослушивание после завершения ответа', async () => {
    const { result } = renderHook(() => useVoiceInput())

    await act(async () => {
      await result.current.startHandsFree()
    })

    const captures = (
      AudioCapture as unknown as {
        instances: Array<{
          startArgs: unknown[]
          onSpeechEnd: ((recording: {
            blob: Blob
            sampleRate: number
            durationMs: number
          }) => void) | null
        }>
      }
    ).instances

    expect(captures).toHaveLength(1)

    await act(async () => {
      captures[0].onSpeechEnd?.({
        blob: new Blob(['audio']),
        sampleRate: 16000,
        durationMs: 1200,
      })
    })

    await waitFor(() => {
      expect(useChatStore.getState().recognizedText).toBe('Привет')
    })

    // Имитируем завершение голосового воспроизведения.
    await act(async () => {
      useChatStore.setState({ voiceState: 'idle' })
    })

    await waitFor(() => {
      expect(captures).toHaveLength(2)
    })

    expect(captures[1].startArgs).toEqual([
      undefined,
      0,
      { detectSpeech: true },
    ])

    await act(async () => {
      result.current.stopHandsFree()
    })
  })
})

it('interrupts Airi when speech starts during playback', async () => {
  const sendInterrupt = vi.fn()

  useChatStore.setState({
    activeRequestId: 'request-1',
    socket: {
      send: vi.fn(() => true),
      sendInterrupt,
      close: vi.fn(),
    } as unknown as ChatSocket,
  })

  const { result } = renderHook(() => useVoiceInput())

  await act(async () => {
    await result.current.startHandsFree()
  })

  const capture = (
    AudioCapture as unknown as {
      instances: Array<{
        onSpeechStart: (() => void) | null
      }>
    }
  ).instances[0]

  await act(async () => {
    useChatStore.setState({ voiceState: 'speaking' })
  })

  expect(capture.onSpeechStart).not.toBeNull()

  await act(async () => {
    capture.onSpeechStart?.()
  })

  expect(sendInterrupt).toHaveBeenCalledWith('request-1')
  expect(useChatStore.getState().voiceState).toBe('recording')
})
