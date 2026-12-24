import { useSetupStore } from '../../../stores/useSetupStore'
import { preferenceLabel } from '../labels'
import { OptionCard } from '../OptionCard'
import { SetupStep } from '../SetupStep'

interface EmotionStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

export function EmotionStep({ onBack, onNext, onSkip, busy }: EmotionStepProps) {
  const answers = useSetupStore((state) => state.answers)
  const patchAnswer = useSetupStore((state) => state.patchAnswer)
  const options = useSetupStore((state) => state.status?.catalog.emotion_styles ?? [])
  const importance = useSetupStore(
    (state) => state.status?.catalog.preferences.voice_visual_importance ?? [],
  )
  const emotion = answers.emotion

  return (
    <SetupStep
      title="Как ты должна проявлять эмоции?"
      subtitle="Речь о манере переходов, а не о постоянном настроении: чувства всё равно будут меняться по ходу разговора."
      onBack={onBack}
      onNext={onNext}
      onSkip={onSkip}
      busy={busy}
    >
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map((option) => (
          <OptionCard
            key={option.id}
            label={option.label}
            description={option.description}
            selected={emotion.style === option.id}
            onToggle={() =>
              patchAnswer('emotion', { style: emotion.style === option.id ? null : option.id })
            }
          />
        ))}
      </div>

      <div className="pt-2">
        <p className="text-xs text-slate-400">
          Насколько важна эмоциональная выразительность в голосе и визуальном образе?
        </p>
        <div className="mt-2 flex flex-wrap gap-1.5">
          {importance.map((value) => (
            <button
              key={value}
              type="button"
              aria-pressed={emotion.voice_visual_importance === value}
              onClick={() =>
                patchAnswer('emotion', {
                  voice_visual_importance: emotion.voice_visual_importance === value ? null : value,
                })
              }
              className={`rounded-lg border px-3 py-1.5 text-[11px] transition ${
                emotion.voice_visual_importance === value
                  ? 'border-indigo-400/60 bg-indigo-500/20 text-indigo-100'
                  : 'border-white/10 text-slate-400 hover:text-slate-200'
              }`}
            >
              {preferenceLabel(value)}
            </button>
          ))}
        </div>
        <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
          Аватар пока не реализован, а для текущего голоса эмоции влияют на паузы и подачу, а не на
          тембр. Пожелание будет сохранено отдельно.
        </p>
      </div>
    </SetupStep>
  )
}
