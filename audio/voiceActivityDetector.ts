export interface VoiceActivityDetectorOptions {
  sampleRate?: number
  startThreshold?: number
  stopThreshold?: number
  startDurationMs?: number
  silenceDurationMs?: number
  minSpeechDurationMs?: number
}

export type VoiceActivityEvent =
  | { type: 'speech-start' }
  | {
      type: 'speech-end'
      durationMs: number
      accepted: boolean
    }

export class VoiceActivityDetector {
  private readonly sampleRate: number
  private readonly startThreshold: number
  private readonly stopThreshold: number
  private readonly startDurationMs: number
  private readonly silenceDurationMs: number
  private readonly minSpeechDurationMs: number

  private speechActive = false
  private candidateSpeechMs = 0
  private speechDurationMs = 0
  private silenceMs = 0

  constructor(options: VoiceActivityDetectorOptions = {}) {
    this.sampleRate = options.sampleRate ?? 16000
    this.startThreshold = options.startThreshold ?? 0.02
    this.stopThreshold = options.stopThreshold ?? 0.012
    this.startDurationMs = options.startDurationMs ?? 80
    this.silenceDurationMs = options.silenceDurationMs ?? 800
    this.minSpeechDurationMs = options.minSpeechDurationMs ?? 250

    if (this.sampleRate <= 0) {
      throw new RangeError('Sample rate must be positive.')
    }

    if (
      this.stopThreshold < 0 ||
      this.startThreshold < this.stopThreshold
    ) {
      throw new RangeError('Invalid audio thresholds.')
    }

    if (
      this.startDurationMs <= 0 ||
      this.silenceDurationMs <= 0 ||
      this.minSpeechDurationMs < 0
    ) {
      throw new RangeError('Invalid speech duration settings.')
    }
  }

  get isSpeaking(): boolean {
    return this.speechActive
  }

  process(samples: Float32Array): VoiceActivityEvent | null {
    if (samples.length === 0) return null

    let sumSquares = 0

    for (const sample of samples) {
      sumSquares += sample * sample
    }

    const rms = Math.sqrt(sumSquares / samples.length)
    const frameDurationMs = (samples.length / this.sampleRate) * 1000

    if (!this.speechActive) {
      if (rms >= this.startThreshold) {
        this.candidateSpeechMs += frameDurationMs

        if (this.candidateSpeechMs >= this.startDurationMs) {
          this.speechActive = true
          this.speechDurationMs = this.candidateSpeechMs
          this.candidateSpeechMs = 0
          this.silenceMs = 0

          return { type: 'speech-start' }
        }
      } else {
        this.candidateSpeechMs = 0
      }

      return null
    }

    if (rms >= this.stopThreshold) {
      this.speechDurationMs += frameDurationMs
      this.silenceMs = 0
    } else {
      this.silenceMs += frameDurationMs
    }

    if (this.silenceMs >= this.silenceDurationMs) {
      const durationMs = this.speechDurationMs

      this.reset()

      return {
        type: 'speech-end',
        durationMs,
        accepted: durationMs >= this.minSpeechDurationMs,
      }
    }

    return null
  }

  reset(): void {
    this.speechActive = false
    this.candidateSpeechMs = 0
    this.speechDurationMs = 0
    this.silenceMs = 0
  }
}