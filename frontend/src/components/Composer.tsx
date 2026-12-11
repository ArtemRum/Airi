import { useState } from 'react'

import { useChatStore } from '../stores/useChatStore'
import { Icon } from './Icon'

const MAX_LENGTH = 4000

export function Composer() {
  const [value, setValue] = useState('')
  const send = useChatStore((state) => state.send)
  const status = useChatStore((state) => state.status)
  const ollama = useChatStore((state) => state.ollama)
  const connection = useChatStore((state) => state.connection)
  const activeSessionId = useChatStore((state) => state.activeSessionId)
  const model = useChatStore((state) => state.model)

  const generating = status === 'generating'
  const canSend =
    Boolean(value.trim()) &&
    Boolean(activeSessionId) &&
    Boolean(model) &&
    ollama === 'available' &&
    connection === 'connected' &&
    !generating

  const hint =
    ollama === 'unavailable'
      ? 'Ollama недоступна — проверьте локальный сервер'
      : connection !== 'connected'
        ? 'Нет соединения с backend'
        : !activeSessionId
          ? 'Создайте разговор, чтобы начать общение'
          : !model
            ? 'Установите модель в Ollama'
            : generating
              ? 'Airi печатает ответ…'
              : 'Enter — отправить · Shift+Enter — новая строка'

  function submit() {
    if (!canSend) return
    send(value)
    setValue('')
  }

  return (
    <div className="shrink-0 border-t border-white/[0.06] bg-[#0b0d12]/90 px-4 py-4 backdrop-blur md:px-8">
      <div className="mx-auto max-w-3xl">
        <form
          onSubmit={(event) => {
            event.preventDefault()
            submit()
          }}
          className="flex items-end gap-2 rounded-2xl border border-white/[0.08] bg-white/[0.04] p-2 transition focus-within:border-indigo-400/30"
        >
          <textarea
            value={value}
            onChange={(event) => setValue(event.target.value.slice(0, MAX_LENGTH))}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault()
                submit()
              }
            }}
            rows={1}
            maxLength={MAX_LENGTH}
            placeholder="Напишите сообщение…"
            aria-label="Сообщение"
            className="max-h-32 min-h-[38px] flex-1 resize-none bg-transparent px-2 py-2 text-sm text-slate-100 outline-none placeholder:text-slate-600"
          />
          <button
            type="submit"
            disabled={!canSend}
            aria-label="Отправить сообщение"
            className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-500 text-white shadow-lg shadow-indigo-950/40 transition hover:bg-indigo-400 disabled:cursor-not-allowed disabled:bg-white/[0.06] disabled:text-slate-600 disabled:shadow-none"
          >
            <Icon name="send" className="h-4 w-4" />
          </button>
        </form>
        <div className="mt-2 flex justify-between px-1 text-[11px] text-slate-600">
          <span>{hint}</span>
          {value.length > MAX_LENGTH * 0.9 && (
            <span className={value.length >= MAX_LENGTH ? 'text-rose-400' : ''}>
              {value.length}/{MAX_LENGTH}
            </span>
          )}
        </div>
      </div>
    </div>
  )
}
