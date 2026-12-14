/** Источник AudioWorkletProcessor: передаёт PCM-блоки в основной поток. */

export const PCM_WORKLET_NAME = 'airi-pcm-capture'

export const pcmWorkletSource = `
class AiriPcmCaptureProcessor extends AudioWorkletProcessor {
  process(inputs) {
    const input = inputs[0]
    if (input && input.length > 0) {
      const channel = input[0]
      if (channel && channel.length > 0) {
        this.port.postMessage(new Float32Array(channel))
      }
    }
    return true
  }
}
registerProcessor('${PCM_WORKLET_NAME}', AiriPcmCaptureProcessor)
`
