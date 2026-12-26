/** Push-to-Talk захват микрофона через AudioWorklet. */

import {
  PCM_WORKLET_NAME,
  pcmWorkletSource,
} from './audioWorkletProcessor'
import {
  concatFloat32,
  encodeWav,
  floatToPcm16,
  resampleFloat32,
} from './wavEncoder'

import { VoiceActivityDetector } from './voiceActivityDetector'

export interface RecordingResult {
  blob: Blob
  sampleRate: number
  durationMs: number
}

export interface AudioCaptureOptions {
  detectSpeech?: boolean
  /** Автоподстройка VAD под шум комнаты; по умолчанию включена при detectSpeech. */
  autoThreshold?: boolean
}

function microphoneError(error: unknown): Error {
  const name = error instanceof DOMException ? error.name : ''
  const messages: Record<string, string> = {
    NotAllowedError: 'Доступ к микрофону не разрешён. Разрешите его в браузере.',
    SecurityError: 'Доступ к микрофону требует защищённого origin (127.0.0.1 подходит).',
    NotFoundError: 'Микрофон не найден.',
    DevicesNotFoundError: 'Микрофон не найден.',
    NotReadableError: 'Микрофон занят другим приложением или недоступен.',
    OverconstrainedError: 'Выбранное устройство недоступно.',
  }
  if (messages[name]) return new Error(messages[name])
  return new Error(
    error instanceof Error ? `Не удалось включить микрофон: ${error.message}` : 'Не удалось включить микрофон.',
  )
}

export class AudioCapture {
  private context: AudioContext | null = null
  private stream: MediaStream | null = null
  private source: MediaStreamAudioSourceNode | null = null
  private node: AudioWorkletNode | null = null
  private silent: GainNode | null = null
  private workletUrl: string | null = null
  private chunks: Float32Array[] = []
  private startedAt = 0
  private timer: ReturnType<typeof setTimeout> | null = null
  private recording = false

  onLimit: (() => void) | null = null

  onSpeechEnd: ((recording: RecordingResult) => void) | null = null
  onSpeechStart: (() => void) | null = null

  private detector: VoiceActivityDetector | null = null
  private preRollChunks: Float32Array[] = []
  private preRollSamples = 0
  private speechRecording = false

  get isRecording(): boolean {
    return this.recording
  }

  get durationMs(): number {
    return this.recording ? Math.round(performance.now() - this.startedAt) : 0
  }

  async start(
    deviceId?: string,
    maxSeconds = 60,
    options: AudioCaptureOptions = {},
  ): Promise<void> {
    if (this.recording) return
    if (!navigator.mediaDevices?.getUserMedia || !window.AudioContext) {
      throw new Error('Браузер не поддерживает запись с микрофона.')
    }

    try {
      const audio: MediaTrackConstraints = {
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
      }
      if (deviceId) audio.deviceId = { exact: deviceId }
      this.stream = await navigator.mediaDevices.getUserMedia({ audio })
    } catch (error) {
      throw microphoneError(error)
    }

    try {
      this.context = new AudioContext({ sampleRate: 16000 })
      this.detector = options.detectSpeech
        ? new VoiceActivityDetector({
            sampleRate: this.context.sampleRate,
            autoThreshold: options.autoThreshold ?? true,
          })
        : null
      await this.context.resume()
      this.workletUrl = URL.createObjectURL(
        new Blob([pcmWorkletSource], { type: 'application/javascript' }),
      )
      await this.context.audioWorklet.addModule(this.workletUrl)

      this.source = this.context.createMediaStreamSource(this.stream)
      this.node = new AudioWorkletNode(this.context, PCM_WORKLET_NAME)
      this.node.port.onmessage = (event: MessageEvent) => {
        if (event.data instanceof Float32Array) {
          this.handleFrame(event.data)
        }
      }
      this.silent = this.context.createGain()
      this.silent.gain.value = 0
      this.source.connect(this.node)
      this.node.connect(this.silent)
      this.silent.connect(this.context.destination)

      this.chunks = []
      this.preRollChunks = []
      this.preRollSamples = 0
      this.speechRecording = false
      this.startedAt = performance.now()
      this.recording = true
      if (maxSeconds > 0) {
        this.timer = setTimeout(() => {
          this.onLimit?.()
          this.stop()
        }, maxSeconds * 1000)
      }
    } catch (error) {
      this.cleanup()
      throw new Error(
        error instanceof Error ? `Ошибка AudioContext: ${error.message}` : 'Ошибка AudioContext.',
      )
    }
  }

  stop(): RecordingResult | null {
    if (!this.recording) return null
    this.recording = false
    if (this.timer) clearTimeout(this.timer)
    this.timer = null

    const durationMs = Math.round(performance.now() - this.startedAt)
    const samples = concatFloat32(this.chunks)
    const sourceRate = this.context?.sampleRate ?? 16000
    const resampled = resampleFloat32(samples, sourceRate, 16000)
    const result: RecordingResult = {
      blob: encodeWav(floatToPcm16(resampled), 16000),
      sampleRate: 16000,
      durationMs,
    }
    this.cleanup()
    return result
  }

  cancel(): void {
    this.recording = false
    if (this.timer) clearTimeout(this.timer)
    this.timer = null
    this.chunks = []
    this.cleanup()
  }

  static async listDevices(): Promise<MediaDeviceInfo[]> {
    if (!navigator.mediaDevices?.enumerateDevices) return []
    try {
      const devices = await navigator.mediaDevices.enumerateDevices()
      return devices.filter((device) => device.kind === 'audioinput')
    } catch {
      return []
    }
  }
  
  private cleanup(): void {
    this.node?.port.close()
    this.node?.disconnect()
    this.source?.disconnect()
    this.silent?.disconnect()
    this.stream?.getTracks().forEach((track) => track.stop())
    void this.context?.close()
    if (this.workletUrl) URL.revokeObjectURL(this.workletUrl)
    this.node = null
    this.source = null
    this.silent = null
    this.stream = null
    this.context = null
    this.workletUrl = null
    this.chunks = []
    this.detector?.reset()
    this.detector = null
    this.preRollChunks = []
    this.preRollSamples = 0
    this.speechRecording = false
  }

  private handleFrame(samples: Float32Array): void {
    if (!this.recording) return

    if (!this.detector) {
      this.chunks.push(samples)
      return
    }

    const event = this.detector.process(samples)

    if (event?.type === 'speech-start') {
      this.speechRecording = true

      this.chunks = [
        ...this.preRollChunks,
        new Float32Array(samples),
      ]

      this.preRollChunks = []
      this.preRollSamples = 0

      this.onSpeechStart?.()
      return
    }

    if (this.speechRecording) {
      this.chunks.push(new Float32Array(samples))

      if (event?.type === 'speech-end') {
        this.speechRecording = false

        if (event.accepted) {
          const recording = this.stop()

          if (recording) {
            this.onSpeechEnd?.(recording)
          }
        } else {
          this.chunks = []
        }
      }

      return
    }

    this.bufferPreRoll(samples)
  }

  private bufferPreRoll(samples: Float32Array): void {
    const chunk = new Float32Array(samples)

    this.preRollChunks.push(chunk)
    this.preRollSamples += chunk.length

    const maxSamples = Math.ceil(
      (this.context?.sampleRate ?? 16000) * 0.2,
    )

    while (
      this.preRollSamples > maxSamples &&
      this.preRollChunks.length > 1
    ) {
      const removed = this.preRollChunks.shift()!
      this.preRollSamples -= removed.length
    }
  }
}
