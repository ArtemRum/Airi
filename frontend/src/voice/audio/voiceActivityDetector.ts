export interface VoiceActivityDetectorOptions {
  sampleRate?: number
  startThreshold?: number
  stopThreshold?: number
  startDurationMs?: number
  silenceDurationMs?: number
  minSpeechDurationMs?: number
  /**
   * Подстраивать пороги под уровень шума комнаты. По умолчанию выключено,
   * чтобы явные static-пороги сохраняли прежнее поведение.
   */
  autoThreshold?: boolean
  /** Длительность начальной калибровки шума при включённом autoThreshold. */
  noiseCalibrationMs?: number
}

export interface VoiceActivityThresholds {
  start: number
  stop: number
  noiseFloor: number
  calibrated: boolean
}

export type VoiceActivityEvent =
  | { type: 'speech-start' }
  | {
      type: 'speech-end'
      durationMs: number
      accepted: boolean
    }

const AUTO_START_FACTOR = 1.8
const AUTO_STOP_FACTOR = 1.25
const AUTO_START_MARGIN = 0.006
const AUTO_STOP_MARGIN = 0.004
const AUTO_MAX_START = 0.25
const AUTO_MAX_STOP = 0.18
const NOISE_RISE_RATE = 0.02
const NOISE_DECAY_RATE = 0.15

export class VoiceActivityDetector {
  private readonly sampleRate: number
  private readonly startThreshold: number
  private readonly stopThreshold: number
  private readonly startDurationMs: number
  private readonly silenceDurationMs: number
  private readonly minSpeechDurationMs: number
  private readonly autoThreshold: boolean
  private readonly noiseCalibrationMs: number

  private speechActive = false
  private candidateSpeechMs = 0
  private speechDurationMs = 0
  private silenceMs = 0
  private noiseFloor = 0
  private calibrating = false
  private calibrationMs = 0
  private calibrationWeightedSum = 0

  constructor(options: VoiceActivityDetectorOptions = {}) {
    this.sampleRate = options.sampleRate ?? 16000
    this.startThreshold = options.startThreshold ?? 0.02
    this.stopThreshold = options.stopThreshold ?? 0.012
    this.startDurationMs = options.startDurationMs ?? 80
    this.silenceDurationMs = options.silenceDurationMs ?? 800
    this.minSpeechDurationMs = options.minSpeechDurationMs ?? 250
    this.autoThreshold = options.autoThreshold ?? false
    this.noiseCalibrationMs = options.noiseCalibrationMs ?? 200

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

    if (this.noiseCalibrationMs < 0) {
      throw new RangeError('Invalid noise calibration duration.')
    }

    this.calibrating = this.autoThreshold && this.noiseCalibrationMs > 0
  }

  get isSpeaking(): boolean {
    return this.speechActive
  }

  get thresholds(): VoiceActivityThresholds {
    if (!this.autoThreshold) {
      return {
        start: this.startThreshold,
        stop: this.stopThreshold,
        noiseFloor: 0,
        calibrated: true,
      }
    }
    return {
      start: Math.min(
        AUTO_MAX_START,
        Math.max(
          this.startThreshold,
          this.noiseFloor * AUTO_START_FACTOR + AUTO_START_MARGIN,
        ),
      ),
      stop: Math.min(
        AUTO_MAX_STOP,
        Math.max(
          this.stopThreshold,
          this.noiseFloor * AUTO_STOP_FACTOR + AUTO_STOP_MARGIN,
        ),
      ),
      noiseFloor: this.noiseFloor,
      calibrated: !this.calibrating,
    }
  }

  process(samples: Float32Array): VoiceActivityEvent | null {
    if (samples.length === 0) return null

    let sumSquares = 0

    for (const sample of samples) {
      sumSquares += sample * sample
    }

    const rms = Math.sqrt(sumSquares / samples.length)
    const frameDurationMs = (samples.length / this.sampleRate) * 1000

    if (this.calibrating) {
      this.calibrationWeightedSum += rms * frameDurationMs
      this.calibrationMs += frameDurationMs

      if (this.calibrationMs >= this.noiseCalibrationMs) {
        this.noiseFloor = this.calibrationWeightedSum / this.calibrationMs
        this.calibrating = false
        this.calibrationWeightedSum = 0
      }

      return null
    }

    if (this.autoThreshold && !this.speechActive) {
      // Шум плавно растёт и быстро снижается, чтобы короткая речь не завышала фон.
      const rate = rms < this.noiseFloor ? NOISE_DECAY_RATE : NOISE_RISE_RATE
      this.noiseFloor = Math.max(0, this.noiseFloor + (rms - this.noiseFloor) * rate)
    }

    const thresholds = this.thresholds

    if (!this.speechActive) {
      if (rms >= thresholds.start) {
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

    if (rms >= thresholds.stop) {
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
