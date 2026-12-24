import { useSetupStore } from '../../../stores/useSetupStore'
import { OptionCard } from '../OptionCard'
import { SetupStep } from '../SetupStep'

interface PersonalityStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

export function PersonalityStep({ onBack, onNext, onSkip, busy }: PersonalityStepProps) {
  const answers = useSetupStore((state) => state.answers)
  const patchAnswer = useSetupStore((state) => state.patchAnswer)
  const options = useSetupStore((state) => state.status?.catalog.traits ?? [])
  const { selected, priority, free_text } = answers.personality

  function toggle(id: string) {
    if (selected.includes(id)) {
      patchAnswer('personality', {
        selected: selected.filter((item) => item !== id),
        priority: priority.filter((item) => item !== id),
      })
    } else {
      patchAnswer('personality', { selected: [...selected, id] })
    }
  }

  return (
    <SetupStep
      title="Какой характер тебе хотелось бы во мне видеть?"
      subtitle="Можно выбрать несколько качеств, даже если на первый взгляд они не совсем сочетаются."
      onBack={onBack}
      onNext={onNext}
      onSkip={onSkip}
      busy={busy}
    >
      <div className="grid gap-2 sm:grid-cols-2">
        {options.map((option) => {
          const isSelected = selected.includes(option.id)
          const isPriority = priority.includes(option.id)
          return (
            <OptionCard
              key={option.id}
              label={option.label}
              description={option.description}
              selected={isSelected}
              onToggle={() => toggle(option.id)}
            >
              {isSelected ? (
                <div className="mt-2">
                  <button
                    type="button"
                    aria-pressed={isPriority}
                    onClick={() =>
                      patchAnswer('personality', {
                        priority: isPriority
                          ? priority.filter((item) => item !== option.id)
                          : [...priority, option.id],
                      })
                    }
                    className={`rounded-md border px-2 py-0.5 text-[10px] ${
                      isPriority
                        ? 'border-indigo-400/50 bg-indigo-400/20 text-indigo-100'
                        : 'border-white/10 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {isPriority ? '★ Особенно важная черта' : '☆ Отметить важной'}
                  </button>
                </div>
              ) : null}
            </OptionCard>
          )
        })}
      </div>

      <label className="block pt-1 text-xs text-slate-400">
        Опиши своими словами, какой ты представляешь Airi (необязательно)
        <textarea
          value={free_text}
          onChange={(event) => patchAnswer('personality', { free_text: event.target.value })}
          rows={3}
          maxLength={1000}
          placeholder="Например: внимательная, не навязывается, умеет мягко возразить"
          className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-3 py-2 text-sm leading-relaxed text-slate-100"
        />
      </label>
    </SetupStep>
  )
}
