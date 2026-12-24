import type { ReactNode } from 'react'

interface SetupStepProps {
  title: string
  subtitle?: string
  children: ReactNode
  onBack: () => void
  onNext: () => void
  onSkip: () => void
  busy?: boolean
}

export function SetupStep({
  title,
  subtitle,
  children,
  onBack,
  onNext,
  onSkip,
  busy = false,
}: SetupStepProps) {
  return (
    <div>
      <h2 className="text-base font-semibold text-slate-100 sm:text-lg">{title}</h2>
      {subtitle ? <p className="mt-1 text-xs text-slate-500">{subtitle}</p> : null}

      <div className="mt-5 space-y-3">{children}</div>

      <div className="mt-7 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.06] pt-4">
        <button
          type="button"
          onClick={onBack}
          className="rounded-lg px-2.5 py-2 text-xs text-slate-400 hover:text-slate-200"
        >
          Назад
        </button>
        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={onSkip}
            disabled={busy}
            className="rounded-lg px-3 py-2 text-xs text-slate-400 hover:text-slate-200 disabled:opacity-40"
          >
            Пропустить вопрос
          </button>
          <button
            type="button"
            onClick={onNext}
            disabled={busy}
            className="rounded-lg bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-40"
          >
            {busy ? 'Сохраняем…' : 'Далее'}
          </button>
        </div>
      </div>
    </div>
  )
}
