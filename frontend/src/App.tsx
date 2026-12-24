import { useEffect, useRef, useState } from 'react'

import { AiriSetupWizard } from './components/setup/AiriSetupWizard'
import { Composer } from './components/Composer'
import { Icon } from './components/Icon'
import { MemoryBrowser } from './components/MemoryBrowser'
import { MessageList } from './components/MessageList'
import { Onboarding } from './components/Onboarding'
import { SettingsModal } from './components/SettingsModal'
import { Sidebar } from './components/Sidebar'
import { TopBar } from './components/TopBar'
import { useChatStore } from './stores/useChatStore'
import { useMemoryStore } from './stores/useMemoryStore'
import { useSetupStore } from './stores/useSetupStore'
import { useVoiceInput } from './voice/hooks/useVoiceInput'

export default function App() {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const input = useVoiceInput()
  const setSettingsOpen = useChatStore((state) => state.setSettingsOpen)
  const setMemoryOpen = useMemoryStore((state) => state.setOpen)
  const initialize = useChatStore((state) => state.initialize)
  const profile = useChatStore((state) => state.profile)
  const ollama = useChatStore((state) => state.ollama)
  const error = useChatStore((state) => state.error)
  const clearError = useChatStore((state) => state.clearError)
  const refreshOllama = useChatStore((state) => state.refreshOllama)

  const setupStatus = useSetupStore((state) => state.status)
  const setupOpen = useSetupStore((state) => state.open)
  const invitationDismissed = useSetupStore((state) => state.invitationDismissed)
  const setupLoad = useSetupStore((state) => state.load)
  const setupOpenWizard = useSetupStore((state) => state.openWizard)
  const dismissInvitation = useSetupStore((state) => state.dismissInvitation)
  const autoOpened = useRef(false)

  useEffect(() => {
    void initialize()
    void setupLoad()
  }, [initialize, setupLoad])

  useEffect(() => {
    if (autoOpened.current) return
    if (!profile || profile.onboarding_completed || !setupStatus) return
    if (setupStatus.status === 'completed') return
    autoOpened.current = true
    void setupOpenWizard('first_run')
  }, [profile, setupStatus, setupOpenWizard])

  const showInvitation =
    Boolean(profile?.onboarding_completed) &&
    !invitationDismissed &&
    !setupOpen &&
    (setupStatus?.status === 'skipped' || setupStatus?.status === 'in_progress')

  return (
    <div className="flex h-full w-full overflow-hidden bg-[#0b0d12] text-slate-200">
      {sidebarOpen && (
        <div
          className="fixed inset-0 z-30 bg-black/60 md:hidden"
          onClick={() => setSidebarOpen(false)}
          aria-hidden="true"
        />
      )}
      <Sidebar open={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      <main className="flex min-w-0 flex-1 flex-col">
        <TopBar
          onMenu={() => setSidebarOpen(true)}
          onSettings={() => setSettingsOpen(true)}
          onMemory={() => setMemoryOpen(true)}
        />

        {showInvitation && (
          <div
            role="status"
            className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-indigo-400/15 bg-indigo-400/[0.06] px-4 py-2.5 text-xs text-indigo-100/90 md:px-8"
          >
            <span className="flex-1 leading-relaxed">
              Незавершённое знакомство с Airi: можно настроить характер, манеру общения и
              пожелания в любой момент. Обычный чат уже работает.
            </span>
            <button
              type="button"
              onClick={() => void setupOpenWizard('rerun')}
              className="rounded-lg border border-indigo-400/25 px-3 py-1.5 font-medium text-indigo-100 hover:bg-indigo-400/10"
            >
              Продолжить знакомство
            </button>
            <button
              type="button"
              onClick={dismissInvitation}
              aria-label="Скрыть приглашение"
              className="rounded-lg p-1 text-indigo-200/70 hover:bg-indigo-400/10"
            >
              <Icon name="close" className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        {ollama === 'unavailable' && (
          <div
            role="status"
            className="flex shrink-0 flex-wrap items-center gap-x-3 gap-y-2 border-b border-amber-400/15 bg-amber-400/[0.07] px-4 py-3 text-xs text-amber-100/90 md:px-8"
          >
            <span className="flex h-6 w-6 items-center justify-center rounded-lg bg-amber-400/15">
              <Icon name="sparkle" className="h-3.5 w-3.5" />
            </span>
            <span className="min-w-[260px] flex-1 leading-relaxed">
              Ollama недоступна. Запустите локальный сервер (
              <code className="rounded bg-black/30 px-1 py-0.5">ollama serve</code>) и убедитесь,
              что установлена хотя бы одна модель.
            </span>
            <button
              type="button"
              onClick={() => void refreshOllama()}
              className="rounded-lg border border-amber-400/25 px-3 py-1.5 font-medium text-amber-100 hover:bg-amber-400/10"
            >
              Проверить снова
            </button>
          </div>
        )}

        {error && (
          <div
            role="alert"
            className="flex shrink-0 items-center gap-3 border-b border-rose-400/15 bg-rose-400/[0.07] px-4 py-2.5 text-xs text-rose-100/90 md:px-8"
          >
            <span className="min-w-0 flex-1">{error}</span>
            <button
              type="button"
              onClick={clearError}
              className="rounded-lg p-1 text-rose-200/70 hover:bg-rose-400/10"
              aria-label="Скрыть ошибку"
            >
              <Icon name="close" className="h-3.5 w-3.5" />
            </button>
          </div>
        )}

        <MessageList />
        <Composer input={input} />
      </main>

      <SettingsModal input={input} />
      <MemoryBrowser />
      {!setupOpen && <Onboarding />}
      <AiriSetupWizard />
    </div>
  )
}
