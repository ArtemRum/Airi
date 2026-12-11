import { useChatStore } from '../stores/useChatStore'
import { Icon } from './Icon'

function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('ru-RU', { day: 'numeric', month: 'short' })
}

export function Sidebar({ open, onClose }: { open: boolean; onClose: () => void }) {
  const sessions = useChatStore((state) => state.sessions)
  const activeSessionId = useChatStore((state) => state.activeSessionId)
  const status = useChatStore((state) => state.status)
  const newSession = useChatStore((state) => state.newSession)
  const selectSession = useChatStore((state) => state.selectSession)
  const deleteSession = useChatStore((state) => state.deleteSession)

  const busy = status === 'generating'

  return (
    <aside
      className={`fixed inset-y-0 left-0 z-40 flex w-[272px] flex-col border-r border-white/[0.06] bg-[#0e1118] transition-transform duration-200 md:static md:translate-x-0 ${
        open ? 'translate-x-0' : '-translate-x-full'
      }`}
    >
      <div className="flex h-16 shrink-0 items-center gap-3 px-5">
        <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-400/80 to-violet-600/80 text-white shadow-lg shadow-indigo-950/40">
          <Icon name="sparkle" className="h-5 w-5" />
        </div>
        <div className="min-w-0 flex-1">
          <div className="text-[15px] font-semibold tracking-tight text-slate-100">Airi</div>
          <div className="text-[11px] text-slate-500">AI Companion</div>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg p-1.5 text-slate-500 hover:bg-white/5 hover:text-slate-200 md:hidden"
          aria-label="Закрыть меню"
        >
          <Icon name="close" />
        </button>
      </div>

      <div className="px-3 pb-2">
        <button
          type="button"
          onClick={() => {
            void newSession()
            onClose()
          }}
          disabled={busy}
          className="flex w-full items-center gap-2 rounded-xl border border-indigo-400/20 bg-indigo-500/10 px-3.5 py-2.5 text-sm font-medium text-indigo-100 transition hover:bg-indigo-500/20 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Icon name="plus" className="h-4 w-4" />
          Новый разговор
        </button>
      </div>

      <div className="px-5 pb-2 pt-4 text-[11px] font-medium uppercase tracking-widest text-slate-600">
        Разговоры
      </div>

      <nav className="min-h-0 flex-1 space-y-1 overflow-y-auto px-3 pb-4" aria-label="Разговоры">
        {sessions.length === 0 && (
          <p className="px-2 py-3 text-xs leading-relaxed text-slate-600">
            Здесь появятся ваши разговоры.
          </p>
        )}
        {sessions.map((session) => {
          const active = session.id === activeSessionId
          return (
            <div
              key={session.id}
              className={`group flex items-center gap-1 rounded-xl px-2 transition ${
                active ? 'bg-white/[0.07]' : 'hover:bg-white/[0.04]'
              }`}
            >
              <button
                type="button"
                onClick={() => {
                  void selectSession(session.id)
                  onClose()
                }}
                disabled={busy && !active}
                className="min-w-0 flex-1 py-2.5 text-left disabled:opacity-40"
              >
                <div
                  className={`truncate text-[13px] ${active ? 'text-slate-100' : 'text-slate-400'}`}
                >
                  {session.title}
                </div>
                <div className="mt-0.5 text-[11px] text-slate-600">{formatDate(session.updated_at)}</div>
              </button>
              <button
                type="button"
                onClick={() => void deleteSession(session.id)}
                disabled={busy}
                aria-label={`Удалить разговор «${session.title}»`}
                className="shrink-0 rounded-lg p-2 text-slate-600 opacity-60 transition hover:bg-rose-500/10 hover:text-rose-300 group-hover:opacity-100 disabled:opacity-30"
              >
                <Icon name="trash" className="h-4 w-4" />
              </button>
            </div>
          )
        })}
      </nav>

      <div className="shrink-0 border-t border-white/[0.05] px-5 py-4 text-[11px] text-slate-600">
        Локальное приложение · данные на этом устройстве
      </div>
    </aside>
  )
}
