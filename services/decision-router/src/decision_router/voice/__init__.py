from decision_router.voice.echo_guard import SelfEchoGuard, compute_pcm16_rms
from decision_router.voice.engine import (
    VOICE_PROFILES,
    VoiceSynthesisRequest,
    VoiceSynthesisResponse,
    detect_emotion,
    prepare_speech_segments,
    voice_engine,
)
from decision_router.voice.fallback_audio import FallbackAudioPipeline, fallback_audio_pipeline

__all__ = [
    "VOICE_PROFILES",
    "VoiceSynthesisRequest",
    "VoiceSynthesisResponse",
    "detect_emotion",
    "prepare_speech_segments",
    "voice_engine",
    "SelfEchoGuard",
    "compute_pcm16_rms",
    "FallbackAudioPipeline",
    "fallback_audio_pipeline",
]
