import { useCallback, useEffect, useRef, useState } from 'react'

import { api } from '../../api/client'
import { useChatStore } from '../../stores/useChatStore'
import type { MicrophonePermission } from '../types'

import {
  AudioCapture,
  type RecordingResult,
} from '../audio/audioCapture'

export type VoiceInputController = ReturnType<typeof useVoiceInput>

export function useVoiceInput() {
  const captureRef = useRef<AudioCapture | null>(null)
  const [recordingMs, setRecordingMs] = useState(0)
  const [handsFreeEnabled, setHandsFreeEnabled] = useState(false)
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
    capture.onLimit = () => {
      void stop()
    }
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

  const processRecording = useCallback(
    async (recording: RecordingResult): Promise<void> => {
      setRecordingMs(0)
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
        setVoiceError(
          error instanceof Error
            ? error.message
            : 'Ошибка распознавания речи.',
        )
        setVoiceState('error')
      }
    },
    [send, setRecognizedText, setVoiceError, setVoiceState],
  )

const stop = useCallback(async (): Promise<void> => {
    const capture = captureRef.current
    if (!capture) return

    captureRef.current = null

    const recording = capture.stop()
    if (!recording) return

    await processRecording(recording)
  }, [processRecording])

  const cancel = useCallback(() => {
    captureRef.current?.cancel()
    captureRef.current = null
    setRecordingMs(0)
    setVoiceState('idle')
    setHandsFreeEnabled(false)
  }, [setVoiceState])

  const startHandsFreeCapture = useCallback(
    async (duringPlayback = false): Promise<void> => {
      if (captureRef.current) return

      const capture = new AudioCapture()

      capture.onSpeechStart = () => {
        const store = useChatStore.getState()

        if (store.voiceState === 'speaking') {
          store.interrupt()
        }

        setVoiceState('recording')
      }

      capture.onSpeechEnd = (recording) => {
        if (captureRef.current === capture) {
          captureRef.current = null
        }

        void processRecording(recording)
      }

      captureRef.current = capture

      try {
        await capture.start(
          selectedDevice || undefined,
          0,
          { detectSpeech: true },
        )

        setPermission('granted')

        if (!duringPlayback) {
          setVoiceState('recording')
        }
      } catch (error) {
        if (captureRef.current === capture) {
          captureRef.current = null
        }

        capture.cancel()
        setHandsFreeEnabled(false)

        const message =
          error instanceof Error
            ? error.message
            : 'Не удалось включить микрофон.'

        setVoiceError(message)
        setVoiceState('error')
      }
    },
    [
      processRecording,
      selectedDevice,
      setVoiceError,
      setVoiceState,
    ],
  )

  const startHandsFree = useCallback(async () => {
    if (captureRef.current || handsFreeEnabled) return

    if (['transcribing', 'processing', 'speaking'].includes(voiceState)) {
      return
    }

    setVoiceError(null)
    setRecognizedText(null)
    setVoiceState('idle')
    setHandsFreeEnabled(true)

    await startHandsFreeCapture()
  }, [
    handsFreeEnabled,
    startHandsFreeCapture,
    setRecognizedText,
    setVoiceError,
    setVoiceState,
    voiceState,
  ])

  useEffect(() => {
    if (!handsFreeEnabled) return

    if (voiceState === 'error') {
      setHandsFreeEnabled(false)
      return
    }

    if (voiceState === 'idle') {
      void startHandsFreeCapture()
      return
    }

    if (voiceState === 'speaking') {
      void startHandsFreeCapture(true)
    }
  }, [handsFreeEnabled, voiceState, startHandsFreeCapture])

  const stopHandsFree = useCallback(() => {
    setHandsFreeEnabled(false)

    const capture = captureRef.current
    captureRef.current = null

    capture?.cancel()
    setRecordingMs(0)

    if (voiceState === 'recording') {
      setVoiceState('idle')
    }
  }, [setVoiceState, voiceState])

  return {
    start,
    stop,
    startHandsFree,
    stopHandsFree,
    cancel,
    refreshDevices,
    devices,
    selectedDevice,
    setSelectedDevice,
    permission,
    recordingMs,
    recognizedText,
    voiceState,
    handsFreeEnabled,
  }
}
