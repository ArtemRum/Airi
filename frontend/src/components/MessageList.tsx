import { useEffect, useRef } from 'react'

import { useChatStore } from '../stores/useChatStore'
import { Icon } from './Icon'
import { MessageBubble } from './MessageBubble'

export function MessageList() {
  const messages = useChatStore((state) => state.messages)
  const status = useChatStore((state) => state.status)
  const loadingMessages = useChatStore((state) => state.loadingMessages)
  const ollama = useChatStore((state) => state.ollama)
  const newSession = useChatStore((state) => state.newSession)
  const bottomRef = useRef<HTMLDivElement>(null)

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth', block: 'end' })
  }, [messages])

  if (status === 'loading' || loadingMessages) {
    return (
      <div className="flex flex-1 items-center justify-center">
        <div className="flex flex-col items-center gap-3 text-slate-500">
          <div className="h-6 w-6 animate-spin rounded-full border-2 border-white/10 border-t-indigo-400" />
          <span className="text-xs">Загружаем разговор…</span>
        </div>
      </div>
    )
  }

  if (messages.length === 0) {
    return (
      <div className="flex flex-1 items-center justify-center px-6">
        <div className="max-w-md text-center">
          <div className="mx-auto mb-5 flex h-14 w-14 items-center justify-center rounded-2xl border border-indigo-400/20 bg-indigo-500/10 text-indigo-300">
            <Icon name="sparkle" className="h-6 w-6" />
          </div>
          <h2 className="text-base font-medium text-slate-200">Начните разговор</h2>
          <p className="mt-2 text-sm leading-relaxed text-slate-500">
            {ollama === 'unavailable'
              ? 'Сначала подключите локальный сервер Ollama — инструкция выше.'
              : 'Напишите первое сообщение. История разговора сохранится автоматически.'}
          </p>
          <button
            type="button"
            onClick={() => void newSession()}
            disabled={status === 'generating'}
            className="mt-5 rounded-xl border border-white/10 bg-white/[0.04] px-4 py-2 text-xs text-slate-300 transition hover:bg-white/[0.08] disabled:opacity-40"
          >
            Новый разговор
          </button>
        </div>
      </div>
    )
  }

  return (
    <div className="flex-1 overflow-y-auto px-4 py-6 md:px-8" aria-label="История сообщений">
      <div className="mx-auto flex max-w-3xl flex-col gap-5">
        {messages.map((message) => (
          <MessageBubble key={message.id} message={message} />
        ))}
        <div ref={bottomRef} className="h-1" />
      </div>
    </div>
  )
}
