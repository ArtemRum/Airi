import { useCallback, useEffect, useRef, useState } from 'react'

import { api } from '../../api/client'
import { useChatStore } from '../../stores/useChatStore'
import { AudioCapture } from '../audio/audioCapture'
import type { MicrophonePermission } from '../types'

export type VoiceInputController = ReturnType<typeof useVoiceInput>

export function useVoiceInput() {
  const captureRef = useRef<AudioCapture | null>(null)
  const [recordingMs, setRecordingMs] = useState(0)
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([])
  const [selectedDevice, setSelectedDevice] = useState('')
  const [permission, setPermission] = useState<MicrophonePermission>('prompt')

  const voiceState = useChatStore((state) => state.voiceState)
  const voiceStatus = useChatStore((state) => state.voiceStatus)
  const recognizedText = useChatStore((state) => state.recognizedText)
  const setVoiceState = useChatStore((state) => state.setVoiceState)
  const setVoiceError = useChatStore((state) => state.setVoiceError)
  const setRecognizedText = useChatStore((state) => state.setRecognizedText)
  const send = useChatStore((state) => state.send)

  const refreshDevices = useCallback(async () => {
    setDevices(await AudioCapture.listDevices())
  }, [])

  useEffect(() => {
    void refreshDevices()
    if (!navigator.permissions?.query) {
      setPermission('unsupported')
      return
    }
    void navigator.permissions
      .query({ name: 'microphone' as PermissionName })
      .then((status) => {
        setPermission(status.state as MicrophonePermission)
        status.onchange = () => setPermission(status.state as MicrophonePermission)
      })
      .catch(() => setPermission('unsupported'))
  }, [refreshDevices])

  useEffect(() => {
    if (voiceState !== 'recording') return
    const started = Date.now()
    const timer = setInterval(() => setRecordingMs(Date.now() - started), 100)
    return () => clearInterval(timer)
  }, [voiceState])

  useEffect(
    () => () => {
      captureRef.current?.cancel()
      captureRef.current = null
    },
    [],
  )

  const start = useCallback(async () => {
    if (voiceState === 'recording') {
      await stop()
      return
    }
    setVoiceError(null)
    setRecognizedText(null)
    const capture = new AudioCapture()
    capture.onLimit = () => setVoiceState('transcribing')
    captureRef.current = capture
    try {
      await capture.start(
        selectedDevice || undefined,
        voiceStatus?.max_recording_seconds ?? 60,
      )
      setPermission('granted')
      setVoiceState('recording')
    } catch (error) {
      captureRef.current = null
      const message = error instanceof Error ? error.message : 'Не удалось включить микрофон.'
      setVoiceError(message)
      setVoiceState('error')
    }
  }, [selectedDevice, setRecognizedText, setVoiceError, setVoiceState, voiceState, voiceStatus])

  async function stop(): Promise<void> {
    const capture = captureRef.current
    if (!capture) return
    const recording = capture.stop()
    captureRef.current = null
    setRecordingMs(0)
    if (!recording) return

    setVoiceState('transcribing')
    try {
      const response = await api.transcribe(recording.blob)
      const text = response.data.text.trim()
      if (!text) {
        setVoiceError('Речь не распознана. Попробуйте ещё раз.')
        setVoiceState('error')
        return
      }
      setRecognizedText(text)
      setVoiceState('processing')
      send(text, 'voice')
    } catch (error) {
      setVoiceError(error instanceof Error ? error.message : 'Ошибка распознавания речи.')
      setVoiceState('error')
    }
  }

  const cancel = useCallback(() => {
    captureRef.current?.cancel()
    captureRef.current = null
    setRecordingMs(0)
    setVoiceState('idle')
  }, [setVoiceState])

  return {
    start,
    stop,
    cancel,
    refreshDevices,
    devices,
    selectedDevice,
    setSelectedDevice,
    permission,
    recordingMs,
    recognizedText,
    voiceState,
  }
}
