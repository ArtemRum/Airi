import { useSetupStore } from '../../../stores/useSetupStore'
import { OptionCard } from '../OptionCard'
import { SetupStep } from '../SetupStep'
import type { CapabilityStatus } from '../types'

interface CapabilitiesStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

const BADGE_TONE: Record<CapabilityStatus, 'emerald' | 'amber' | 'rose'> = {
  available: 'emerald',
  in_development: 'amber',
  unsupported: 'rose',
}

export function CapabilitiesStep({ onBack, onNext, onSkip, busy }: CapabilitiesStepProps) {
  const answers = useSetupStore((state) => state.answers)
  const patchAnswer = useSetupStore((state) => state.patchAnswer)
  const catalog = useSetupStore((state) => state.status?.catalog)
  const { desired_ids, priority_ids } = answers.capabilities
  const byId = new Map((catalog?.capabilities ?? []).map((item) => [item.id, item]))

  function toggle(id: string) {
    if (desired_ids.includes(id)) {
      patchAnswer('capabilities', {
        desired_ids: desired_ids.filter((item) => item !== id),
        priority_ids: priority_ids.filter((item) => item !== id),
      })
    } else {
      patchAnswer('capabilities', { desired_ids: [...desired_ids, id] })
    }
  }

  return (
    <SetupStep
      title="Чем бы ты хотела, чтобы я могла тебе помогать?"
      subtitle="Отметь желаемые возможности. Статус показывает, что уже работает, а что только запланировано."
      onBack={onBack}
      onNext={onNext}
      onSkip={onSkip}
      busy={busy}
    >
      {(catalog?.capability_groups ?? []).map((group) => (
        <section key={group.id}>
          <h3 className="mb-2 mt-2 text-[11px] font-medium uppercase tracking-widest text-slate-500">
            {group.label}
          </h3>
          <div className="grid gap-2 sm:grid-cols-2">
            {group.capabilities.map((id) => {
              const cap = byId.get(id)
              if (!cap) return null
              const selected = desired_ids.includes(id)
              const isPriority = priority_ids.includes(id)
              return (
                <OptionCard
                  key={id}
                  label={cap.name}
                  description={cap.availability}
                  selected={selected}
                  badge={cap.status_label}
                  badgeTone={BADGE_TONE[cap.status]}
                  onToggle={() => toggle(id)}
                >
                  {selected ? (
                    <button
                      type="button"
                      aria-pressed={isPriority}
                      onClick={() =>
                        patchAnswer('capabilities', {
                          priority_ids: isPriority
                            ? priority_ids.filter((item) => item !== id)
                            : [...priority_ids, id],
                        })
                      }
                      className={`mt-2 rounded-md border px-2 py-0.5 text-[10px] ${
                        isPriority
                          ? 'border-indigo-400/50 bg-indigo-400/20 text-indigo-100'
                          : 'border-white/10 text-slate-400 hover:text-slate-200'
                      }`}
                    >
                      {isPriority ? '★ Приоритет' : '☆ Отметить приоритетной'}
                    </button>
                  ) : null}
                </OptionCard>
              )
            })}
          </div>
        </section>
      ))}
      <p className="text-[11px] leading-relaxed text-slate-500">
        Выбор сохраняется как пожелание на будущее и не включает возможности, которых ещё нет.
      </p>
    </SetupStep>
  )
}
