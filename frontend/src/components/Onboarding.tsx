import { useState } from 'react'

import { api } from '../api/client'
import {
  DEFAULT_PERSONA,
  DEFAULT_VOICE_DESCRIPTION,
  useChatStore,
} from '../stores/useChatStore'

const presets = [
  {
    label: 'Airi (по умолчанию)',
    persona: DEFAULT_PERSONA,
    voice: DEFAULT_VOICE_DESCRIPTION,
  },
  {
    label: 'Спокойная аналитик',
    persona:
      'Ты — спокойный и внимательный ИИ-компаньон. Отвечай точно, структурированно и без лишних эмоций. ' +
      'Различай факты и предположения, признавай неопределённость.',
    voice: 'Спокойный чистый женский голос, умеренный темп, ровная интонация.',
  },
  {
    label: 'Игривая подруга',
    persona:
      'Ты — лёгкая на подъём и дружелюбная ИИ-подруга. Шути уместно, поддерживай собеседника, ' +
      'но оставайся честной и не выдумывай факты.',
    voice: 'Лёгкий задорный женский голос, живая интонация, тёплая манера речи.',
  },
]

export function Onboarding() {
  const profile = useChatStore((state) => state.profile)
  const saveProfile = useChatStore((state) => state.saveProfile)
  const voiceStatus = useChatStore((state) => state.voiceStatus)
  const [name, setName] = useState(profile?.name ?? 'Airi')
  const [persona, setPersona] = useState(profile?.persona ?? DEFAULT_PERSONA)
  const [preferences, setPreferences] = useState(profile?.preferences ?? '')
  const [voice, setVoice] = useState(profile?.voice_description ?? DEFAULT_VOICE_DESCRIPTION)
  const [busy, setBusy] = useState(false)
  const [playing, setPlaying] = useState(false)

  if (!profile || profile.onboarding_completed) return null

  async function save(patch: {
    name: string
    persona: string
    preferences: string
    voice_description: string
  }) {
    setBusy(true)
    await saveProfile({ ...patch, onboarding_completed: true })
    setBusy(false)
  }

  const current = { name, persona, preferences, voice_description: voice }
  const defaults = {
    name: 'Airi',
    persona: DEFAULT_PERSONA,
    preferences: '',
    voice_description: DEFAULT_VOICE_DESCRIPTION,
  }

  async function preview() {
    if (!voiceStatus?.tts.available) return
    setPlaying(true)
    try {
      const blob = await api.previewVoice('Привет! Это Airi. Рада тебя слышать.')
      const url = URL.createObjectURL(blob)
      const audio = new Audio(url)
      audio.onended = () => URL.revokeObjectURL(url)
      await audio.play()
    } finally {
      setPlaying(false)
    }
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4">
      <div className="max-h-[92vh] w-full max-w-2xl overflow-y-auto rounded-2xl border border-white/10 bg-[#12151d] p-6 shadow-2xl">
        <h2 className="text-lg font-semibold text-slate-100">Знакомство с Airi</h2>
        <p className="mt-1 text-xs leading-relaxed text-slate-500">
          Настройте характер и голос. Это можно будет изменить позже в настройках.
        </p>

        <div className="mt-4 space-y-3">
          <label className="block text-xs text-slate-400">
            Имя компаньона
            <input
              value={name}
              onChange={(event) => setName(event.target.value)}
              maxLength={60}
              className="mt-1 w-full rounded-lg border border-white/10 bg-[#0b0d12] px-3 py-2 text-sm text-slate-100"
            />
          </label>

          <div className="text-xs text-slate-400">Готовые варианты характера</div>
          <div className="flex flex-wrap gap-2">
            {presets.map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={() => {
                  setPersona(preset.persona)
                  setVoice(preset.voice)
                }}
                className="rounded-lg border border-white/10 px-2.5 py-1.5 text-[11px] text-slate-300 hover:bg-white/5"
              >
                {preset.label}
              </button>
            ))}
          </div>

          <label className="block text-xs text-slate-400">
            Описание характера
            <textarea
              value={persona}
              onChange={(event) => setPersona(event.target.value)}
              rows={6}
              maxLength={4000}
              className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-3 py-2 text-sm leading-relaxed text-slate-100"
            />
          </label>

          <label className="block text-xs text-slate-400">
            Предпочтения общения
            <textarea
              value={preferences}
              onChange={(event) => setPreferences(event.target.value)}
              rows={2}
              maxLength={2000}
              placeholder="Например: отвечай коротко, используй лёгкий юмор"
              className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-3 py-2 text-sm text-slate-100"
            />
          </label>

          <label className="block text-xs text-slate-400">
            Описание голоса
            <textarea
              value={voice}
              onChange={(event) => setVoice(event.target.value)}
              rows={4}
              maxLength={2000}
              className="mt-1 w-full resize-none rounded-lg border border-white/10 bg-[#0b0d12] px-3 py-2 text-sm text-slate-100"
            />
          </label>
        </div>

        <div className="mt-4 flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => void preview()}
            disabled={!voiceStatus?.tts.available || playing}
            className="rounded-lg border border-white/10 px-3 py-2 text-xs text-slate-300 hover:bg-white/5 disabled:opacity-40"
          >
            {playing ? 'Озвучиваем…' : 'Прослушать фразу'}
          </button>
          {!voiceStatus?.tts.available && (
            <span className="text-[11px] text-amber-300/80">
              TTS недоступен — текстовый режим работает
            </span>
          )}
        </div>

        <div className="mt-6 flex justify-end gap-2">
          <button
            type="button"
            onClick={() => void save(defaults)}
            disabled={busy}
            className="rounded-lg px-3 py-2 text-xs text-slate-400 hover:text-slate-200 disabled:opacity-40"
          >
            Пропустить (по умолчанию)
          </button>
          <button
            type="button"
            onClick={() => void save(current)}
            disabled={busy || !name.trim() || !persona.trim() || !voice.trim()}
            className="rounded-lg bg-indigo-500 px-4 py-2 text-xs font-medium text-white hover:bg-indigo-400 disabled:opacity-40"
          >
            {busy ? 'Сохраняем…' : 'Сохранить и продолжить'}
          </button>
        </div>
      </div>
    </div>
  )
}
