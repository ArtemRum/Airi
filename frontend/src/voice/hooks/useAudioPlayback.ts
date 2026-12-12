import { useEffect } from 'react'

import { useChatStore } from '../../stores/useChatStore'

/** Связывает очередь воспроизведения со временем жизни компонента. */
export function useAudioPlayback() {
  const audioPlayer = useChatStore((state) => state.audioPlayer)
  const interrupt = useChatStore((state) => state.interrupt)

  useEffect(
    () => () => {
      audioPlayer?.stop()
    },
    [audioPlayer],
  )

  return { stop: interrupt }
}
