import { useMemoryStore } from '../stores/useMemoryStore'

const secondary =
  'rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-white/5 disabled:opacity-40'

export function MemoryDiaryPanel() {
  const store = useMemoryStore()

  return (
    <div
      role="region"
      aria-label="Дневник Airi"
      className="min-h-0 flex-1 overflow-y-auto p-4"
    >
      <div className="mb-3 flex flex-wrap items-center gap-2">
        <p className="flex-1 text-[11px] text-slate-400">
          Дневник обновляет Sleep Engine во время консолидации: локальная LLM кратко
          описывает прошедшие дни по разговорам.
        </p>
        <button
          type="button"
          className={secondary}
          disabled={store.busy}
          onClick={() => void store.runConsolidation()}
        >
          {store.busy ? 'Обновляем…' : 'Обновить дневник'}
        </button>
      </div>
      {store.error && (
        <p role="alert" className="mb-3 text-[11px] text-rose-300">
          {store.error}
        </p>
      )}
      {store.notice && (
        <p role="status" className="mb-3 text-[11px] text-emerald-300">
          {store.notice}
        </p>
      )}
      {store.loading && (
        <p role="status" className="text-[11px] text-slate-400">
          Загружаем дневник…
        </p>
      )}
      {!store.loading && store.diary.length === 0 && (
        <p role="status" className="text-[11px] text-slate-500">
          Дневник пока пуст. Записи появятся после разговоров и консолидации.
        </p>
      )}
      {store.diary.map((entry) => (
        <article
          key={entry.id}
          className="mb-3 rounded-xl border border-white/[0.07] p-3"
        >
          <div className="flex flex-wrap items-center gap-2 text-[10px] text-slate-500">
            <span className="text-slate-300">{entry.entry_date}</span>
            <span>ходов: {entry.source_count}</span>
            {entry.model && <span>модель: {entry.model}</span>}
          </div>
          <p className="mt-2 whitespace-pre-wrap text-sm leading-relaxed text-slate-200">
            {entry.content}
          </p>
        </article>
      ))}
    </div>
  )
}
