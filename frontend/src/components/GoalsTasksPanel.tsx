import { useState } from 'react'

import { useMemoryStore } from '../stores/useMemoryStore'
import type { MemoryItem } from '../memory/types'

const inputClass =
  'mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-1.5 text-sm text-slate-100'
const secondary =
  'rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-white/5 disabled:opacity-40'
const primary =
  'rounded-lg bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-40'

const TASK_STATE_LABELS: Record<string, string> = {
  pending: 'ожидает',
  active: 'в работе',
  due: 'срок подошёл',
  completed: 'выполнено',
  cancelled: 'отменено',
  expired: 'просрочено',
}

function taskState(item: MemoryItem): string {
  return item.metadata.details.task_state ?? 'pending'
}

function dueValue(item: MemoryItem): string | null {
  return item.metadata.details.due_at ?? item.expires_at ?? null
}

function formatDue(value: string | null): string | null {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('ru-RU', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

function isOverdue(item: MemoryItem): boolean {
  const due = dueValue(item)
  if (!due) return false
  const state = taskState(item)
  if (['completed', 'cancelled', 'expired'].includes(state)) return false
  const time = new Date(due).getTime()
  return !Number.isNaN(time) && time < Date.now()
}

export function GoalsTasksPanel() {
  const store = useMemoryStore()
  const [kind, setKind] = useState<'goal' | 'task'>('task')
  const [title, setTitle] = useState('')
  const [content, setContent] = useState('')
  const [due, setDue] = useState('')

  const goals = store.items.filter(
    (item) => item.kind === 'working' && item.status !== 'superseded',
  )
  const tasks = store.items.filter(
    (item) => item.kind === 'prospective' && item.status !== 'superseded',
  )

  const create = async () => {
    const trimmed = content.trim()
    if (!trimmed) return
    const cleanTitle = title.trim() || null
    let ok: boolean
    if (kind === 'task') {
      const details: Record<string, string> = { task_state: 'pending' }
      if (due) {
        const parsed = new Date(due)
        if (!Number.isNaN(parsed.getTime())) details.due_at = parsed.toISOString()
      }
      ok = await store.create({
        kind: 'prospective',
        content: trimmed,
        title: cleanTitle,
        importance: 0.6,
        metadata: { details },
      })
    } else {
      ok = await store.create({
        kind: 'working',
        content: trimmed,
        title: cleanTitle,
        importance: 0.6,
      })
    }
    if (ok) {
      setTitle('')
      setContent('')
      setDue('')
    }
  }

  const changeTaskState = async (id: string, state: string) => {
    if (await store.setProspectiveState(id, state)) await store.load()
  }

  return (
    <div
      role="region"
      aria-label="Цели и задачи"
      className="min-h-0 flex-1 overflow-y-auto p-4"
    >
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
      <div className="mb-4 rounded-xl border border-white/[0.07] p-3">
        <h3 className="text-[11px] uppercase tracking-widest text-slate-500">
          Новая цель или задача
        </h3>
        <div className="mt-2 grid gap-2 md:grid-cols-3">
          <label className="text-[11px] text-slate-400">
            Тип
            <select
              aria-label="Тип записи"
              value={kind}
              onChange={(event) => setKind(event.target.value as 'goal' | 'task')}
              className={inputClass}
            >
              <option value="task">Задача</option>
              <option value="goal">Цель</option>
            </select>
          </label>
          <label className="text-[11px] text-slate-400 md:col-span-2">
            Заголовок (необязательно)
            <input
              aria-label="Заголовок"
              value={title}
              maxLength={200}
              onChange={(event) => setTitle(event.target.value)}
              className={inputClass}
            />
          </label>
        </div>
        <label className="mt-2 block text-[11px] text-slate-400">
          Описание
          <textarea
            aria-label="Описание цели или задачи"
            value={content}
            rows={2}
            maxLength={8000}
            onChange={(event) => setContent(event.target.value)}
            className={inputClass}
          />
        </label>
        {kind === 'task' && (
          <label className="mt-2 block text-[11px] text-slate-400">
            Срок (необязательно)
            <input
              type="datetime-local"
              aria-label="Срок задачи"
              value={due}
              onChange={(event) => setDue(event.target.value)}
              className={inputClass}
            />
          </label>
        )}
        <button
          type="button"
          className={`mt-3 ${primary}`}
          disabled={store.busy || !content.trim()}
          onClick={() => void create()}
        >
          Добавить
        </button>
      </div>

      {store.loading && (
        <p role="status" className="text-[11px] text-slate-400">
          Загружаем цели и задачи…
        </p>
      )}
      <div className="grid gap-4 md:grid-cols-2">
        <section aria-label="Цели">
          <h3 className="text-[11px] uppercase tracking-widest text-slate-500">
            Цели (рабочая память)
          </h3>
          {!store.loading && goals.length === 0 && (
            <p className="mt-1 text-[11px] text-slate-500">Активных целей нет.</p>
          )}
          {goals.map((item) => (
            <article
              key={item.id}
              className="mt-2 rounded-lg border border-white/[0.07] p-2.5"
            >
              <div className="flex items-center gap-2 text-[10px] text-slate-500">
                <span>{item.status}</span>
                {item.expires_at && <span>до {formatDue(item.expires_at)}</span>}
              </div>
              <p className="mt-1 text-xs text-slate-200">
                {item.title ? (
                  <span className="font-medium">{item.title}: </span>
                ) : null}
                {item.content}
              </p>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {item.status === 'archived' ? (
                  <button
                    type="button"
                    className={secondary}
                    aria-label={`Вернуть цель ${item.title || item.content.slice(0, 30)}`}
                    disabled={store.busy}
                    onClick={() => void store.restore(item.id)}
                  >
                    Вернуть
                  </button>
                ) : (
                  <button
                    type="button"
                    className={secondary}
                    aria-label={`Завершить цель ${item.title || item.content.slice(0, 30)}`}
                    disabled={store.busy}
                    onClick={() => void store.archive(item.id)}
                  >
                    Завершить
                  </button>
                )}
                <button
                  type="button"
                  className={secondary}
                  aria-label={`Удалить цель ${item.title || item.content.slice(0, 30)}`}
                  disabled={store.busy}
                  onClick={() => void store.remove(item.id)}
                >
                  Удалить
                </button>
              </div>
            </article>
          ))}
        </section>

        <section aria-label="Задачи">
          <h3 className="text-[11px] uppercase tracking-widest text-slate-500">
            Задачи
          </h3>
          {!store.loading && tasks.length === 0 && (
            <p className="mt-1 text-[11px] text-slate-500">Задач нет.</p>
          )}
          {tasks.map((item) => {
            const state = taskState(item)
            const dueLabel = formatDue(dueValue(item))
            const overdue = isOverdue(item)
            return (
              <article
                key={item.id}
                className={`mt-2 rounded-lg border p-2.5 ${
                  overdue
                    ? 'border-amber-400/40 bg-amber-400/[0.05]'
                    : 'border-white/[0.07]'
                }`}
              >
                <div className="flex items-center gap-2 text-[10px] text-slate-500">
                  <span>{TASK_STATE_LABELS[state] ?? state}</span>
                  {dueLabel && (
                    <span className={overdue ? 'text-amber-300' : undefined}>
                      срок {dueLabel}
                    </span>
                  )}
                </div>
                <p className="mt-1 text-xs text-slate-200">
                  {item.title ? (
                    <span className="font-medium">{item.title}: </span>
                  ) : null}
                  {item.content}
                </p>
                <div className="mt-2 flex flex-wrap gap-1.5">
                  {state !== 'completed' && (
                    <button
                      type="button"
                      className={secondary}
                      aria-label={`Выполнено: ${item.title || item.content.slice(0, 30)}`}
                      disabled={store.busy}
                      onClick={() => void changeTaskState(item.id, 'completed')}
                    >
                      Выполнено
                    </button>
                  )}
                  {!['completed', 'cancelled'].includes(state) && (
                    <button
                      type="button"
                      className={secondary}
                      aria-label={`Отменить задачу ${item.title || item.content.slice(0, 30)}`}
                      disabled={store.busy}
                      onClick={() => void changeTaskState(item.id, 'cancelled')}
                    >
                      Отменить
                    </button>
                  )}
                  {['completed', 'cancelled', 'expired'].includes(state) && (
                    <button
                      type="button"
                      className={secondary}
                      aria-label={`Вернуть в работу ${item.title || item.content.slice(0, 30)}`}
                      disabled={store.busy}
                      onClick={() => void changeTaskState(item.id, 'pending')}
                    >
                      Вернуть в работу
                    </button>
                  )}
                  <button
                    type="button"
                    className={secondary}
                    aria-label={`Удалить задачу ${item.title || item.content.slice(0, 30)}`}
                    disabled={store.busy}
                    onClick={() => void store.remove(item.id)}
                  >
                    Удалить
                  </button>
                </div>
              </article>
            )
          })}
        </section>
      </div>
    </div>
  )
}
