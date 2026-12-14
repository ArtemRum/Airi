/** Очередное воспроизведение PCM16-фрагментов через Web Audio API. */

import type { AudioChunkMeta } from '../types'

interface SegmentState {
  received: number
  played: number
  ended: boolean
}

interface ScheduledSource {
  source: AudioBufferSourceNode
  segmentId: string
}

export interface AudioPlayerHandlers {
  onSegmentPlayed: (segmentId: string) => void
  onError?: (message: string) => void
}

export class AudioPlayer {
  private context: AudioContext | null = null
  private nextTime = 0
  private scheduled: ScheduledSource[] = []
  private segments = new Map<string, SegmentState>()

  constructor(private readonly handlers: AudioPlayerHandlers) {}

  async enqueue(meta: AudioChunkMeta, data: ArrayBuffer): Promise<void> {
    if (meta.sample_format !== 'pcm_s16le') {
      this.handlers.onError?.(`Неподдерживаемый формат аудио: ${meta.sample_format}`)
      return
    }
    if (meta.channels < 1 || meta.sample_rate < 8000) {
      this.handlers.onError?.('Некорректные параметры аудио.')
      return
    }

    try {
      const context = await this.getContext()
      const pcm = new Int16Array(data)
      const frames = Math.floor(pcm.length / meta.channels)
      const buffer = context.createBuffer(meta.channels, frames, meta.sample_rate)
      for (let channelIndex = 0; channelIndex < meta.channels; channelIndex += 1) {
        const channel = buffer.getChannelData(channelIndex)
        for (let index = 0; index < frames; index += 1) {
          channel[index] = pcm[index * meta.channels + channelIndex] / 32768
        }
      }

      const state = this.segments.get(meta.segment_id) ?? {
        received: 0,
        played: 0,
        ended: false,
      }
      state.received += 1
      this.segments.set(meta.segment_id, state)

      const source = context.createBufferSource()
      source.buffer = buffer
      source.connect(context.destination)
      const entry: ScheduledSource = { source, segmentId: meta.segment_id }
      this.scheduled.push(entry)
      source.onended = () => {
        this.scheduled = this.scheduled.filter((item) => item !== entry)
        const current = this.segments.get(meta.segment_id)
        if (!current) return
        current.played += 1
        this.checkSegment(meta.segment_id, current)
      }

      const startAt = Math.max(context.currentTime, this.nextTime)
      source.start(startAt)
      this.nextTime = startAt + buffer.duration
    } catch (error) {
      this.handlers.onError?.(
        error instanceof Error ? error.message : 'Не удалось воспроизвести аудио.',
      )
    }
  }

  markSegmentEnd(segmentId: string): void {
    const state = this.segments.get(segmentId) ?? {
      received: 0,
      played: 0,
      ended: false,
    }

    state.ended = true
    this.segments.set(segmentId, state)
    this.checkSegment(segmentId, state)
  }

  stop(): void {
    for (const entry of this.scheduled) {
      entry.source.onended = null
      try {
        entry.source.stop()
      } catch {
        // источник уже остановлен
      }
      entry.source.disconnect()
    }
    this.scheduled = []
    this.segments.clear()
    this.nextTime = 0
  }

  async close(): Promise<void> {
    this.stop()
    const context = this.context
    this.context = null
    if (context && context.state !== 'closed') await context.close()
  }

  private async getContext(): Promise<AudioContext> {
    if (!this.context) this.context = new AudioContext()
    if (this.context.state === 'suspended') await this.context.resume()
    return this.context
  }

  private checkSegment(segmentId: string, state: SegmentState): void {
    if (state.ended && state.received > 0 && state.played >= state.received) {
      this.segments.delete(segmentId)
      this.handlers.onSegmentPlayed(segmentId)
    }
  }
}
