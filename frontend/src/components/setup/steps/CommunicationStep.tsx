import { useSetupStore } from '../../../stores/useSetupStore'
import { preferenceLabel } from '../labels'
import { OptionCard } from '../OptionCard'
import { SetupStep } from '../SetupStep'

interface CommunicationStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

const PREFERENCE_FIELDS: Array<{
  key: 'question_frequency' | 'emoji' | 'structure' | 'explanations' | 'long_messages'
  title: string
}> = [
  { key: 'question_frequency', title: 'Встречные вопросы' },
  { key: 'emoji', title: 'Эмодзи' },
  { key: 'structure', title: 'Структура ответа' },
  { key: 'explanations', title: 'Сколько объяснять' },
  { key: 'long_messages', title: 'Длинные сообщения' },
]

export function CommunicationStep({ onBack, onNext, onSkip, busy }: CommunicationStepProps) {
  const answers = useSetupStore((state) => state.answers)
  const patchAnswer = useSetupStore((state) => state.patchAnswer)
  const options = useSetupStore((state) => state.status?.catalog.communication_styles ?? [])
  const preferences = useSetupStore((state) => state.status?.catalog.preferences ?? {})
  const comm = answers.communication

  function toggleStyle(id: string) {
    patchAnswer('communication', {
      styles: comm.styles.includes(id)
        ? comm.styles.filter((item) => item !== id)
        : [...comm.styles, id],
    })
  }

  return (
    <SetupStep
      title="Как тебе больше нравится общаться?"
      subtitle="Это предпочтения формата ответов — они не меняют характер Airi."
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
            selected={comm.styles.includes(option.id)}
            onToggle={() => toggleStyle(option.id)}
          />
        ))}
      </div>

      <div className="space-y-2 pt-2">
        <p className="text-[11px] font-medium uppercase tracking-widest text-slate-500">
          Дополнительные предпочтения
        </p>
        {PREFERENCE_FIELDS.map(({ key, title }) => {
          const values = preferences[key] ?? []
          return (
            <div key={key} className="flex flex-wrap items-center gap-2">
              <span className="w-44 shrink-0 text-xs text-slate-400">{title}</span>
              <div className="flex flex-wrap gap-1.5">
                {values.map((value) => (
                  <button
                    key={value}
                    type="button"
                    aria-pressed={comm[key] === value}
                    onClick={() => patchAnswer('communication', { [key]: comm[key] === value ? null : value })}
                    className={`rounded-lg border px-2.5 py-1 text-[11px] transition ${
                      comm[key] === value
                        ? 'border-indigo-400/60 bg-indigo-500/20 text-indigo-100'
                        : 'border-white/10 text-slate-400 hover:text-slate-200'
                    }`}
                  >
                    {preferenceLabel(value)}
                  </button>
                ))}
              </div>
            </div>
          )
        })}
      </div>
    </SetupStep>
  )
}
