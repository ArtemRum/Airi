import { useEffect } from 'react'

import { useSetupStore } from '../../stores/useSetupStore'
import type { CapabilityStatus } from './types'

const SECTION_TITLES: Array<[string, string]> = [
  ['identity', 'Какая Airi получилась'],
  ['emotion_and_initiative', 'Эмоции и инициативность'],
  ['memory', 'Что она будет помнить'],
  ['boundaries', 'Каковы её границы'],
  ['character_wishes', 'Пожелание о характере'],
  ['free_description', 'Твоё пожелание'],
]

const STATUS_STYLES: Record<CapabilityStatus, string> = {
  available: 'border-emerald-400/25 bg-emerald-400/10 text-emerald-200',
  in_development: 'border-amber-400/25 bg-amber-400/10 text-amber-200',
  unsupported: 'border-rose-400/25 bg-rose-400/10 text-rose-200',
}

interface SetupResultProps {
  onEdit: () => void
  onCancel: () => void
}

export function SetupResult({ onEdit, onCancel }: SetupResultProps) {
  const preview = useSetupStore((state) => state.preview)
  const loading = useSetupStore((state) => state.loading)
  const saving = useSetupStore((state) => state.saving)
  const error = useSetupStore((state) => state.error)
  const loadPreview = useSetupStore((state) => state.loadPreview)
  const apply = useSetupStore((state) => state.apply)
  const rerun = useSetupStore((state) => state.mode === 'rerun')

  useEffect(() => {
    if (!preview && !error) void loadPreview()
  }, [preview, error, loadPreview])

  return (
    <div>
      <h2 className="text-base font-semibold text-slate-100 sm:text-lg">
        {rerun ? 'Проверь обновлённый образ Airi' : 'Вот какой компаньон получился'}
      </h2>
      <p className="mt-1 text-xs text-slate-500">
        Ничего не применено до подтверждения. Накопленная адаптация, история и голос останутся на
        месте.
      </p>

      {loading && !preview ? (
        <p role="status" className="mt-6 text-xs text-slate-400">
          Формируем предварительный образ…
        </p>
      ) : null}

      {error ? (
        <div role="alert" className="mt-4 rounded-lg border border-rose-400/20 bg-rose-400/[0.07] p-3 text-xs text-rose-200">
          <p>{error}</p>
          <button
            type="button"
            onClick={() => void loadPreview()}
            className="mt-2 rounded-md border border-rose-400/25 px-2.5 py-1 text-[11px] hover:bg-rose-400/10"
          >
            Повторить
          </button>
        </div>
      ) : null}

      {preview ? (
        <div className="mt-5 space-y-4">
          <blockquote className="rounded-xl border border-indigo-400/20 bg-indigo-400/[0.06] p-4 text-sm italic leading-relaxed text-indigo-100">
            «{preview.intro}»
          </blockquote>

          {SECTION_TITLES.map(([key, title]) => {
            const lines = preview.sections[key] ?? []
            if (lines.length === 0) return null
            return (
              <section key={key} className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3">
                <h3 className="mb-2 text-[11px] font-medium uppercase tracking-widest text-slate-500">
                  {title}
                </h3>
                <ul className="space-y-1.5 text-xs leading-relaxed text-slate-300">
                  {lines.map((line, index) => (
                    <li key={`${key}-${index}`}>{line}</li>
                  ))}
                </ul>
              </section>
            )
          })}

          {preview.capabilities.length > 0 ? (
            <section className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3">
              <h3 className="mb-2 text-[11px] font-medium uppercase tracking-widest text-slate-500">
                Чему она должна научиться
              </h3>
              <ul className="space-y-2">
                {preview.capabilities.map((cap) => (
                  <li key={cap.id} className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-300">
                    <span>
                      {cap.name}
                      {cap.priority ? <span className="ml-1 text-indigo-300">★</span> : null}
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[10px] ${STATUS_STYLES[cap.status]}`}
                    >
                      {cap.status_label}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          ) : null}

          {preview.limitations.length > 0 ? (
            <section className="rounded-xl border border-amber-400/15 bg-amber-400/[0.04] p-3">
              <h3 className="mb-2 text-[11px] font-medium uppercase tracking-widest text-amber-200/80">
                Важные ограничения
              </h3>
              <ul className="list-disc space-y-1 pl-4 text-[11px] leading-relaxed text-amber-100/80">
                {preview.limitations.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            </section>
          ) : null}

          {preview.warnings.length > 0 ? (
            <ul className="space-y-1 text-[11px] text-slate-500">
              {preview.warnings.map((item, index) => (
                <li key={index}>{item}</li>
              ))}
            </ul>
          ) : null}
        </div>
      ) : null}

      <div className="mt-7 flex flex-wrap items-center justify-between gap-2 border-t border-white/[0.06] pt-4">
        <button
          type="button"
          onClick={onEdit}
          className="rounded-lg px-3 py-2 text-xs text-slate-400 hover:text-slate-200"
        >
          Вернуться к вопросам
        </button>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={onCancel}
            className="rounded-lg px-3 py-2 text-xs text-slate-400 hover:text-slate-200"
          >
            Отменить
          </button>
          <button
            type="button"
            onClick={() => void apply()}
            disabled={saving || loading || !preview}
            className="rounded-lg bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-40"
          >
            {saving ? 'Сохраняем…' : 'Сохранить настройки'}
          </button>
        </div>
      </div>
    </div>
  )
}
