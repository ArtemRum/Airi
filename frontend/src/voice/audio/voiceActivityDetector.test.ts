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