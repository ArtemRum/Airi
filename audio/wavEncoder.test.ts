import { describe, expect, it } from 'vitest'

import {
  concatFloat32,
  encodeWav,
  floatToPcm16,
  resampleFloat32,
} from './wavEncoder'

describe('wavEncoder', () => {
  it('кодирует корректный WAV PCM16 mono', async () => {
    const pcm = floatToPcm16(new Float32Array([0, 0.5, -0.5]))

    const blob = encodeWav(pcm, 16000)
    const buffer = await new Promise<ArrayBuffer>((resolve) => {
      const reader = new FileReader()
      reader.onload = () => resolve(reader.result as ArrayBuffer)
      reader.readAsArrayBuffer(blob)
    })
    const view = new DataView(buffer)

    expect(String.fromCharCode(...new Uint8Array(buffer, 0, 4))).toBe('RIFF')
    expect(String.fromCharCode(...new Uint8Array(buffer, 8, 4))).toBe('WAVE')
    expect(view.getUint16(22, true)).toBe(1)
    expect(view.getUint32(24, true)).toBe(16000)
    expect(view.getUint16(34, true)).toBe(16)
    expect(view.getUint32(40, true)).toBe(6)
  })

  it('объединяет и ресэмплирует блоки', () => {
    const merged = concatFloat32([new Float32Array([0, 1]), new Float32Array([2])])
    expect(Array.from(merged)).toEqual([0, 1, 2])

    const resampled = resampleFloat32(new Float32Array([0, 1]), 16000, 32000)
    expect(resampled.length).toBe(4)
    expect(resampled[0]).toBe(0)
    expect(resampled[3]).toBe(1)
  })
})
