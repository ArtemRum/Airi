/** Очередное воспроизведение готовых PCM16-фраз через Web Audio API. */

import type { AudioSegmentMeta } from '../types'

interface SegmentState {
  received: number
  played: number
  ended: boolean
  looping?: boolean
  fadeInMs?: number
  fadeOutMs?: number
  volume?: number
}

interface ScheduledSource {
  source: AudioBufferSourceNode
  gain: GainNode
  segmentId: string
  looping: boolean
  startAt: number
  fadeInMs: number
  targetVolume: number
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
  private enqueueTail: Promise<void> = Promise.resolve()
  private loopBarrier: Promise<void> | null = null
  private resolveLoopBarrier: (() => void) | null = null
  private generation = 0

  constructor(private readonly handlers: AudioPlayerHandlers) {}

  /**
   * Enqueue всегда обрабатывается последовательно. Это сохраняет порядок WebSocket
   * сегментов даже если AudioContext ещё нужно возобновить.
   */
  enqueue(meta: AudioSegmentMeta, data: ArrayBuffer): Promise<void> {
    const generation = this.generation
    const task = this.enqueueTail.then(() => this.enqueueNow(meta, data, generation))
    this.enqueueTail = task.catch((error: unknown) => {
      this.handlers.onError?.(
        error instanceof Error ? error.message : 'Не удалось поставить фразу в очередь.',
      )
    })
    return task
  }

  markSegmentEnd(segmentId: string): void {
    const state = this.segments.get(segmentId) ?? {
      received: 0,
      played: 0,
      ended: false,
    }

    state.ended = true
    this.segments.set(segmentId, state)
    if (state.looping) {
      const entry = this.scheduled.find(
        (item) => item.segmentId === segmentId && item.looping,
      )
      // Плавное затухание настраивается отдельно от длины аудиопетли.
      // Текущий уровень рассчитываем по времени fade-in, чтобы не было скачка громкости.
      if (entry && this.context) {
        const now = this.context.currentTime
        const elapsedMs = Math.max(0, (now - entry.startAt) * 1000)
        const fadeProgress = entry.fadeInMs > 0
          ? Math.min(1, elapsedMs / entry.fadeInMs)
          : 1
        const currentVolume = entry.targetVolume * fadeProgress
        const fadeOutMs = Math.max(0, state.fadeOutMs ?? 220)
        const stopAt = now + Math.max(0.005, fadeOutMs / 1000)
        entry.gain.gain.cancelScheduledValues(now)
        entry.gain.gain.setValueAtTime(currentVolume, now)
        entry.gain.gain.linearRampToValueAtTime(0, stopAt)
        entry.source.stop(stopAt + 0.005)
      }
    }
    this.checkSegment(segmentId, state)
  }

  stop(): void {
    // Любые enqueue, которые ещё ждут resume(), становятся недействительными.
    this.generation += 1
    this.enqueueTail = Promise.resolve()
    this.resolveLoopBarrier?.()
    this.resolveLoopBarrier = null
    this.loopBarrier = null
    for (const entry of this.scheduled) {
      entry.source.onended = null
      try {
        entry.source.stop()
      } catch {
        // источник уже остановлен
      }
      entry.source.disconnect()
      entry.gain.disconnect()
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

  private async enqueueNow(
    meta: AudioSegmentMeta,
    data: ArrayBuffer,
    generation: number,
  ): Promise<void> {
    if (meta.sample_format !== 'pcm_s16le') {
      this.handlers.onError?.(`Неподдерживаемый формат аудио: ${meta.sample_format}`)
      return
    }
    if (meta.channels < 1 || meta.sample_rate < 8000) {
      this.handlers.onError?.('Некорректные параметры аудио.')
      return
    }
    if (meta.byte_length !== data.byteLength) {
      this.handlers.onError?.('Размер аудиофразы не совпадает с метаданными.')
      return
    }
    if (data.byteLength === 0 || data.byteLength % (2 * meta.channels) !== 0) {
      this.handlers.onError?.('Аудиофраза содержит неполный PCM-сэмпл.')
      return
    }

    try {
      // Любая обычная фраза ждёт закрытия удерживаемого filler-loop.
      if (!meta.loop && this.loopBarrier) await this.loopBarrier
      if (generation !== this.generation) return

      const context = await this.getContext()
      if (generation !== this.generation) return

      const pcm = new Int16Array(data)
      const frames = pcm.length / meta.channels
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
      const shouldLoop = meta.loop === true && !state.ended
      state.looping = shouldLoop
      state.fadeInMs = Math.max(0, Math.min(2000, meta.fade_in_ms ?? 180))
      state.fadeOutMs = Math.max(0, Math.min(2000, meta.fade_out_ms ?? 220))
      state.volume = Math.max(0, Math.min(1, meta.volume ?? 1))
      this.segments.set(meta.segment_id, state)

      const source = context.createBufferSource()
      const gain = context.createGain()
      source.buffer = buffer
      source.loop = shouldLoop
      source.connect(gain)
      gain.connect(context.destination)
      const entry: ScheduledSource = {
        source,
        gain,
        segmentId: meta.segment_id,
        looping: shouldLoop,
        startAt: 0,
        fadeInMs: shouldLoop ? (state.fadeInMs ?? 180) : 0,
        targetVolume: state.volume ?? 1,
      }
      this.scheduled.push(entry)
      if (shouldLoop) {
        this.loopBarrier = new Promise<void>((resolve) => {
          this.resolveLoopBarrier = resolve
        })
      }
      source.onended = () => {
        this.scheduled = this.scheduled.filter((item) => item !== entry)
        if (entry.looping) {
          this.resolveLoopBarrier?.()
          this.resolveLoopBarrier = null
          this.loopBarrier = null
        }
        entry.gain.disconnect()
        const current = this.segments.get(meta.segment_id)
        if (!current) return
        current.played += 1
        this.checkSegment(meta.segment_id, current)
      }

      // Loop живёт до voice.segment.end. Для него нельзя планировать конечный nextTime.
      // Обычная фраза после barrier стартует сразу после мягкой остановки loop.
      const startAt = Math.max(context.currentTime, this.nextTime)
      entry.startAt = startAt
      if (shouldLoop && entry.fadeInMs > 0) {
        gain.gain.setValueAtTime(0, startAt)
        gain.gain.linearRampToValueAtTime(
          entry.targetVolume,
          startAt + entry.fadeInMs / 1000,
        )
      } else {
        gain.gain.setValueAtTime(entry.targetVolume, startAt)
      }
      source.start(startAt)
      this.nextTime = shouldLoop ? startAt : startAt + buffer.duration
    } catch (error) {
      this.handlers.onError?.(
        error instanceof Error ? error.message : 'Не удалось воспроизвести аудио.',
      )
    }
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
