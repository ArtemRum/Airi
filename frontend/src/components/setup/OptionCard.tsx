import type { ReactNode } from 'react'

interface OptionCardProps {
  label: string
  description?: string
  selected: boolean
  onToggle: () => void
  badge?: string
  badgeTone?: 'emerald' | 'amber' | 'rose' | 'slate'
  children?: ReactNode
}

const BADGE_STYLES: Record<NonNullable<OptionCardProps['badgeTone']>, string> = {
  emerald: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-200',
  amber: 'border-amber-400/25 bg-amber-400/10 text-amber-200',
  rose: 'border-rose-400/25 bg-rose-400/10 text-rose-200',
  slate: 'border-white/10 bg-white/5 text-slate-300',
}

export function OptionCard({
  label,
  description,
  selected,
  onToggle,
  badge,
  badgeTone = 'slate',
  children,
}: OptionCardProps) {
  return (
    <div
      className={`rounded-xl border p-3 transition ${
        selected
          ? 'border-indigo-400/60 bg-indigo-500/15 shadow-[0_0_0_1px_rgba(129,140,248,0.25)]'
          : 'border-white/[0.08] bg-white/[0.02] hover:border-white/20 hover:bg-white/[0.05]'
      }`}
    >
      <button
        type="button"
        aria-pressed={selected}
        onClick={onToggle}
        className="w-full text-left focus:outline-none focus-visible:ring-2 focus-visible:ring-indigo-400/60"
      >
        <div className="flex flex-wrap items-start justify-between gap-2">
          <span className="text-sm font-medium text-slate-100">{label}</span>
          {badge ? (
            <span
              className={`shrink-0 rounded-full border px-2 py-0.5 text-[10px] ${BADGE_STYLES[badgeTone]}`}
            >
              {badge}
            </span>
          ) : null}
        </div>
        {description ? (
          <p className="mt-1 text-[11px] leading-relaxed text-slate-400">{description}</p>
        ) : null}
      </button>
      {children}
    </div>
  )
}
