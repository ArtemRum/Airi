import { useSetupStore } from '../../../stores/useSetupStore'
import { OptionCard } from '../OptionCard'
import { SetupStep } from '../SetupStep'
import type { CapabilityStatus } from '../types'

interface BoundariesStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

const BADGE_TONE: Record<CapabilityStatus, 'amber' | 'rose'> = {
  available: 'amber',
  in_development: 'amber',
  unsupported: 'rose',
}

export function BoundariesStep({ onBack, onNext, onSkip, busy }: BoundariesStepProps) {
  const answers = useSetupStore((state) => state.answers)
  const patchAnswer = useSetupStore((state) => state.patchAnswer)
  const options = useSetupStore((state) => state.status?.catalog.boundary_options ?? [])
  const capabilities = useSetupStore((state) => state.status?.catalog.capabilities ?? [])
  const autonomyOptions = useSetupStore((state) => state.status?.catalog.autonomy_options ?? [])
  const boundaries = answers.boundaries
  const byId = new Map(capabilities.map((item) => [item.id, item]))

  function toggle(id: string) {
    patchAnswer('boundaries', {
      choices: boundaries.choices.includes(id)
        ? boundaries.choices.filter((item) => item !== id)
        : [...boundaries.choices, id],
    })
  }

  const groups = Array.from(new Set(options.map((option) => option.group).filter(Boolean)))

  return (
    <SetupStep
      title="Что Airi может делать самостоятельно, а что должна согласовывать с тобой?"
      subtitle="Эти ответы сохраняются как твои предпочтения и не выдают разрешений на действия."
      onBack={onBack}
      onNext={onNext}
      onSkip={onSkip}
      busy={busy}
    >
      {groups.map((group) => (
        <section key={group}>
          <h3 className="mb-2 mt-2 text-[11px] font-medium uppercase tracking-widest text-slate-500">
            {group}
          </h3>
          <div className="space-y-2">
            {options
              .filter((option) => option.group === group)
              .map((option) => {
                const cap = option.capability_id ? byId.get(option.capability_id) : undefined
                const badge = cap && cap.status !== 'available' ? cap.status_label : undefined
                return (
                  <OptionCard
                    key={option.id}
                    label={option.label}
                    description={option.description}
                    selected={boundaries.choices.includes(option.id)}
                    badge={badge}
                    badgeTone={cap ? BADGE_TONE[cap.status] : undefined}
                    onToggle={() => toggle(option.id)}
                  />
                )
              })}
          </div>
        </section>
      ))}

      <div className="pt-2">
        <p className="mb-2 text-xs text-slate-400">Автономность</p>
        <div className="flex flex-wrap gap-1.5">
          {autonomyOptions.map((option) => (
            <button
              key={option.id}
              type="button"
              aria-pressed={boundaries.autonomy === option.id}
              onClick={() =>
                patchAnswer('boundaries', {
                  autonomy: boundaries.autonomy === option.id ? null : option.id,
                })
              }
              className={`rounded-lg border px-3 py-1.5 text-[11px] transition ${
                boundaries.autonomy === option.id
                  ? 'border-indigo-400/60 bg-indigo-500/20 text-indigo-100'
                  : 'border-white/10 text-slate-400 hover:text-slate-200'
              }`}
            >
              {option.label}
            </button>
          ))}
        </div>
        <p className="mt-2 text-[11px] leading-relaxed text-slate-500">
          Опрос никогда не выдаёт доступ к файлам, командам или приложениям. Для реальных действий
          нужна отдельная подсистема разрешений, которой пока нет.
        </p>
      </div>
    </SetupStep>
  )
}
