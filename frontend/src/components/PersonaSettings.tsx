import { useEffect, useRef } from 'react'
import type { ReactNode } from 'react'

import {
  buildPreviewExpression,
  DELIVERY_LABELS,
  effectiveTraitMap,
  EMOTION_LABELS,
} from '../persona/preview'
import { TRAIT_FALLBACKS } from '../persona/types'
import type {
  AdaptationConfig,
  AffectConfig,
  AffectState,
  InitiativeConfig,
  InitiativeLevel,
  PersonaSection,
  TraitState,
} from '../persona/types'
import { isPersonaDirty, usePersonaStore } from '../stores/usePersonaStore'
import { Icon } from './Icon'

const SECTIONS: { id: PersonaSection; label: string }[] = [
  { id: 'identity', label: 'Идентичность' },
  { id: 'personality', label: 'Характер' },
  { id: 'affect', label: 'Эмоции' },
  { id: 'initiative', label: 'Инициатива' },
  { id: 'adaptation', label: 'Адаптация' },
  { id: 'preview', label: 'Предпросмотр' },
]

const METRICS: { key: Exclude<keyof AffectState, 'updated_at'>; label: string }[] = [
  { key: 'valence', label: 'Валентность' },
  { key: 'arousal', label: 'Возбуждение' },
  { key: 'engagement', label: 'Вовлечённость' },
  { key: 'tension', label: 'Напряжение' },
  { key: 'energy', label: 'Энергия' },
]

const LEVELS: { value: InitiativeLevel; label: string }[] = [
  { value: 'low', label: 'Низкий' },
  { value: 'balanced', label: 'Умеренный' },
  { value: 'high', label: 'Высокий' },
  { value: 'off', label: 'Выключен' },
]

const ENTITY_LABELS: Record<string, string> = {
  identity: 'Идентичность',
  trait: 'Черта характера',
  traits: 'Черты характера',
  affect_config: 'Настройки эмоций',
  initiative: 'Инициатива',
  adaptation_config: 'Правила адаптации',
  adaptation: 'Адаптация',
  proposal: 'Предложение',
}

const ACTION_LABELS: Record<string, string> = {
  updated: 'обновлено',
  applied: 'применено',
  accepted: 'принято',
  rejected: 'отклонено',
  reset_adjustment: 'сброшено приобретённое',
  restore_baseline: 'восстановлено исходное',
  reset_adjustments: 'сброшены приобретённые изменения',
}

const CATEGORIES: { key: keyof InitiativeConfig['categories']; label: string; hint: string }[] = [
  {
    key: 'conversational',
    label: 'Разговорные',
    hint: 'Как отдельная реплика в диалоге',
  },
  {
    key: 'contextual',
    label: 'По контексту',
    hint: 'По тому, что происходит вокруг',
  },
  { key: 'memory', label: 'По воспоминаниям', hint: 'Связанные с памятью замечания' },
  { key: 'task', label: 'По задачам', hint: 'Напоминания о делах' },
]

const inputClass =
  'mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-1.5 text-sm text-slate-100'
const textareaClass =
  'mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-2 text-xs leading-relaxed text-slate-100'
const secondary =
  'rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-white/5 disabled:opacity-40'
const primary =
  'rounded-lg bg-indigo-500 px-3 py-1.5 text-[11px] font-medium text-white hover:bg-indigo-400 disabled:opacity-40'

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="rounded-xl border border-white/[0.07] bg-white/[0.02] p-3">
      <h3 className="mb-2 text-[11px] font-medium uppercase tracking-widest text-slate-500">
        {title}
      </h3>
      <div className="space-y-2">{children}</div>
    </section>
  )
}

function different(left: unknown, right: unknown): boolean {
  return JSON.stringify(left) !== JSON.stringify(right)
}

function percent(value: number): number {
  if (!Number.isFinite(value)) return 0
  return Math.round(Math.min(1, Math.max(0, value)) * 100)
}

