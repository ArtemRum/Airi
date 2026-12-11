import type { Message } from '../types'

function time(iso: string): string {
  return new Date(iso).toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
}

export function MessageBubble({ message }: { message: Message }) {
  const isUser = message.role === 'user'
  const thinking = !isUser && message.status === 'pending' && message.content.length === 0

  return (
    <div className={`flex ${isUser ? 'justify-end' : 'justify-start'}`}>
      <div
        className={`max-w-[88%] rounded-2xl px-4 py-3 text-sm leading-relaxed md:max-w-[72%] ${
          isUser
            ? 'border border-indigo-400/20 bg-indigo-500/15 text-indigo-50'
            : 'border border-white/[0.06] bg-white/[0.04] text-slate-200'
        }`}
      >
        <div className="mb-1.5 flex items-center gap-2 text-[10px] uppercase tracking-widest text-slate-500">
          <span>{isUser ? 'Вы' : 'Airi'}</span>
          <span className="text-slate-700">·</span>
          <span className="normal-case tracking-normal">{time(message.created_at)}</span>
        </div>

        {thinking ? (
          <div className="flex items-center gap-1 py-1" aria-label="Airi печатает">
            <span className="airi-dot h-1.5 w-1.5 rounded-full bg-slate-400" />
            <span className="airi-dot h-1.5 w-1.5 rounded-full bg-slate-400 [animation-delay:150ms]" />
            <span className="airi-dot h-1.5 w-1.5 rounded-full bg-slate-400 [animation-delay:300ms]" />
          </div>
        ) : (
          <p className="whitespace-pre-wrap break-words">{message.content}</p>
        )}

        {message.status === 'failed' && (
          <p className="mt-2 text-[11px] text-rose-400/80">
            Ответ не завершён — попробуйте ещё раз
          </p>
        )}
      </div>
    </div>
  )
}
