import { Icon } from '../../components/Icon'
import { useChatStore } from '../../stores/useChatStore'
import type { VoiceInputController } from '../hooks/useVoiceInput'

export function VoiceSettings({ input }: { input: VoiceInputController }) {
  const status = useChatStore((state) => state.voiceStatus)
  const settings = useChatStore((state) => state.voiceSettings)
  const setSettings = useChatStore((state) => state.setVoiceSettings)
  const responseMode = useChatStore((state) => state.responseMode)
  const setResponseMode = useChatStore((state) => state.setResponseMode)

  return (
    <details className="group rounded-xl border border-white/[0.06] bg-white/[0.02] px-3 py-2 text-xs text-slate-400">
      <summary className="flex cursor-pointer list-none items-center gap-2 text-slate-300">
        <Icon name="settings" className="h-3.5 w-3.5" />
        Голосовые настройки
        <span className="ml-auto text-[10px] text-slate-600">
          {responseMode === 'voice' ? 'голосовой ответ' : 'текстовый ответ'}
        </span>
      </summary>

      <div className="mt-3 space-y-3 pb-1">
        <label className="flex items-center justify-between gap-3">
          <span>Режим ответа</span>
          <select
            value={responseMode}
            onChange={(event) => setResponseMode(event.target.value as 'text' | 'voice')}
            className="rounded-lg border border-white/10 bg-[#151923] px-2 py-1 text-xs text-slate-200"
          >
            <option value="text">Текст</option>
            <option value="voice">Голос</option>
          </select>
        </label>

        <label className="flex flex-col gap-1">
          <span>Микрофон</span>
          <select
            value={input.selectedDevice}
            onChange={(event) => input.setSelectedDevice(event.target.value)}
            className="rounded-lg border border-white/10 bg-[#151923] px-2 py-1 text-xs text-slate-200"
          >
            <option value="">По умолчанию</option>
            {input.devices.map((device, index) => (
              <option key={device.deviceId || index} value={device.deviceId}>
                {device.label || `Устройство ${index + 1}`}
              </option>
            ))}
          </select>
        </label>

        <label className="flex items-center gap-3">
          <span className="w-16">Скорость</span>
          <input
            type="range"
            min={0.5}
            max={2}
            step={0.1}
            value={settings.speed}
            onChange={(event) => setSettings({ speed: Number(event.target.value) })}
            className="flex-1 accent-indigo-400"
          />
          <span className="w-8 text-right tabular-nums">{settings.speed.toFixed(1)}×</span>
        </label>

        <label className="flex items-center gap-3">
          <span className="w-16">Громкость</span>
          <input
            type="range"
            min={0}
            max={1.5}
            step={0.1}
            value={settings.volume}
            onChange={(event) => setSettings({ volume: Number(event.target.value) })}
            className="flex-1 accent-indigo-400"
          />
          <span className="w-8 text-right tabular-nums">{settings.volume.toFixed(1)}</span>
        </label>

        <div className="rounded-lg bg-black/20 px-2 py-2 text-[11px] leading-relaxed text-slate-500">
          Голос TTS: <span className="text-slate-300">{status?.tts.model ?? 'не настроен'}</span>
          <br />
          STT: <span className="text-slate-300">{status?.stt.model ?? 'не настроен'}</span>
          <br />
          Модели устанавливаются вручную и задаются в <code>backend/.env</code> (TTS_MODEL_PATH,
          STT_MODEL_DIR). См. docs/VOICE_ENGINE.md.
        </div>
      </div>
    </details>
  )
}
