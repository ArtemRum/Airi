import { beforeEach, describe, expect, it, vi } from 'vitest'

import type { AudioChunkMeta } from '../types'
import { AudioPlayer } from './audioPlayer'

class FakeSource {
  onended: (() => void) | null = null
  connect = vi.fn()
  disconnect = vi.fn()
  start = vi.fn()
  stop = vi.fn()
  buffer: unknown = null
}

class FakeAudioContext {
  static instances: FakeAudioContext[] = []
  currentTime = 0
  state = 'running'
  destination = {}
  sources: FakeSource[] = []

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

  resume = vi.fn(async () => undefined)
  close = vi.fn(async () => undefined)
}

const meta: AudioChunkMeta = {
  segment_id: 'segment-1',
  chunk_index: 0,
  sample_format: 'pcm_s16le',
  sample_rate: 22050,
  channels: 1,
}

describe('AudioPlayer', () => {
  beforeEach(() => {
    FakeAudioContext.instances = []
    vi.stubGlobal('AudioContext', FakeAudioContext)
  })

  it('планирует фрагменты последовательно и отправляет ACK после воспроизведения', async () => {
    const onSegmentPlayed = vi.fn()
    const player = new AudioPlayer({ onSegmentPlayed })
    const data = new Int16Array([0, 1000]).buffer

    await player.enqueue(meta, data)
    await player.enqueue({ ...meta, chunk_index: 1 }, data)
    const context = FakeAudioContext.instances[0]
    expect(context.sources).toHaveLength(2)
    expect(context.sources[0].start).toHaveBeenCalledTimes(1)
    expect(onSegmentPlayed).not.toHaveBeenCalled()

    player.markSegmentEnd('segment-1')
    context.sources[0].onended?.()
    expect(onSegmentPlayed).not.toHaveBeenCalled()
    context.sources[1].onended?.()
    expect(onSegmentPlayed).toHaveBeenCalledWith('segment-1')
  })

  it('stop останавливает все источники и очищает очередь', async () => {
    const onSegmentPlayed = vi.fn()
    const player = new AudioPlayer({ onSegmentPlayed })
    await player.enqueue(meta, new Int16Array([0]).buffer)
    const context = FakeAudioContext.instances[0]

    player.stop()
    player.markSegmentEnd('segment-1')

    expect(context.sources[0].stop).toHaveBeenCalled()
    expect(onSegmentPlayed).not.toHaveBeenCalled()
  })

  it('отклоняет неподдерживаемый формат', async () => {
    const onError = vi.fn()
    const player = new AudioPlayer({ onSegmentPlayed: vi.fn(), onError })
    await player.enqueue({ ...meta, sample_format: 'mp3' }, new ArrayBuffer(2))
    expect(onError).toHaveBeenCalled()
  })
})
