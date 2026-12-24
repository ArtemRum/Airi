import { useSetupStore } from '../../../stores/useSetupStore'
import { OptionCard } from '../OptionCard'
import { SetupStep } from '../SetupStep'

interface InitiativeStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

export function InitiativeStep({ onBack, onNext, onSkip, busy }: InitiativeStepProps) {
  const answers = useSetupStore((state) => state.answers)
  const patchAnswer = useSetupStore((state) => state.patchAnswer)
  const levels = useSetupStore((state) => state.status?.catalog.initiative_levels ?? [])
  const categories = useSetupStore((state) => state.status?.catalog.initiative_categories ?? [])
  const ini = answers.initiative
  const selected = ini.categories ?? {
    conversational: null,
    contextual: null,
    memory: null,
    task: null,
  }

  function toggleCategory(id: 'conversational' | 'contextual' | 'memory' | 'task') {
    patchAnswer('initiative', {
      categories: { ...selected, [id]: !selected[id] },
    })
  }

  return (
    <SetupStep
      title="Насколько самостоятельной ты должна быть в общении?"
      subtitle="Инициатива работает только внутри разговора и не даёт прав на внешние действия."
      onBack={onBack}
      onNext={onNext}
      onSkip={onSkip}
      busy={busy}
    >
      <div className="space-y-2">
        {levels.map((option) => (
          <OptionCard
            key={option.id}
            label={option.label}
            description={option.description}
            selected={ini.level === option.id}
            onToggle={() => patchAnswer('initiative', { level: ini.level === option.id ? null : option.id })}
          />
        ))}
      </div>

      <div className="pt-2">
        <p className="mb-2 text-[11px] font-medium uppercase tracking-widest text-slate-500">
          Поводы для инициативы
        </p>
        <div className="grid gap-2 sm:grid-cols-2">
          {categories.map((option) => {
            const active = Boolean(selected[option.id as keyof typeof selected])
            return (
              <OptionCard
                key={option.id}
                label={option.label}
                description={option.description}
                selected={active}
                badge={option.id === 'task' ? 'Пока отключено' : undefined}
                badgeTone={option.id === 'task' ? 'amber' : undefined}
                onToggle={() =>
                  toggleCategory(option.id as 'conversational' | 'contextual' | 'memory' | 'task')
                }
              />
            )
          })}
        </div>
        <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
          Высокая инициативность не разрешает менять файлы, выполнять команды или управлять
          приложениями.
        </p>
      </div>
    </SetupStep>
  )
}
