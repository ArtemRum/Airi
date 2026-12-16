import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AudioSegmentMeta } from '../types'
import { AudioPlayer } from './audioPlayer'

interface FakeGain {
  gain: {
    value: number
    cancelScheduledValues: ReturnType<typeof vi.fn>
    setValueAtTime: ReturnType<typeof vi.fn>
    linearRampToValueAtTime: ReturnType<typeof vi.fn>
  }
  connect: ReturnType<typeof vi.fn>
  disconnect: ReturnType<typeof vi.fn>
}

class FakeSource {
  onended: (() => void) | null = null
  connect = vi.fn()
  disconnect = vi.fn()
  startAt: number | undefined
  start = vi.fn((when: number) => {
    this.startAt = when
  })
  stop = vi.fn()
  loop = false
  buffer: unknown = null
}

class FakeAudioContext {
  static instances: FakeAudioContext[] = []
  currentTime = 0
  state = 'running'
  destination = {}
  sources: FakeSource[] = []
  gains: FakeGain[] = []

  constructor() {
    FakeAudioContext.instances.push(this)
  }

  createBuffer(_channels: number, frames: number, sampleRate: number) {
    return {
      duration: frames / sampleRate,
      getChannelData: () => new Float32Array(frames),
    }
  }

  createBufferSource() {
    const source = new FakeSource()
    this.sources.push(source)
    return source
  }

  createGain() {
    const gain: FakeGain = {
      gain: {
        value: 1,
        cancelScheduledValues: vi.fn(),
        setValueAtTime: vi.fn(),
        linearRampToValueAtTime: vi.fn(),
      },
      connect: vi.fn(),
      disconnect: vi.fn(),
    }
    this.gains.push(gain)
    return gain
  }

  resume = vi.fn(async () => undefined)
  close = vi.fn(async () => undefined)
}

const data = new Int16Array([0, 1000, 2000, 3000]).buffer
const meta: AudioSegmentMeta = {
  segment_id: 'segment-1',
  sample_format: 'pcm_s16le',
  sample_rate: 22050,
  channels: 1,
  byte_length: data.byteLength,
}

describe('AudioPlayer', () => {
  beforeEach(() => {
    FakeAudioContext.instances = []
    vi.stubGlobal('AudioContext', FakeAudioContext)
  })

  it('ставит целые фразы вплотную в очередь и отправляет ACK после воспроизведения', async () => {
    const onSegmentPlayed = vi.fn()
    const player = new AudioPlayer({ onSegmentPlayed })

    await player.enqueue(meta, data)
    await player.enqueue({ ...meta, segment_id: 'segment-2' }, data)

    const context = FakeAudioContext.instances[0]
    expect(context.sources).toHaveLength(2)
    expect(context.sources[0].startAt).toBe(0)
    expect(context.sources[1].startAt).toBeCloseTo((data.byteLength / 2) / meta.sample_rate)
    expect(onSegmentPlayed).not.toHaveBeenCalled()

    player.markSegmentEnd('segment-1')
    player.markSegmentEnd('segment-2')
    context.sources[0].onended?.()
    expect(onSegmentPlayed).toHaveBeenCalledTimes(1)
    expect(onSegmentPlayed).toHaveBeenLastCalledWith('segment-1')
    context.sources[1].onended?.()
    expect(onSegmentPlayed).toHaveBeenLastCalledWith('segment-2')
  })

  it('зацикливает filler до end-event и ждёт его остановки перед следующей фразой', async () => {
    const onSegmentPlayed = vi.fn()
    const player = new AudioPlayer({ onSegmentPlayed })
    await player.enqueue({ ...meta, loop: true }, data)
    const context = FakeAudioContext.instances[0]
    expect(context.sources).toHaveLength(1)
    expect(context.sources[0].loop).toBe(true)

    const next = player.enqueue({ ...meta, segment_id: 'after-loop' }, data)
    await Promise.resolve()
    expect(context.sources).toHaveLength(1)

    player.markSegmentEnd('segment-1')
    expect(context.sources[0].stop).toHaveBeenCalled()
    context.sources[0].onended?.()
    await next

    expect(context.sources).toHaveLength(2)
    expect(context.sources[1].startAt).toBeGreaterThanOrEqual(context.currentTime)
    player.markSegmentEnd('after-loop')
  })


  it('плавно включает и выключает техническую петлю с заданной громкостью', async () => {
    const player = new AudioPlayer({ onSegmentPlayed: vi.fn() })
    await player.enqueue(
      {
        ...meta,
        loop: true,
        fade_in_ms: 180,
        fade_out_ms: 220,
        volume: 0.35,
      },
      data,
    )
    const context = FakeAudioContext.instances[0]
    const gain = context.gains[0]
    expect(gain.gain.setValueAtTime).toHaveBeenCalledWith(0, 0)
    expect(gain.gain.linearRampToValueAtTime).toHaveBeenCalledWith(0.35, 0.18)

    context.currentTime = 2
    player.markSegmentEnd('segment-1')
    expect(gain.gain.linearRampToValueAtTime).toHaveBeenLastCalledWith(0, 2.22)
    expect(context.sources[0].stop).toHaveBeenCalledWith(2.225)
  })

  it('не зацикливает filler, если end-event пришёл до подготовки AudioBuffer', async () => {
    const player = new AudioPlayer({ onSegmentPlayed: vi.fn() })
    player.markSegmentEnd('early-end')
    await player.enqueue({ ...meta, segment_id: 'early-end', loop: true }, data)
    expect(FakeAudioContext.instances[0].sources[0].loop).toBe(false)
  })

  it('stop останавливает все источники и очищает очередь', async () => {
    const onSegmentPlayed = vi.fn()
    const player = new AudioPlayer({ onSegmentPlayed })
    await player.enqueue(meta, data)
    const context = FakeAudioContext.instances[0]

    player.stop()
    player.markSegmentEnd('segment-1')

    expect(context.sources[0].stop).toHaveBeenCalled()
    expect(onSegmentPlayed).not.toHaveBeenCalled()
  })

  it('отклоняет неподдерживаемый формат', async () => {
    const onError = vi.fn()
    const player = new AudioPlayer({ onSegmentPlayed: vi.fn(), onError })
    await player.enqueue({ ...meta, sample_format: 'mp3' }, data)
    expect(onError).toHaveBeenCalled()
  })

  it('отклоняет бинарный блок с неверной длиной', async () => {
    const onError = vi.fn()
    const player = new AudioPlayer({ onSegmentPlayed: vi.fn(), onError })
    await player.enqueue(meta, new ArrayBuffer(2))
    expect(onError).toHaveBeenCalledWith('Размер аудиофразы не совпадает с метаданными.')
    expect(FakeAudioContext.instances).toHaveLength(0)
  })
})
