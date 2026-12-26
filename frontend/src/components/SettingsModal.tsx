import { useEffect, useState } from 'react'
import type { ReactNode } from 'react'

import { api } from '../api/client'
import { Icon } from './Icon'
import type { VoiceInputController } from '../voice/hooks/useVoiceInput'
import type {
  TTSProviderId,
  VoiceMetrics,
  VoiceProfileOption,
  VoiceProviderOption,
} from '../voice/types'
import { useChatStore } from '../stores/useChatStore'
import { useSetupStore } from '../stores/useSetupStore'
import { PersonaSettings } from './PersonaSettings'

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

export function SettingsModal({ input }: { input: VoiceInputController }) {
  const open = useChatStore((state) => state.settingsOpen)
  const setOpen = useChatStore((state) => state.setSettingsOpen)
  const profile = useChatStore((state) => state.profile)
  const saveProfile = useChatStore((state) => state.saveProfile)
  const voiceStatus = useChatStore((state) => state.voiceStatus)
  const selectTtsProvider = useChatStore((state) => state.selectTtsProvider)
  const refreshVoiceStatus = useChatStore((state) => state.refreshVoiceStatus)
  const voiceSettings = useChatStore((state) => state.voiceSettings)
  const setVoiceSettings = useChatStore((state) => state.setVoiceSettings)
  const responseMode = useChatStore((state) => state.responseMode)
  const setResponseMode = useChatStore((state) => state.setResponseMode)
  const setupStatus = useSetupStore((state) => state.status)
  const openSetupWizard = useSetupStore((state) => state.openWizard)

  const [tab, setTab] = useState<'main' | 'persona'>('main')
  const [name, setName] = useState('')
  const [persona, setPersona] = useState('')
  const [preferences, setPreferences] = useState('')
  const [voice, setVoice] = useState('')
  const [busy, setBusy] = useState(false)
  const [previewing, setPreviewing] = useState(false)
  const [voiceProfiles, setVoiceProfiles] = useState<VoiceProfileOption[]>([])
  const [profilesError, setProfilesError] = useState<string | null>(null)
  const [newVoiceName, setNewVoiceName] = useState('Новый голос Айри')
  const [referenceText, setReferenceText] = useState(
    'Привет! Меня зовут Айри. Я рада познакомиться. Сегодня мы проверяем мой голос, чтобы он оставался узнаваемым в каждом разговоре.',
  )
  const [designSample, setDesignSample] = useState<Blob | null>(null)
  const [designingVoice, setDesigningVoice] = useState(false)
  const [savingVoiceProfile, setSavingVoiceProfile] = useState(false)
  const [voiceCreationError, setVoiceCreationError] = useState<string | null>(null)
  const [voiceCreationNotice, setVoiceCreationNotice] = useState<string | null>(null)
  const [providerBusy, setProviderBusy] = useState(false)
  const [providerError, setProviderError] = useState<string | null>(null)
  const [speechMetrics, setSpeechMetrics] = useState<VoiceMetrics | null>(null)
  const activeProvider = voiceStatus?.tts.provider ?? null
  const isQwen = activeProvider === 'qwen3_tts'
  const canDesignVoice = isQwen && voiceStatus?.tts.available === true
  const providerOptions: VoiceProviderOption[] = voiceStatus?.tts_providers ?? (
    activeProvider
      ? [{
          id: activeProvider as TTSProviderId,
          name: activeProvider === 'piper' ? 'Piper (женский голос)' : 'Qwen3-TTS',
          available: voiceStatus?.tts.available === true,
          detail: null,
        }]
      : []
  )

  useEffect(() => {
    if (!open || !profile) return
    setName(profile.name)
    setPersona(profile.persona)
    setPreferences(profile.preferences)
    setVoice(profile.voice_description)
  }, [open, profile])

  useEffect(() => {
    if (!open) return
    let cancelled = false
    void api.voiceProfiles()
      .then((result) => {
        if (cancelled) return
        const availableProfiles = Array.isArray(result.profiles) ? result.profiles : []
        setVoiceProfiles(availableProfiles)
        setProfilesError(result.error ?? null)
        const selectedExists = availableProfiles.some(
          (item) => item.id === voiceSettings.profile_id,
        )
        if (!selectedExists && availableProfiles.length > 0) {
          const fallback =
            availableProfiles.find((item) => item.id === result.default_profile) ?? availableProfiles[0]
          setVoiceSettings({ profile_id: fallback.id })
        }
      })
      .catch((error: unknown) => {
        if (!cancelled) {
          setProfilesError(
            error instanceof Error ? error.message : 'Не удалось загрузить профили голоса.',
          )
        }
      })
    return () => {
      cancelled = true
    }
  }, [open, setVoiceSettings, voiceSettings.profile_id])

  useEffect(() => {
    if (!open) return
    let cancelled = false
    void api
      .voiceMetrics()
      .then((metrics) => {
        if (!cancelled) setSpeechMetrics(metrics)
      })
      .catch(() => {
        if (!cancelled) setSpeechMetrics(null)
      })
    return () => {
      cancelled = true
    }
  }, [open])

  if (!open || !profile) return null

  async function chooseProvider(provider: TTSProviderId) {
    if (provider === activeProvider) return
    setProviderBusy(true)
    setProviderError(null)
    try {
      await selectTtsProvider(provider)
      setVoiceCreationError(null)
      setVoiceCreationNotice(null)
      setDesignSample(null)
    } catch (error) {
      setProviderError(error instanceof Error ? error.message : 'Не удалось переключить TTS.')
      await refreshVoiceStatus().catch(() => undefined)
    } finally {
      setProviderBusy(false)
    }
  }

  async function save() {
    setBusy(true)
    const ok = await saveProfile({
      name,
      persona,
      preferences,
      voice_description: voice,
      onboarding_completed: true,
    })
    setBusy(false)
    if (ok) setOpen(false)
  }

  async function preview() {
    setPreviewing(true)
    try {
      const blob = await api.previewVoice(
        'Привет! Это Airi. Рада тебя слышать.',
        voiceSettings.speed,
        voiceSettings.volume,
        voiceSettings.profile_id,
      )
      const url = URL.createObjectURL(blob)
      const audio = new Audio(url)
      audio.onended = () => URL.revokeObjectURL(url)
      await audio.play()
    } finally {
      setPreviewing(false)
    }
  }

  async function generateDesignSample() {
    setDesigningVoice(true)
    setVoiceCreationError(null)
    setVoiceCreationNotice(null)
    setDesignSample(null)
    try {
      const sample = await api.designVoice(referenceText, voice)
      setDesignSample(sample)
      setVoiceCreationNotice('Образец готов. Прослушай его перед сохранением профиля.')
    } catch (error) {
      setVoiceCreationError(error instanceof Error ? error.message : 'Не удалось создать образец голоса.')
    } finally {
      setDesigningVoice(false)
    }
  }

  async function playDesignSample() {
    if (!designSample) return
    const url = URL.createObjectURL(designSample)
    const audio = new Audio(url)
    const release = () => URL.revokeObjectURL(url)
    audio.addEventListener('ended', release, { once: true })
    audio.addEventListener('error', release, { once: true })
    try {
      await audio.play()
    } catch (error) {
      release()
      setVoiceCreationError(
        error instanceof Error ? `Не удалось воспроизвести образец: ${error.message}` : 'Не удалось воспроизвести образец.',
      )
    }
  }

  async function saveNewVoiceProfile() {
    if (!designSample) return
    setSavingVoiceProfile(true)
    setVoiceCreationError(null)
    setVoiceCreationNotice(null)
    try {
      const created = await api.createVoiceProfile({
        name: newVoiceName.trim(),
        description: voice.trim(),
        referenceText: referenceText.trim(),
        referenceWav: designSample,
      })
      setVoiceProfiles((current) => [
        ...current.filter((item) => item.id !== created.id),
        { id: created.id, name: created.name },
      ])
      setVoiceSettings({ profile_id: created.id })
      setDesignSample(null)
      setVoiceCreationNotice(`Голосовой профиль «${created.name}» сохранён и выбран.`)
    } catch (error) {
      setVoiceCreationError(error instanceof Error ? error.message : 'Не удалось сохранить голосовой профиль.')
    } finally {
      setSavingVoiceProfile(false)
    }
  }

  return (
    <div className="fixed inset-0 z-40 flex items-center justify-center bg-black/70 p-4">
      <div className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-white/10 bg-[#12151d] p-5 shadow-2xl">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-100">Настройки Airi</h2>
          <button
            type="button"
            onClick={() => setOpen(false)}
            aria-label="Закрыть настройки"
            className="rounded-lg p-1.5 text-slate-500 hover:bg-white/5 hover:text-slate-200"
          >
            <Icon name="close" />
          </button>
        </div>

        <nav aria-label="Вкладки настроек" className="mt-3 flex gap-1 border-b border-white/[0.06] pb-2">
          <button
            type="button"
            onClick={() => setTab('main')}
            aria-pressed={tab === 'main'}
            className={`rounded-lg px-3 py-1 text-[11px] ${
              tab === 'main' ? 'bg-indigo-500/20 text-indigo-100' : 'text-slate-400 hover:bg-white/5'
            }`}
          >
            Основное
          </button>
          <button
            type="button"
            onClick={() => setTab('persona')}
            aria-pressed={tab === 'persona'}
            className={`rounded-lg px-3 py-1 text-[11px] ${
              tab === 'persona'
                ? 'bg-indigo-500/20 text-indigo-100'
                : 'text-slate-400 hover:bg-white/5'
            }`}
          >
            Личность
          </button>
        </nav>

        {tab === 'main' ? (
        <div className="mt-4 space-y-3">
          <Section title="Знакомство с Airi">
            <p className="text-[11px] leading-relaxed text-slate-500">
              Короткий опрос поможет объяснить Airi, какой компаньон тебе нужен, и получить
              согласованную конфигурацию без ручной настройки параметров.
            </p>
            {setupStatus ? (
              <p className="text-[10px] text-slate-500">
                Статус:{' '}
                {setupStatus.status === 'completed'
                  ? 'настроено'
                  : setupStatus.status === 'skipped'
                    ? 'пропущено'
                    : setupStatus.status === 'in_progress'
                      ? 'есть черновик'
                      : 'не начиналось'}
                {setupStatus.has_draft ? ' · сохранён черновик' : ''}
              </p>
            ) : null}
            <button
              type="button"
              onClick={() => {
                setOpen(false)
                void openSetupWizard('rerun')
              }}
              className="rounded-lg bg-indigo-500 px-3 py-1.5 text-[11px] font-medium text-white hover:bg-indigo-400"
            >
              Настроить Airi заново
            </button>
          </Section>

          <Section title="Профиль Айри">
            <label className="block text-xs text-slate-400">
              Имя
              <input
                value={name}
                onChange={(event) => setName(event.target.value)}
                maxLength={60}
                className="mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-1.5 text-sm text-slate-100"
              />
            </label>
            <label className="block text-xs text-slate-400">
              Описание характера
              <textarea
                value={persona}
                onChange={(event) => setPersona(event.target.value)}
                rows={5}
                maxLength={4000}
                className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-2 text-xs leading-relaxed text-slate-100"
              />
            </label>
            <label className="block text-xs text-slate-400">
              Предпочтения общения
              <textarea
                value={preferences}
                onChange={(event) => setPreferences(event.target.value)}
                rows={2}
                maxLength={2000}
                className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-2 text-xs text-slate-100"
              />
            </label>
            <button
              type="button"
              onClick={() => void saveProfile({ onboarding_completed: false }).then(() => setOpen(false))}
              className="rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-white/5"
            >
              Пройти настройку заново
            </button>
          </Section>

          <Section title="Голос">
            <label className="block text-xs text-slate-400">
              Движок TTS
              <select
                aria-label="Движок TTS"
                value={activeProvider ?? ''}
                onChange={(event) => void chooseProvider(event.target.value as TTSProviderId)}
                disabled={providerBusy || providerOptions.length === 0}
                className="mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-1.5 text-sm text-slate-100 disabled:opacity-50"
              >
                {providerOptions.map((item) => (
                  <option key={item.id} value={item.id} disabled={!item.available}>
                    {item.name}{item.available ? '' : ' (недоступен)'}
                  </option>
                ))}
              </select>
              {providerError && (
                <span role="alert" className="mt-1 block text-[10px] text-rose-300">{providerError}</span>
              )}
            </label>
            {!isQwen && activeProvider === 'piper' && (
              <p className="text-[11px] leading-relaxed text-slate-500">
                Piper использует фиксированный женский голос (ru_RU-irina-medium). Выбор характера
                звучания и профилей доступен только для Qwen3-TTS.
              </p>
            )}
            {isQwen ? (
            <>
            <label className="block text-xs text-slate-400">
              Описание голоса для VoiceDesign
              <textarea
                value={voice}
                onChange={(event) => {
                  setVoice(event.target.value)
                  setDesignSample(null)
                  setVoiceCreationNotice(null)
                }}
                rows={3}
                maxLength={2000}
                className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-2 text-xs leading-relaxed text-slate-100"
              />
            </label>
            <div className="rounded-lg border border-indigo-400/15 bg-indigo-400/[0.04] p-3">
              <div className="mb-2 text-xs font-medium text-slate-200">Создать пользовательский голос</div>
              <p className="mb-3 text-[11px] leading-relaxed text-slate-500">
                Сначала сгенерируй эталон VoiceDesign и прослушай его. Только после подтверждения
                он будет преобразован в постоянный Base-профиль.
              </p>
              <label className="block text-xs text-slate-400">
                Название нового голоса
                <input
                  value={newVoiceName}
                  onChange={(event) => setNewVoiceName(event.target.value)}
                  maxLength={80}
                  className="mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-1.5 text-sm text-slate-100"
                  placeholder="Например, Айри — мягкий голос"
                />
              </label>
              <label className="mt-2 block text-xs text-slate-400">
                Текст эталонной фразы
                <textarea
                  value={referenceText}
                  onChange={(event) => {
                    setReferenceText(event.target.value)
                    setDesignSample(null)
                    setVoiceCreationNotice(null)
                  }}
                  rows={3}
                  maxLength={500}
                  className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-2 text-xs leading-relaxed text-slate-100"
                />
              </label>
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={() => void generateDesignSample()}
                  disabled={!canDesignVoice || !voice.trim() || referenceText.trim().length < 1 || designingVoice || savingVoiceProfile}
                  className="rounded-lg bg-indigo-500 px-3 py-2 text-[11px] font-medium text-white hover:bg-indigo-400 disabled:opacity-40"
                >
                  {designingVoice ? 'Генерируем эталон…' : 'Сгенерировать образец'}
                </button>
                <button
                  type="button"
                  onClick={() => void playDesignSample()}
                  disabled={!designSample || designingVoice || savingVoiceProfile}
                  className="rounded-lg border border-white/10 px-3 py-2 text-[11px] text-slate-300 hover:bg-white/5 disabled:opacity-40"
                >
                  Прослушать образец
                </button>
                <button
                  type="button"
                  onClick={() => void saveNewVoiceProfile()}
                  disabled={!designSample || !newVoiceName.trim() || voice.trim().length < 3 || savingVoiceProfile || designingVoice}
                  className="rounded-lg border border-emerald-400/20 bg-emerald-400/10 px-3 py-2 text-[11px] text-emerald-200 hover:bg-emerald-400/15 disabled:opacity-40"
                >
                  {savingVoiceProfile ? 'Сохраняем профиль…' : 'Сохранить этот голос'}
                </button>
              </div>
              {designSample && (
                <div className="mt-2 text-[10px] text-emerald-300">Эталон готов и ожидает подтверждения.</div>
              )}
              {voiceCreationNotice && (
                <div role="status" className="mt-2 text-[10px] text-emerald-300">{voiceCreationNotice}</div>
              )}
              {voiceCreationError && (
                <div role="alert" className="mt-2 whitespace-pre-wrap text-[10px] text-rose-300">{voiceCreationError}</div>
              )}
              {!canDesignVoice && (
                <div className="mt-2 text-[10px] text-amber-300">
                  Создание профилей доступно при выбранном Qwen3-TTS runtime.
                </div>
              )}
            </div>
            <label className="block text-xs text-slate-400">
              Активный голосовой профиль
              <select
                value={voiceSettings.profile_id}
                onChange={(event) => setVoiceSettings({ profile_id: event.target.value })}
                disabled={voiceProfiles.length === 0}
                className="mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-1.5 text-sm text-slate-100 disabled:opacity-50"
              >
                {voiceProfiles.map((item) => (
                  <option key={item.id} value={item.id}>{item.name} ({item.id})</option>
                ))}
              </select>
              {profilesError ? (
                <span className="mt-1 block text-[10px] text-amber-300">{profilesError}</span>
              ) : voiceProfiles.length === 0 ? (
                <span className="mt-1 block text-[10px] text-slate-500">Голосовые профили пока недоступны.</span>
              ) : null}
            </label>
            <p className="text-[11px] leading-relaxed text-slate-500">
              Текущая речь использует выбранный закреплённый профиль Base. Для каждого профиля
              отдельно создаются и хранятся речевые заполнители.
            </p>
            <p className="text-[11px] leading-relaxed text-slate-500">
              Это описание понадобится,
              когда будешь создавать и прослушивать новый эталон VoiceDesign; само по себе оно не
              меняет уже сохранённый голос.
            </p>
            </>
            ) : null}
            <div className="text-[11px] text-slate-500">
              Движок: <span className="text-slate-300">{voiceStatus?.tts.provider ?? 'неизвестен'}</span>
              {' · '}модель: <span className="text-slate-300">{voiceStatus?.tts.model ?? 'не загружена'}</span>
            </div>
            {speechMetrics?.counters && (
              <div className="text-[11px] text-slate-500">
                Ответов: {speechMetrics.counters.responses ?? 0}
                {' · '}вставок: {speechMetrics.counters.fillers_played ?? 0}
                {' · '}пропусков вставок: {speechMetrics.counters.fillers_skipped ?? 0}
              </div>
            )}
            <label className="flex items-center gap-2 text-xs text-slate-400">
              <span className="w-20">Скорость (Base)</span>
              <input
                type="range"
                min={0.5}
                max={2}
                step={0.1}
                value={voiceSettings.speed}
                disabled
                onChange={(event) => setVoiceSettings({ speed: Number(event.target.value) })}
                className="flex-1 accent-indigo-400"
              />
              <span className="w-10 text-right tabular-nums">фикс.</span>
            </label>
            <p className="text-[10px] text-slate-600">
              Текущая GGUF-обвязка Base пока не предоставляет управление скоростью.
            </p>
            <label className="flex items-center gap-2 text-xs text-slate-400">
              <span className="w-20">Громкость</span>
              <input
                type="range"
                min={0}
                max={1.5}
                step={0.1}
                value={voiceSettings.volume}
                onChange={(event) => setVoiceSettings({ volume: Number(event.target.value) })}
                className="flex-1 accent-indigo-400"
              />
              <span className="w-10 text-right tabular-nums">{voiceSettings.volume.toFixed(1)}</span>
            </label>
            <button
              type="button"
              onClick={() => void preview()}
              disabled={!voiceStatus?.tts.available || previewing}
              className="rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-white/5 disabled:opacity-40"
            >
              {previewing ? 'Озвучиваем…' : 'Прослушать тестовую фразу'}
            </button>
          </Section>

          <Section title="Аудио">
            <label className="block text-xs text-slate-400">
              Микрофон
              <select
                value={input.selectedDevice}
                onChange={(event) => input.setSelectedDevice(event.target.value)}
                className="mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-2.5 py-1.5 text-sm text-slate-100"
              >
                <option value="">По умолчанию</option>
                {input.devices.map((device, index) => (
                  <option key={device.deviceId || index} value={device.deviceId}>
                    {device.label || `Устройство ${index + 1}`}
                  </option>
                ))}
              </select>
            </label>
            <div className="flex flex-wrap items-center gap-2 text-[11px]">
              <span className={voiceStatus?.stt.available ? 'text-emerald-300' : 'text-amber-300'}>
                STT {voiceStatus?.stt.available ? 'готов' : 'недоступен'}
              </span>
              <span className={voiceStatus?.tts.available ? 'text-emerald-300' : 'text-amber-300'}>
                TTS {voiceStatus?.tts.available ? 'готов' : 'недоступен'}
              </span>
              <span className="text-slate-500">разрешение: {input.permission}</span>
            </div>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => setResponseMode('text')}
                aria-pressed={responseMode === 'text'}
                className={`rounded-lg px-2.5 py-1.5 text-[11px] ${
                  responseMode === 'text' ? 'bg-indigo-500/20 text-indigo-100' : 'border border-white/10 text-slate-400'
                }`}
              >
                Текстовый ответ
              </button>
              <button
                type="button"
                onClick={() => setResponseMode('voice')}
                disabled={!voiceStatus?.tts.available}
                aria-pressed={responseMode === 'voice'}
                className={`rounded-lg px-2.5 py-1.5 text-[11px] disabled:opacity-40 ${
                  responseMode === 'voice' ? 'bg-indigo-500/20 text-indigo-100' : 'border border-white/10 text-slate-400'
                }`}
              >
                Голосовой ответ
              </button>
              <button
                type="button"
                onClick={() => void (input.handsFreeEnabled ? input.stopHandsFree() : input.startHandsFree())}
                className="rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-white/5"
              >
                Hands-free: {input.handsFreeEnabled ? 'вкл' : 'выкл'}
              </button>
            </div>
          </Section>

          <Section title="Приложение">
            <p className="text-[11px] leading-relaxed text-slate-500">
              История разговоров и профиль хранятся локально в SQLite. Модели Ollama, STT и TTS
              запускаются на этом компьютере; внешние сервисы не используются.
            </p>
          </Section>
        </div>
        ) : (
          <PersonaSettings />
        )}

        {tab === 'main' ? (
        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => setOpen(false)}
            className="rounded-lg px-3 py-2 text-xs text-slate-400 hover:text-slate-200"
          >
            Отмена
          </button>
          <button
            type="button"
            onClick={() => void save()}
            disabled={busy || !name.trim() || !persona.trim() || !voice.trim()}
            className="rounded-lg bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-40"
          >
            {busy ? 'Сохраняем…' : 'Сохранить'}
          </button>
        </div>
        ) : null}
      </div>
    </div>
  )
}
