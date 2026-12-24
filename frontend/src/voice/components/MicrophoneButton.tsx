import { Icon } from '../../components/Icon'
import type { VoiceInputController } from '../hooks/useVoiceInput'
import type { VoiceState } from '../types'

const labels: Record<VoiceState, string> = {
  idle: 'Голос',
  recording: 'Завершить',
  transcribing: 'Распознаём…',
  processing: 'Думает…',
  speaking: 'Говорит…',
  error: 'Голос',
}

export function MicrophoneButton({
  input,
  disabled,
}: {
  input: VoiceInputController
  disabled: boolean
}) {
  const state = input.voiceState
  const handsFree = input.handsFreeEnabled
  const recording = state === 'recording' && !handsFree
  const busy = ['transcribing', 'processing', 'speaking'].includes(state)

  return (
    <div className="flex items-center gap-1.5">
      <button
        type="button"
        onClick={() => void (recording ? input.stop() : input.start())}
        disabled={disabled || busy || handsFree}
        aria-label={recording ? 'Завершить запись' : 'Начать запись'}
        className={`flex h-10 items-center gap-2 rounded-xl px-3 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${
          recording
            ? 'bg-rose-500/20 text-rose-100 ring-1 ring-rose-400/40'
            : 'border border-white/[0.08] bg-white/[0.04] text-slate-300 hover:bg-white/[0.08]'
        }`}
      >
        <Icon name={recording ? 'stop' : 'mic'} className="h-4 w-4" />
        <span className="hidden sm:inline">
          {handsFree && state === 'recording' ? 'Слушает…' : labels[state]}
        </span>
      </button>

      {recording && (
        <button
          type="button"
          onClick={input.cancel}
          className="rounded-lg px-2 py-1 text-[11px] text-slate-400 hover:bg-white/5 hover:text-slate-200"
          aria-label="Отменить запись"
        >
          {(input.recordingMs / 1000).toFixed(1)}с · отмена
        </button>
      )}

      <button
        type="button"
        onClick={() =>
          void (handsFree ? input.stopHandsFree() : input.startHandsFree())
        }
        disabled={
          handsFree
            ? false
            : disabled || busy || state === 'recording'
        }
        aria-pressed={handsFree}
        aria-label={handsFree ? 'Выключить Hands-free' : 'Включить Hands-free'}
        className={`flex h-10 items-center rounded-xl px-3 text-xs font-medium transition disabled:cursor-not-allowed disabled:opacity-40 ${
          handsFree
            ? 'bg-indigo-500/25 text-indigo-100 ring-1 ring-indigo-400/50'
            : 'border border-white/[0.08] bg-white/[0.04] text-slate-300 hover:bg-white/[0.08]'
        }`}
      >
        {handsFree ? 'Hands-free · ВКЛ' : 'Hands-free'}
      </button>
    </div>
  )
}