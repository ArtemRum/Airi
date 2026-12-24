import { useEffect, useRef } from 'react'

import { useSetupStore } from '../../stores/useSetupStore'
import { SetupProgress } from './SetupProgress'
import { SetupResult } from './SetupResult'
import { SetupWelcome } from './SetupWelcome'
import { BoundariesStep } from './steps/BoundariesStep'
import { CapabilitiesStep } from './steps/CapabilitiesStep'
import { CommunicationStep } from './steps/CommunicationStep'
import { EmotionStep } from './steps/EmotionStep'
import { FreeDescriptionStep } from './steps/FreeDescriptionStep'
import { InitiativeStep } from './steps/InitiativeStep'
import { MemoryStep } from './steps/MemoryStep'
import { PersonalityStep } from './steps/PersonalityStep'
import { RoleStep } from './steps/RoleStep'

export function AiriSetupWizard() {
  const open = useSetupStore((state) => state.open)
  const step = useSetupStore((state) => state.step)
  const mode = useSetupStore((state) => state.mode)
  const answers = useSetupStore((state) => state.answers)
  const notice = useSetupStore((state) => state.notice)
  const setStep = useSetupStore((state) => state.setStep)
  const saveDraft = useSetupStore((state) => state.saveDraft)
  const closeWizard = useSetupStore((state) => state.closeWizard)
  const skip = useSetupStore((state) => state.skip)
  const autosaveReady = useRef(false)

  useEffect(() => {
    if (!open) {
      autosaveReady.current = false
      return
    }
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') void closeWizard()
    }
    window.addEventListener('keydown', onKeyDown)
    return () => window.removeEventListener('keydown', onKeyDown)
  }, [open, closeWizard])

  // Черновик автоматически сохраняется при изменении ответов, но не применяется к личности.
  useEffect(() => {
    if (!open || step < 1 || step > 9) return
    if (!autosaveReady.current) {
      autosaveReady.current = true
      return
    }
    const timer = window.setTimeout(() => void saveDraft(), 700)
    return () => window.clearTimeout(timer)
  }, [open, step, answers, saveDraft])

  if (!open) return null

  const nav = {
    onBack: () => void setStep(step - 1),
    onNext: () => void setStep(step + 1),
    onSkip: () => void setStep(10),
    busy: false, // автосохранение черновика не блокирует навигацию
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/75 p-3 sm:p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-label="Airi Setup Wizard"
        className="max-h-[94vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-white/10 bg-[#12151d] p-5 shadow-2xl sm:p-6"
      >
        <div className="mb-4 flex items-center justify-between">
          <span className="text-[11px] uppercase tracking-widest text-indigo-300/80">
            Знакомство с Airi
          </span>
          <button
            type="button"
            onClick={() => void closeWizard()}
            aria-label="Закрыть настройку"
            className="rounded-lg p-1.5 text-slate-500 hover:bg-white/5 hover:text-slate-200"
          >
            ✕
          </button>
        </div>

        <SetupProgress step={step} />

        {mode === 'rerun' && step >= 1 && step <= 9 ? (
          <p role="status" className="mb-4 text-[11px] text-indigo-200/80">
            Текущие настройки уже загружены. Можно изменить только нужные разделы.
          </p>
        ) : null}

        {step === 0 ? (
          <SetupWelcome
            rerun={mode === 'rerun'}
            onStart={() => void setStep(1)}
            onLater={() => void skip()}
          />
        ) : step === 1 ? (
          <RoleStep {...nav} />
        ) : step === 2 ? (
          <PersonalityStep {...nav} />
        ) : step === 3 ? (
          <CommunicationStep {...nav} />
        ) : step === 4 ? (
          <EmotionStep {...nav} />
        ) : step === 5 ? (
          <InitiativeStep {...nav} />
        ) : step === 6 ? (
          <MemoryStep {...nav} />
        ) : step === 7 ? (
          <CapabilitiesStep {...nav} />
        ) : step === 8 ? (
          <BoundariesStep {...nav} />
        ) : step === 9 ? (
          <FreeDescriptionStep {...nav} />
        ) : (
          <SetupResult onEdit={() => void setStep(1)} onCancel={() => void closeWizard()} />
        )}

        {notice && step > 0 && step <= 9 ? (
          <p role="status" className="mt-3 text-[11px] text-amber-300/90">
            {notice}
          </p>
        ) : null}
      </div>
    </div>
  )
}