function metricPercent(key: Exclude<keyof AffectState, 'updated_at'>, value: number): number {
  return percent(key === 'valence' ? (value + 1) / 2 : value)
}

function formatSigned(value: number): string {
  const rounded = Math.round(value * 100)
  return `${rounded > 0 ? '+' : ''}${rounded}%`
}

function formatDate(value: string): string {
  if (!value) return '—'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return value
  return date.toLocaleString('ru-RU')
}

function traitMeta(trait: TraitState) {
  return TRAIT_FALLBACKS.find((item) => item.trait === trait.trait)
}

function traitLabel(trait: TraitState): string {
  return trait.label || traitMeta(trait)?.label || trait.trait
}

function traitDescription(trait: TraitState): string {
  return trait.description || traitMeta(trait)?.description || ''
}

function traitEffective(trait: TraitState): number {
  // Effective value всегда пересчитывается из черновика (baseline + learned).
  const value = Number(trait.baseline) + Number(trait.learned_adjustment)
  return Number.isFinite(value) ? Math.min(1, Math.max(0, value)) : 0
}

function Meter({ value, label }: { value: number; label: string }) {
  return (
    <div className="flex items-center gap-2 text-[11px] text-slate-400">
      <span className="w-28 shrink-0">{label}</span>
      <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-white/[0.06]">
        <div className="h-full rounded-full bg-indigo-400/70" style={{ width: `${value}%` }} />
      </div>
      <span className="w-10 text-right tabular-nums text-slate-300">{value}%</span>
    </div>
  )
}

function LinesField({
  label,
  hint,
  value,
  maxLength,
  onChange,
}: {
  label: string
  hint: string
  value: string[]
  maxLength: number
  onChange: (value: string[]) => void
}) {
  return (
    <label className="block text-xs text-slate-400">
      {label}
      <textarea
        aria-label={label}
        value={value.join('\n')}
        onChange={(event) =>
          onChange(
            event.target.value
              .split('\n')
              .map((line) => line.trim())
              .filter(Boolean),
          )
        }
        rows={3}
        maxLength={maxLength}
        className={textareaClass}
      />
      <span className="mt-1 block text-[10px] leading-relaxed text-slate-500">{hint}</span>
    </label>
  )
}

