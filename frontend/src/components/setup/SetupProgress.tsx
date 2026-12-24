interface SetupProgressProps {
  step: number // 0 — приветствие, 1..9 — вопросы, 10 — результат
}

export function SetupProgress({ step }: SetupProgressProps) {
  const question = Math.min(9, Math.max(0, step))
  const percent = Math.round((question / 9) * 100)
  return (
    <div className="mb-5">
      <div className="mb-2 flex items-center justify-between text-[11px] text-slate-400">
        <span>{step === 0 ? 'Знакомство' : step >= 10 ? 'Почти готово' : `Вопрос ${question} из 9`}</span>
        <span>{percent}%</span>
      </div>
      <div
        role="progressbar"
        aria-valuenow={percent}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label="Прогресс настройки Airi"
        className="h-1.5 w-full overflow-hidden rounded-full bg-white/[0.07]"
      >
        <div
          className="h-full rounded-full bg-indigo-400 transition-all duration-300"
          style={{ width: `${percent}%` }}
        />
      </div>
    </div>
  )
}
