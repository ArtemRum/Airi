import { useChatStore } from '../stores/useChatStore'
import { Icon } from './Icon'

function StatusChip({
  label,
  state,
}: {
  label: string
  state: 'ok' | 'bad' | 'wait'
}) {
  const dot =
    state === 'ok' ? 'bg-emerald-400' : state === 'bad' ? 'bg-rose-400' : 'bg-amber-400'
  return (
    <span className="hidden items-center gap-1.5 rounded-full border border-white/[0.06] bg-white/[0.03] px-2.5 py-1 text-[11px] text-slate-400 sm:inline-flex">
      <span className={`h-1.5 w-1.5 rounded-full ${dot}`} />
      {label}
    </span>
  )
}

export function TopBar({
  onMenu,
  onSettings,
  onMemory,
}: {
  onMenu: () => void
  onSettings: () => void
  onMemory: () => void
}) {
  const sessions = useChatStore((state) => state.sessions)
  const activeSessionId = useChatStore((state) => state.activeSessionId)
  const connection = useChatStore((state) => state.connection)
  const ollama = useChatStore((state) => state.ollama)
  const models = useChatStore((state) => state.models)
  const model = useChatStore((state) => state.model)
  const setModel = useChatStore((state) => state.setModel)
  const refreshOllama = useChatStore((state) => state.refreshOllama)

  const title = sessions.find((session) => session.id === activeSessionId)?.title ?? 'Airi'

  return (
    <header className="flex h-16 shrink-0 items-center gap-3 border-b border-white/[0.06] px-4 md:px-6">
      <button
        type="button"
        onClick={onMenu}
        className="rounded-lg p-2 text-slate-400 hover:bg-white/5 hover:text-slate-100 md:hidden"
        aria-label="Открыть меню"
      >
        <Icon name="menu" />
      </button>

      <div className="min-w-0 flex-1">
        <h1 className="truncate text-sm font-medium text-slate-100">{title}</h1>
        <p className="text-[11px] text-slate-600">Разговор с локальным компаньоном</p>
      </div>

      <div className="flex items-center gap-2">
        <button
          type="button"
          onClick={onMemory}
          aria-label="Открыть память"
          className="rounded-lg p-2 text-slate-400 transition hover:bg-white/5 hover:text-slate-100"
        >
          <Icon name="brain" className="h-4 w-4" />
        </button>
        <button
          type="button"
          onClick={onSettings}
          aria-label="Открыть настройки"
          className="rounded-lg p-2 text-slate-400 transition hover:bg-white/5 hover:text-slate-100"
        >
          <Icon name="settings" className="h-4 w-4" />
        </button>
        <StatusChip
          label="Backend"
          state={connection === 'connected' ? 'ok' : connection === 'connecting' ? 'wait' : 'bad'}
        />
        <StatusChip
          label="Ollama"
          state={ollama === 'available' ? 'ok' : ollama === 'checking' ? 'wait' : 'bad'}
        />

        <div className="flex items-center gap-1.5 rounded-xl border border-white/[0.08] bg-white/[0.03] px-2 py-1.5">
          <select
            value={model ?? ''}
            onChange={(event) => setModel(event.target.value)}
            disabled={models.length === 0}
            aria-label="Модель"
            className="max-w-[160px] bg-transparent text-xs text-slate-300 outline-none disabled:text-slate-600"
          >
            {models.length === 0 && <option value="">Нет моделей</option>}
            {models.map((item) => (
              <option key={item.name} value={item.name} className="bg-[#151923]">
                {item.name}
              </option>
            ))}
          </select>
          <button
            type="button"
            onClick={() => void refreshOllama()}
            className="rounded-lg p-1 text-slate-500 transition hover:bg-white/5 hover:text-slate-200"
            aria-label="Обновить список моделей"
            title="Обновить список моделей"
          >
            <Icon name="refresh" className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>
    </header>
  )
}
