import { useSetupStore } from '../../../stores/useSetupStore'
import { OptionCard } from '../OptionCard'
import { SetupStep } from '../SetupStep'

interface RoleStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

export function RoleStep({ onBack, onNext, onSkip, busy }: RoleStepProps) {
  const answers = useSetupStore((state) => state.answers)
  const patchAnswer = useSetupStore((state) => state.patchAnswer)
  const options = useSetupStore((state) => state.status?.catalog.roles ?? [])
  const { primary, secondary, custom_description } = answers.role

  function toggleSecondary(id: string) {
    patchAnswer('role', {
      secondary: secondary.includes(id) ? secondary.filter((item) => item !== id) : [...secondary, id],
    })
  }

  return (
    <SetupStep
      title="Какую роль ты представляешь для меня?"
      subtitle="Выбери основную роль и, если хочется, добавь ещё несколько."
      onBack={onBack}
      onNext={onNext}
      onSkip={onSkip}
      busy={busy}
    >
      {options.length === 0 ? (
        <p className="text-xs text-amber-300">Варианты ролей пока не загружены.</p>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2">
          {options.map((option) => {
            const isPrimary = primary === option.id
            const isSecondary = secondary.includes(option.id)
            return (
              <OptionCard
                key={option.id}
                label={option.label}
                description={option.description}
                selected={isPrimary || isSecondary}
                onToggle={() =>
                  patchAnswer('role', {
                    primary: isPrimary ? null : option.id,
                    secondary: secondary.filter((item) => item !== option.id),
                  })
                }
              >
                <div className="mt-2 flex flex-wrap gap-2 text-[10px]">
                  <button
                    type="button"
                    aria-pressed={isPrimary}
                    onClick={() =>
                      patchAnswer('role', {
                        primary: isPrimary ? null : option.id,
                        secondary: secondary.filter((item) => item !== option.id),
                      })
                    }
                    className={`rounded-md border px-2 py-0.5 ${
                      isPrimary
                        ? 'border-indigo-400/50 bg-indigo-400/20 text-indigo-100'
                        : 'border-white/10 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {isPrimary ? 'Основная роль ✓' : 'Сделать основной'}
                  </button>
                  {option.id !== 'other' ? (
                    <button
                      type="button"
                      aria-pressed={isSecondary}
                      onClick={() => toggleSecondary(option.id)}
                      className={`rounded-md border px-2 py-0.5 ${
                        isSecondary
                          ? 'border-indigo-400/50 bg-indigo-400/10 text-indigo-100'
                          : 'border-white/10 text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      {isSecondary ? 'Доп. роль ✓' : '+ Доп. роль'}
                    </button>
                  ) : null}
                </div>
              </OptionCard>
            )
          })}
        </div>
      )}

      <label className="block pt-1 text-xs text-slate-400">
        Другое или уточнение (необязательно)
        <input
          value={custom_description}
          onChange={(event) => patchAnswer('role', { custom_description: event.target.value })}
          maxLength={500}
          placeholder="Например: спокойный наставник в технических вопросах"
          className="mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-3 py-2 text-sm text-slate-100"
        />
      </label>
    </SetupStep>
  )
}
