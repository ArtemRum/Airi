import { useChatStore } from '../../stores/useChatStore'
import type { MicrophonePermission, VoiceState } from '../types'

function Chip({ label, ok, text }: { label: string; ok: boolean; text: string }) {
  return (
    <span
      className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.06] bg-white/[0.03] px-2 py-0.5 text-[10px] text-slate-400"
      title={text}
    >
      <span className={`h-1.5 w-1.5 rounded-full ${ok ? 'bg-emerald-400' : 'bg-amber-400'}`} />
      {label}
    </span>
  )
}

export function VoiceStatus({
  permission,
  voiceState,
}: {
  permission: MicrophonePermission
  voiceState: VoiceState
}) {
  const status = useChatStore((state) => state.voiceStatus)

  const stateLabel: Record<VoiceState, string> = {
    idle: 'Готов',
    recording: 'Запись',
    transcribing: 'Распознавание',
    processing: 'Генерация',
    speaking: 'Воспроизведение',
    error: 'Ошибка',
  }

  return (
    <div className="flex flex-wrap items-center gap-1.5" aria-label="Состояние голосового интерфейса">
      <Chip label="STT" ok={Boolean(status?.stt.available)} text={status?.stt.detail ?? 'STT'} />
      <Chip label="TTS" ok={Boolean(status?.tts.available)} text={status?.tts.detail ?? 'TTS'} />
      <Chip label="Микрофон" ok={permission === 'granted'} text={permission} />
      <span className="text-[10px] text-slate-600">· {stateLabel[voiceState]}</span>
    </div>
  )
}