export function PersonaSettings() {
  const store = usePersonaStore()
  const load = usePersonaStore((state) => state.load)
  const loaded = usePersonaStore((state) => state.loaded)
  const requested = useRef(false)

  useEffect(() => {
    if (!loaded && !requested.current) {
      requested.current = true
      void load()
    }
  }, [loaded, load])

  if (!store.config || !store.draft) {
    return (
      <div className="mt-4 space-y-2">
        {store.loading ? <div role="status" className="text-xs text-slate-400">Загружаем настройки личности…</div> : null}
        {store.error ? (
          <div role="alert" className="rounded-lg border border-rose-400/20 bg-rose-400/5 p-3 text-xs text-rose-200">
            <p className="whitespace-pre-wrap">{store.error}</p>
            <button type="button" onClick={() => void load()} className={`mt-2 ${secondary}`}>
              Повторить загрузку
            </button>
          </div>
        ) : null}
      </div>
    )
  }

  const { config, draft } = store
  const dirty = isPersonaDirty(config, draft)
  const identity = draft.identity
  const affectSettings: AffectConfig = draft.affect.config
  const affectCurrent = draft.affect.current
  const initiative: InitiativeConfig = draft.initiative
  const adaptation: AdaptationConfig = draft.adaptation
  const busy = store.busy
  const pending = draft.proposals.filter((item) => item.status === 'pending')
  const identityWarnings = draft.identity_warnings ?? []
  const previewExpression = buildPreviewExpression(
    affectCurrent,
    effectiveTraitMap(draft.traits),
  )
  const previewIntensity = percent(previewExpression.intensity)
  const enabledInitiativeCategories = CATEGORIES.filter(
    (category) => initiative.categories[category.key],
  )

  return (
    <div className="mt-4 space-y-3">
      <div className="flex flex-wrap items-center gap-1 border-b border-white/[0.06] pb-2">
        {SECTIONS.map((item) => (
          <button
            key={item.id}
            type="button"
            onClick={() => store.setSection(item.id)}
            aria-pressed={store.section === item.id}
            className={`rounded-lg px-2 py-1 text-[11px] ${
              store.section === item.id
                ? 'bg-indigo-500/20 text-indigo-100'
                : 'text-slate-400 hover:bg-white/5'
            }`}
          >
            {item.label}
          </button>
        ))}
        {dirty ? (
          <span aria-live="polite" className="ml-auto text-[10px] text-amber-300">
            Несохранённые изменения
          </span>
        ) : null}
      </div>

      {store.notice ? (
        <div role="status" className="rounded-lg border border-emerald-400/15 bg-emerald-400/[0.04] p-2 text-[11px] text-emerald-200">
          {store.notice}
        </div>
      ) : null}
      {store.error ? (
        <div role="alert" className="rounded-lg border border-rose-400/20 bg-rose-400/5 p-2 text-[11px] text-rose-200">
          <span className="whitespace-pre-wrap">{store.error}</span>
          <button type="button" onClick={() => void load()} className={`ml-2 ${secondary}`}>
            Повторить
          </button>
        </div>
      ) : null}

      {store.section === 'identity' ? (
        <Section title="Кто такая Airi">
          <p className="text-[11px] leading-relaxed text-slate-500">
            Airi не меняет эти сведения сама. Здесь можно описать, какой ты её видишь: имя,
            роль, убеждения и границы.
          </p>
          {identityWarnings.length > 0 ? (
            <div role="alert" className="rounded-lg border border-amber-400/20 bg-amber-400/5 p-2 text-[11px] text-amber-200">
              <p>Часть данных не помещается в контекст модели:</p>
              <ul className="mt-1 list-disc pl-4">
                {identityWarnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <label className="block text-xs text-slate-400">
            Имя
            <input
              aria-label="Имя Airi"
              value={identity.name}
              onChange={(event) => store.updateIdentity({ name: event.target.value })}
              maxLength={60}
              className={inputClass}
            />
          </label>
          <label className="block text-xs text-slate-400">
            Самоописание
            <textarea
              aria-label="Самоописание"
              value={identity.self_description}
              onChange={(event) => store.updateIdentity({ self_description: event.target.value })}
              rows={4}
              maxLength={1500}
              className={textareaClass}
            />
          </label>
          <label className="block text-xs text-slate-400">
            Роль
            <input
              aria-label="Роль Airi"
              value={identity.role}
              onChange={(event) => store.updateIdentity({ role: event.target.value })}
              maxLength={200}
              className={inputClass}
            />
          </label>
          <LinesField
            label="Ценности"
            hint="Одно значение на строку."
            value={identity.values}
            maxLength={1500}
            onChange={(values) => store.updateIdentity({ values })}
          />
          <LinesField
            label="Принципы"
            hint="Одно правило на строку."
            value={identity.principles}
            maxLength={1500}
            onChange={(principles) => store.updateIdentity({ principles })}
          />
          <LinesField
            label="Границы"
            hint="Чего Airi не будет делать. Одно правило на строку."
            value={identity.boundaries}
            maxLength={1500}
            onChange={(boundaries) => store.updateIdentity({ boundaries })}
          />
          <LinesField
            label="Особенности"
            hint="Небольшие привычки и штрихи характера. Одно на строку."
            value={identity.quirks}
            maxLength={1500}
            onChange={(quirks) => store.updateIdentity({ quirks })}
          />
          <label className="block text-xs text-slate-400">
            Образ себя
            <textarea
              aria-label="Образ себя"
              value={identity.self_concept}
              onChange={(event) => store.updateIdentity({ self_concept: event.target.value })}
              rows={3}
              maxLength={1500}
              className={textareaClass}
            />
          </label>
          <div className="flex flex-wrap gap-2 pt-1">
            <button
              type="button"
              disabled={
                busy ||
                !different(config.identity, identity) ||
                !identity.name.trim() ||
                !identity.self_description.trim()
              }
              onClick={() => void store.saveIdentity()}
              className={primary}
            >
              {busy ? 'Сохраняем…' : 'Сохранить идентичность'}
            </button>
            <button
              type="button"
              disabled={busy || !dirty}
              onClick={store.discardDraft}
              className={secondary}
            >
              Отменить правки
            </button>
          </div>
        </Section>
      ) : null}

      {store.section === 'personality' ? (
        <Section title="Черты характера">
          <p className="text-[11px] leading-relaxed text-slate-500">
            Заданное значение — то, что выбрал ты. Привычка — то, что Airi подхватила сама за
            разговоры. Сверху видно текущий результат. Изменения вступают в силу только после
            сохранения.
          </p>
          {draft.traits.map((item) => {
            const label = traitLabel(item)
            return (
              <div key={item.trait} className="rounded-lg border border-white/[0.06] bg-[#0b0d12]/40 p-2.5">
                <div className="flex items-baseline justify-between gap-2">
                  <span className="text-xs font-medium text-slate-200">{label}</span>
                  <span className="text-[11px] tabular-nums text-indigo-200">
                    {percent(traitEffective(item))}%
                  </span>
                </div>
                <p className="mt-1 text-[10px] leading-relaxed text-slate-500">
                  {traitDescription(item)}
                </p>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  aria-label={`${label} (базовое значение)`}
                  value={percent(item.baseline)}
                  onChange={(event) =>
                    store.updateTrait(item.trait, { baseline: Number(event.target.value) / 100 })
                  }
                  className="mt-2 w-full accent-indigo-400"
                />
                <div className="mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10px] text-slate-500">
                  <span>Задано: {percent(item.baseline)}%</span>
                  <span>Привычка: {formatSigned(item.learned_adjustment)}</span>
                  <span>Сейчас: {percent(traitEffective(item))}%</span>
                </div>
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <label className="flex items-center gap-1.5 text-[11px] text-slate-400">
                    <input
                      type="checkbox"
                      checked={item.locked}
                      aria-label={`${label}: не менять автоматически`}
                      onChange={(event) =>
                        store.updateTrait(item.trait, { locked: event.target.checked })
                      }
                      className="accent-indigo-400"
                    />
                    Не менять автоматически
                  </label>
                  <button
                    type="button"
                    aria-label={`Сбросить приобретённое: ${label}`}
                    disabled={busy}
                    onClick={() => void store.resetTraitAdjustment(item.trait)}
                    className={secondary}
                  >
                    Сбросить приобретённое
                  </button>
                  <button
                    type="button"
                    aria-label={`Вернуть исходное: ${label}`}
                    disabled={busy}
                    onClick={() => void store.restoreTraitBaseline(item.trait)}
                    className={secondary}
                  >
                    Вернуть исходное
                  </button>
                </div>
              </div>
            )
          })}
          <div className="flex flex-wrap gap-2 pt-1">
            <button
              type="button"
              disabled={busy || !different(config.traits, draft.traits)}
              onClick={() => void store.saveTraits()}
              className={primary}
            >
              {busy ? 'Сохраняем…' : 'Сохранить изменения'}
            </button>
            <button
              type="button"
              disabled={busy || !dirty}
              onClick={store.discardDraft}
              className={secondary}
            >
              Отменить правки
            </button>
          </div>
        </Section>
      ) : null}

      {store.section === 'affect' ? (
        <>
          <Section title="Текущее состояние">
            <p className="text-[11px] leading-relaxed text-slate-500">
              Эти показатели меняются сами в ходе разговора. Их нельзя задать вручную.
            </p>
            {METRICS.map((metric) => (
              <Meter
                key={metric.key}
                label={metric.label}
                value={metricPercent(metric.key, affectCurrent[metric.key])}
              />
            ))}
            <p className="text-[10px] text-slate-500">
              Обновлено: {formatDate(affectCurrent.updated_at)}
            </p>
            <button
              type="button"
              disabled={busy}
              onClick={() => void store.resetAffectState()}
              className={secondary}
            >
              Сбросить состояние к базовому
            </button>
          </Section>
          <Section title="Как меняется состояние">
            <label className="flex items-center gap-2 text-xs text-slate-400">
              <input
                type="checkbox"
                checked={affectSettings.enabled}
                aria-label="Учитывать эмоциональное состояние"
                onChange={(event) => store.updateAffectConfig({ enabled: event.target.checked })}
                className="accent-indigo-400"
              />
              Учитывать эмоциональное состояние
            </label>
            <label className="flex items-center gap-2 text-xs text-slate-400">
              <span className="w-32 shrink-0">Скорость затухания</span>
              <input
                type="range"
                min={0.01}
                max={5}
                step={0.01}
                aria-label="Скорость затухания"
                value={affectSettings.decay_rate}
                onChange={(event) =>
                  store.updateAffectConfig({ decay_rate: Number(event.target.value) })
                }
                className="flex-1 accent-indigo-400"
              />
              <span className="w-10 text-right tabular-nums">{affectSettings.decay_rate.toFixed(2)}</span>
            </label>
            <label className="block text-xs text-slate-400">
              Лимит перехода
              <input
                type="number"
                min={0}
                max={1}
                step={0.01}
                aria-label="Лимит перехода"
                value={affectSettings.transition_limit}
                onChange={(event) =>
                  store.updateAffectConfig({ transition_limit: Number(event.target.value) })
                }
                className={inputClass}
              />
              <span className="mt-1 block text-[10px] text-slate-500">
                Насколько сильно показатель может измениться за один шаг.
              </span>
            </label>
            <label className="block text-xs text-slate-400">
              Минимальное изменение
              <input
                type="number"
                min={0}
                max={0.2}
                step={0.01}
                aria-label="Минимальное изменение"
                value={affectSettings.min_delta}
                onChange={(event) =>
                  store.updateAffectConfig({ min_delta: Number(event.target.value) })
                }
                className={inputClass}
              />
            </label>
            <p className="pt-1 text-[11px] text-slate-400">Базовые значения</p>
            {METRICS.map((metric) => (
              <label key={metric.key} className="flex items-center gap-2 text-xs text-slate-400">
                <span className="w-28 shrink-0">{metric.label}</span>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={1}
                  aria-label={`Базовое значение: ${metric.label}`}
                  value={metricPercent(metric.key, affectSettings.baseline[metric.key])}
                  onChange={(event) => {
                    const raw = Number(event.target.value) / 100
                    const value = metric.key === 'valence' ? raw * 2 - 1 : raw
                    store.updateAffectConfig({
                      baseline: { ...affectSettings.baseline, [metric.key]: value },
                    })
                  }}
                  className="flex-1 accent-indigo-400"
                />
                <span className="w-10 text-right tabular-nums">
                  {metricPercent(metric.key, affectSettings.baseline[metric.key])}%
                </span>
              </label>
            ))}
            <button
              type="button"
              disabled={busy || !different(config.affect.config, affectSettings)}
              onClick={() => void store.saveAffectConfig()}
              className={primary}
            >
              {busy ? 'Сохраняем…' : 'Сохранить настройки эмоций'}
            </button>
          </Section>
        </>
      ) : null}

      {store.section === 'initiative' ? (
        <Section title="Когда Airi заговаривает первой">
          <p className="text-[11px] leading-relaxed text-slate-500">
            Инициатива не меняет содержание ответов — только то, как часто Airi начинает разговор
            сама.
          </p>
          <label className="block text-xs text-slate-400">
            Общий уровень
            <select
              aria-label="Общий уровень инициативы"
              value={initiative.level}
              onChange={(event) =>
                store.updateInitiative({ level: event.target.value as InitiativeLevel })
              }
              className={inputClass}
            >
              {LEVELS.map((level) => (
                <option key={level.value} value={level.value}>
                  {level.label}
                </option>
              ))}
            </select>
          </label>
          <label className="block text-xs text-slate-400">
            Пауза между инициативами, секунд
            <input
              type="number"
              min={0}
              max={86400}
              aria-label="Пауза между инициативами"
              value={initiative.cooldown_seconds}
              onChange={(event) =>
                store.updateInitiative({ cooldown_seconds: Number(event.target.value) })
              }
              className={inputClass}
            />
          </label>
          <label className="block text-xs text-slate-400">
            Не больше раз в час
            <input
              type="number"
              min={1}
              max={50}
              aria-label="Лимит инициатив в час"
              value={initiative.max_per_hour}
              onChange={(event) =>
                store.updateInitiative({ max_per_hour: Number(event.target.value) })
              }
              className={inputClass}
            />
          </label>
          <label className="flex items-center gap-2 text-xs text-slate-400">
            <input
              type="checkbox"
              checked={initiative.paused}
              aria-label="Поставить инициативу на паузу"
              onChange={(event) => store.updateInitiative({ paused: event.target.checked })}
              className="accent-indigo-400"
            />
            Поставить инициативу на паузу
          </label>
          <p className="pt-1 text-[11px] text-slate-400">Разрешённые поводы</p>
          {CATEGORIES.map((category) => (
            <label key={category.key} className="flex items-center gap-2 text-xs text-slate-400">
              <input
                type="checkbox"
                checked={initiative.categories[category.key]}
                aria-label={`Инициатива: ${category.label}`}
                onChange={(event) =>
                  store.updateInitiative({
                    categories: { ...initiative.categories, [category.key]: event.target.checked },
                  })
                }
                className="accent-indigo-400"
              />
              <span>
                {category.label} <span className="text-[10px] text-slate-500">— {category.hint}</span>
              </span>
            </label>
          ))}
          <button
            type="button"
            disabled={busy || !different(config.initiative, initiative)}
            onClick={() => void store.saveInitiative()}
            className={primary}
          >
            {busy ? 'Сохраняем…' : 'Сохранить инициативность'}
          </button>
        </Section>
      ) : null}

      {store.section === 'adaptation' ? (
        <>
          <Section title="Правила адаптации">
            <p className="text-[11px] leading-relaxed text-slate-500">
              В ручном режиме предложения ждут твоего решения. В автоматическом Airi применяет
              только небольшие изменения и только в пределах лимита.
            </p>
            <label className="flex items-center gap-2 text-xs text-slate-400">
              <input
                type="checkbox"
                checked={adaptation.enabled}
                aria-label="Разрешить адаптацию"
                onChange={(event) => store.updateAdaptation({ enabled: event.target.checked })}
                className="accent-indigo-400"
              />
              Разрешить адаптацию
            </label>
            <label className="block text-xs text-slate-400">
              Режим
              <select
                aria-label="Режим адаптации"
                value={adaptation.mode}
                onChange={(event) =>
                  store.updateAdaptation({ mode: event.target.value as AdaptationConfig['mode'] })
                }
                className={inputClass}
              >
                <option value="manual">Только вручную</option>
                <option value="auto_small">Небольшие изменения автоматически</option>
              </select>
            </label>
            <label className="block text-xs text-slate-400">
              Максимум за период
              <input
                type="number"
                min={0.01}
                max={0.5}
                step={0.01}
                aria-label="Максимум изменения за период"
                value={adaptation.max_change_per_period}
                onChange={(event) =>
                  store.updateAdaptation({ max_change_per_period: Number(event.target.value) })
                }
                className={inputClass}
              />
            </label>
            <label className="block text-xs text-slate-400">
              Длина периода, дней
              <input
                type="number"
                min={1}
                max={90}
                aria-label="Длина периода адаптации"
                value={adaptation.period_days}
                onChange={(event) =>
                  store.updateAdaptation({ period_days: Number(event.target.value) })
                }
                className={inputClass}
              />
            </label>
            <button
              type="button"
              disabled={busy || !different(config.adaptation, adaptation)}
              onClick={() => void store.saveAdaptationConfig()}
              className={primary}
            >
              {busy ? 'Сохраняем…' : 'Сохранить правила адаптации'}
            </button>
          </Section>

          <Section title="Предложения">
            {pending.length === 0 ? (
              <p role="status" className="text-[11px] text-slate-500">
                Новых предложений нет.
              </p>
            ) : (
              pending.map((item) => (
                <div key={item.id} className="rounded-lg border border-white/[0.06] p-2.5">
                  <div className="flex flex-wrap items-baseline justify-between gap-2">
                    <span className="text-xs font-medium text-slate-200">
                      {item.trait
                        ? (draft.traits.find((candidate) => candidate.trait === item.trait)?.label ??
                          TRAIT_FALLBACKS.find((preset) => preset.trait === item.trait)?.label ??
                          item.trait)
                        : item.kind}
                    </span>
                    <span className="text-[11px] tabular-nums text-indigo-200">
                      {formatSigned(item.delta)} · уверенность {percent(item.confidence)}%
                    </span>
                  </div>
                  <p className="mt-1 text-[11px] leading-relaxed text-slate-400">{item.reason}</p>
                  <p className="mt-1 text-[10px] text-slate-500">
                    Источники: {item.sources.length > 0 ? item.sources.join(', ') : 'не указаны'}
                  </p>
                  <div className="mt-2 flex gap-2">
                    <button
                      type="button"
                      disabled={busy}
                      aria-label={`Принять предложение ${item.id}`}
                      onClick={() => void store.acceptProposal(item.id)}
                      className={primary}
                    >
                      Принять
                    </button>
                    <button
                      type="button"
                      disabled={busy}
                      aria-label={`Отклонить предложение ${item.id}`}
                      onClick={() => void store.rejectProposal(item.id)}
                      className={secondary}
                    >
                      Отклонить
                    </button>
                  </div>
                </div>
              ))
            )}
          </Section>

          <Section title="История изменений">
            {draft.history.length === 0 ? (
              <p role="status" className="text-[11px] text-slate-500">
                Изменений пока нет.
              </p>
            ) : (
              draft.history.map((item) => (
                <div key={item.id} className="rounded-lg border border-white/[0.06] p-2.5">
                  <div className="flex flex-wrap justify-between gap-2 text-[11px]">
                    <span className="text-slate-300">
                      {ENTITY_LABELS[item.entity] ?? item.entity} ·{' '}
                      {ACTION_LABELS[item.action] ?? item.action}
                    </span>
                    <span className="text-slate-500">{formatDate(item.created_at)}</span>
                  </div>
                  <p className="mt-1 text-[10px] text-slate-500">
                    {item.source || 'источник не указан'}
                    {item.reason ? ` · ${item.reason}` : ''}
                  </p>
                </div>
              ))
            )}
          </Section>

          <button
            type="button"
            disabled={busy}
            onClick={() => void store.resetAllAdjustments()}
            className={secondary}
          >
            {busy ? 'Сбрасываем…' : 'Сбросить все приобретённые изменения'}
          </button>
        </>
      ) : null}

      {store.section === 'preview' ? (
        <Section title="Как Airi видит себя сейчас">
          <p className="text-[11px] leading-relaxed text-slate-500">
            Предпросмотр собран из текущего черновика поверх сохранённых данных. Модель не
            вызывается. Выражение — предварительная оценка: текст текущей реплики, память и
            runtime-состояние не учитываются.
          </p>
          <div className="flex flex-wrap items-center gap-2 rounded-lg border border-white/[0.06] p-2.5">
            <Icon name="sparkle" className="h-4 w-4 text-indigo-300" />
            <span className="text-sm text-slate-100">{identity.name}</span>
            {identity.role ? <span className="text-[11px] text-slate-400">— {identity.role}</span> : null}
            <span
              className={`ml-auto rounded-full px-2 py-0.5 text-[10px] ${
                dirty ? 'bg-amber-400/10 text-amber-200' : 'bg-emerald-400/10 text-emerald-200'
              }`}
            >
              {dirty ? 'Черновик не сохранён' : 'Сохранённые данные'}
            </span>
          </div>
          {identity.self_description ? (
            <div>
              <p className="text-[11px] text-slate-400">Самоописание</p>
              <p className="whitespace-pre-wrap break-words text-[11px] leading-relaxed text-slate-300">
                {identity.self_description}
              </p>
            </div>
          ) : null}
          {identity.self_concept ? (
            <div>
              <p className="text-[11px] text-slate-400">Образ себя</p>
              <p className="whitespace-pre-wrap break-words text-[11px] leading-relaxed text-slate-400">
                {identity.self_concept}
              </p>
            </div>
          ) : null}
          {(
            [
              ['Ценности', identity.values],
              ['Принципы', identity.principles],
              ['Границы', identity.boundaries],
              ['Особенности', identity.quirks],
            ] as [string, string[]][]
          )
            .filter(([, items]) => items.length > 0)
            .map(([label, items]) => (
              <div key={label}>
                <p className="text-[11px] text-slate-400">{label}</p>
                <p className="break-words text-[11px] leading-relaxed text-slate-300">
                  {items.join('; ')}
                </p>
              </div>
            ))}
          {identityWarnings.length > 0 ? (
            <div role="alert" className="rounded-lg border border-amber-400/20 bg-amber-400/5 p-2 text-[11px] text-amber-200">
              <p>Часть данных Identity не поместится в контекст модели:</p>
              <ul className="mt-1 list-disc pl-4">
                {identityWarnings.map((warning) => (
                  <li key={warning}>{warning}</li>
                ))}
              </ul>
            </div>
          ) : null}
          <p className="pt-1 text-[11px] text-slate-400">Актуальные черты (пересчитаны из черновика)</p>
          {draft.traits.map((item) => (
            <Meter key={item.trait} label={traitLabel(item)} value={percent(traitEffective(item))} />
          ))}
          <p className="pt-1 text-[11px] text-slate-400">Эмоциональное состояние</p>
          {METRICS.map((metric) => (
            <Meter
              key={metric.key}
              label={metric.label}
              value={metricPercent(metric.key, affectCurrent[metric.key])}
            />
          ))}
          <div className="flex flex-wrap gap-x-4 gap-y-1 pt-1 text-[11px] text-slate-400">
            <span>
              Инициатива: <span className="text-slate-200">{LEVELS.find((l) => l.value === initiative.level)?.label ?? initiative.level}</span>
            </span>
            <span>{initiative.paused ? 'на паузе' : 'активна'}</span>
            <span>
              Поводы:{' '}
              <span className="text-slate-200">
                {enabledInitiativeCategories.length > 0
                  ? enabledInitiativeCategories.map((category) => category.label).join(', ')
                  : 'выключены'}
              </span>
            </span>
            <span>
              Версия конфигурации:{' '}
              <span className="tabular-nums text-slate-200">
                {config.snapshot.config_version}
              </span>
            </span>
          </div>
          <div className="pt-1 text-[11px] leading-relaxed text-slate-400">
            <p>
              Выражение (предварительно):{' '}
              <span className="text-slate-200">
                {EMOTION_LABELS[previewExpression.emotion] ?? previewExpression.emotion}
              </span>
              {' · '}
              <span className="text-slate-200">
                {DELIVERY_LABELS[previewExpression.delivery] ?? previewExpression.delivery}
              </span>
              {' · интенсивность '}
              <span className="tabular-nums text-slate-200">{previewIntensity}%</span>
            </p>
          </div>
        </Section>
      ) : null}
    </div>
  )
}
