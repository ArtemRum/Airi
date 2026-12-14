"""Ошибки Voice Engine с кодами для REST и WebSocket."""


class VoiceError(Exception):
    code = "VOICE_ERROR"


class STTNotConfiguredError(VoiceError):
    code = "STT_NOT_CONFIGURED"


class STTModelNotFoundError(VoiceError):
    code = "STT_MODEL_NOT_FOUND"


class InvalidAudioFormatError(VoiceError):
    code = "INVALID_AUDIO_FORMAT"


class AudioTooLongError(VoiceError):
    code = "AUDIO_TOO_LONG"


class AudioTooLargeError(VoiceError):
    code = "AUDIO_TOO_LARGE"


class STTFailedError(VoiceError):
    code = "STT_FAILED"


class EmptyTranscriptionError(VoiceError):
    code = "EMPTY_TRANSCRIPTION"


class TTSNotConfiguredError(VoiceError):
    code = "TTS_NOT_CONFIGURED"


class TTSModelNotFoundError(VoiceError):
    code = "TTS_MODEL_NOT_FOUND"


class TTSSynthesisError(VoiceError):
    code = "TTS_SYNTHESIS_FAILED"


class QwenTTSNotConfiguredError(VoiceError):
    code = "QWEN_TTS_NOT_CONFIGURED"


class QwenTTSServiceError(VoiceError):
    code = "QWEN_TTS_FAILED"
