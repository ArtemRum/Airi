import { useSetupStore } from '../../../stores/useSetupStore'
import { SetupStep } from '../SetupStep'

interface FreeDescriptionStepProps {
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

export function FreeDescriptionStep({ onBack, onNext, onSkip, busy }: FreeDescriptionStepProps) {
  const freeDescription = useSetupStore((state) => state.answers.free_description)
  const setFreeDescription = useSetupStore((state) => state.setFreeDescription)

  return (
    <SetupStep
      title="Есть ли что-то ещё, что ты хотела бы рассказать мне о том, какой должна быть Airi?"
      subtitle="Необязательно: пара слов о характере, отношениях, привычках или интересах."
      onBack={onBack}
      onNext={onNext}
      onSkip={onSkip}
      busy={busy}
    >
      <label className="block text-xs text-slate-400">
        Своими словами
        <textarea
          value={freeDescription}
          onChange={(event) => setFreeDescription(event.target.value)}
          rows={5}
          maxLength={2000}
          placeholder="Например: не перебивай, когда я размышляю; больше интересуйся моими проектами"
          className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-3 py-2 text-sm leading-relaxed text-slate-100"
        />
      </label>
      <p className="text-[11px] leading-relaxed text-slate-500">
        Твой текст сохранится как пожелание пользователя. Перед сохранением ты увидишь итоговый
        образ Airi и сможешь всё изменить.
      </p>
    </SetupStep>
  )
}
