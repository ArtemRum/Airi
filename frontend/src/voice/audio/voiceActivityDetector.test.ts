import { describe, expect, it } from 'vitest'

import { VoiceActivityDetector } from './voiceActivityDetector'

function frame(level: number, size = 160): Float32Array {
  return new Float32Array(size).fill(level)
}

describe('VoiceActivityDetector', () => {
  it('does not detect silence as speech', () => {
    const detector = new VoiceActivityDetector()

    for (let i = 0; i < 20; i += 1) {
      expect(detector.process(frame(0))).toBeNull()
    }

    expect(detector.isSpeaking).toBe(false)
  })

  it('detects speech after the start threshold duration', () => {
    const detector = new VoiceActivityDetector()

    for (let i = 0; i < 7; i += 1) {
      expect(detector.process(frame(0.1))).toBeNull()
    }

    expect(detector.process(frame(0.1))).toEqual({
      type: 'speech-start',
    })

    expect(detector.isSpeaking).toBe(true)
  })

  it('does not detect a short noise spike as speech', () => {
    const detector = new VoiceActivityDetector()

    detector.process(frame(0.1))
    detector.process(frame(0.1))
    detector.process(frame(0))

    expect(detector.isSpeaking).toBe(false)
  })

  it('detects speech end after continuous silence', () => {
    const detector = new VoiceActivityDetector({
      minSpeechDurationMs: 100,
    })

    for (let i = 0; i < 10; i += 1) {
      detector.process(frame(0.1))
    }

    expect(detector.isSpeaking).toBe(true)

    for (let i = 0; i < 79; i += 1) {
      expect(detector.process(frame(0))).toBeNull()
    }

    expect(detector.process(frame(0))).toEqual({
      type: 'speech-end',
      durationMs: 100,
      accepted: true,
    })

    expect(detector.isSpeaking).toBe(false)
  })

  it('rejects speech shorter than the minimum duration', () => {
    const detector = new VoiceActivityDetector({
      minSpeechDurationMs: 250,
    })

    for (let i = 0; i < 8; i += 1) {
      detector.process(frame(0.1))
    }

    let event = null

    for (let i = 0; i < 80; i += 1) {
      event = detector.process(frame(0))
    }

    expect(event).toEqual({
      type: 'speech-end',
      durationMs: 80,
      accepted: false,
    })
  })

  it('keeps speech active between stop and start thresholds', () => {
    const detector = new VoiceActivityDetector()

    for (let i = 0; i < 8; i += 1) {
      detector.process(frame(0.1))
    }

    for (let i = 0; i < 20; i += 1) {
      detector.process(frame(0.015))
    }

    expect(detector.isSpeaking).toBe(true)
  })

  it('resets its internal state', () => {
    const detector = new VoiceActivityDetector()

    for (let i = 0; i < 8; i += 1) {
      detector.process(frame(0.1))
    }

    detector.reset()

    expect(detector.isSpeaking).toBe(false)
    expect(detector.process(frame(0))).toBeNull()
  })
})

describe('VoiceActivityDetector autoThreshold', () => {
  it('calibrates ambient noise before detecting speech', () => {
    const detector = new VoiceActivityDetector({ autoThreshold: true })

    // 200 мс калибровки: 20 кадров по 10 мс.
    for (let i = 0; i < 20; i += 1) {
      expect(detector.process(frame(0.01))).toBeNull()
    }

    const thresholds = detector.thresholds
    expect(thresholds.calibrated).toBe(true)
    expect(thresholds.noiseFloor).toBeCloseTo(0.01, 5)
    expect(thresholds.start).toBeGreaterThan(0.02)

    let event = null
    for (let i = 0; i < 8; i += 1) {
      event = detector.process(frame(0.1))
    }

    expect(event).toEqual({ type: 'speech-start' })
  })

  it('does not treat steady room noise as speech', () => {
    const detector = new VoiceActivityDetector({ autoThreshold: true })

    for (let i = 0; i < 20; i += 1) {
      detector.process(frame(0.04))
    }

    for (let i = 0; i < 200; i += 1) {
      expect(detector.process(frame(0.04))).toBeNull()
    }

    expect(detector.isSpeaking).toBe(false)
    expect(detector.thresholds.start).toBeGreaterThan(0.04)
  })

  it('detects louder speech over calibrated noise', () => {
    const detector = new VoiceActivityDetector({ autoThreshold: true })

    for (let i = 0; i < 20; i += 1) {
      detector.process(frame(0.03))
    }

    let event = null
    for (let i = 0; i < 8; i += 1) {
      event = detector.process(frame(0.15))
    }

    expect(event).toEqual({ type: 'speech-start' })
    expect(detector.isSpeaking).toBe(true)
  })

  it('keeps explicit thresholds unchanged when autoThreshold is off', () => {
    const detector = new VoiceActivityDetector({
      startThreshold: 0.05,
      stopThreshold: 0.03,
    })

    expect(detector.thresholds).toEqual({
      start: 0.05,
      stop: 0.03,
      noiseFloor: 0,
      calibrated: true,
    })
  })
})