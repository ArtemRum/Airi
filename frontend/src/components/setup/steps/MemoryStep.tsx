import { useSetupStore } from '../../../stores/useSetupStore'
import { OptionCard } from '../OptionCard'
import { SetupStep } from '../SetupStep'

interface MemoryStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

export function MemoryStep({ onBack, onNext, onSkip, busy }: MemoryStepProps) {
  const answers = useSetupStore((state) => state.answers)
  const patchAnswer = useSetupStore((state) => state.patchAnswer)
  const categories = useSetupStore((state) => state.status?.catalog.memory_categories ?? [])
  const modes = useSetupStore((state) => state.status?.catalog.memory_capture_modes ?? [])
  const memory = answers.memory

  function toggleCategory(id: string) {
    patchAnswer('memory', {
      categories: memory.categories.includes(id)
        ? memory.categories.filter((item) => item !== id)
        : [...memory.categories, id],
    })
  }

  return (
    <SetupStep
      title="Что тебе хотелось бы, чтобы я запоминала?"
      subtitle="Память остаётся локальной. Важные сведения для Core Memory по-прежнему требуют твоего подтверждения."
      onBack={onBack}
      onNext={onNext}
      onSkip={onSkip}
      busy={busy}
    >
      <div className="grid gap-2 sm:grid-cols-2">
        {categories.map((option) => (
          <OptionCard
            key={option.id}
            label={option.label}
            description={option.description}
            selected={memory.categories.includes(option.id)}
            onToggle={() => toggleCategory(option.id)}
          />
        ))}
      </div>

      <div className="pt-2">
        <p className="mb-2 text-xs text-slate-400">
          Хочу, чтобы Airi самостоятельно запоминала полезную информацию
        </p>
        <div className="space-y-2">
          {modes.map((option) => (
            <OptionCard
              key={option.id}
              label={option.label}
              description={option.description}
              selected={memory.capture_mode === option.id}
              onToggle={() =>
                patchAnswer('memory', {
                  capture_mode: memory.capture_mode === option.id ? null : option.id,
                })
              }
            />
          ))}
        </div>
        <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
          Режим автозахвата сейчас задаётся в конфигурации backend: твой выбор сохранится как
          предпочтение, а не изменит параметры запуска.
        </p>
      </div>
    </SetupStep>
  )
}
