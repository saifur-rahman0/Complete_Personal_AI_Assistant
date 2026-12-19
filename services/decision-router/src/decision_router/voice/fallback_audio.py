"""
Offline & Hybrid Fallback Audio Pipeline (Mark-LVIII / Roamies pattern).

Provides an explicit STT -> LLM (HybridModelRouter) -> TTS fallback ladder when
Gemini Live streaming is unavailable, rate-limited, or drops mid-session:
  STT: local faster-whisper / whisper (if installed) -> Gemini audio STT
  TTS: local Piper CLI (if installed) -> Edge TTS (`voice_engine`)
"""

from __future__ import annotations

import asyncio
import base64
import importlib.util
import logging
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from typing import Any, AsyncIterator, Dict, Optional

from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.config import settings
from decision_router.engines import hybrid_model_router
from decision_router.voice.engine import (
    VoiceSynthesisRequest,
    detect_emotion,
    sanitize_text_for_speech,
    voice_engine,
)

logger = logging.getLogger("decision_router.voice.fallback_audio")


def pcm16k_to_wav_bytes(pcm_bytes: bytes) -> bytes:
    """Wraps raw 16 kHz 16-bit mono little-endian PCM into a standard WAV container."""
    sample_rate = 16000
    channels = 1
    bits_per_sample = 16
    byte_rate = sample_rate * channels * (bits_per_sample // 8)
    block_align = channels * (bits_per_sample // 8)
    data_len = len(pcm_bytes)
    header = struct.pack(
        "<4sI4s4sIHHIIHH4sI",
        b"RIFF",
        36 + data_len,
        b"WAVE",
        b"fmt ",
        16,
        1,
        channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
        b"data",
        data_len,
    )
    return header + pcm_bytes


class FallbackAudioPipeline:
    """Probes local/cloud audio backends and runs graceful STT -> TTS fallback."""

    def __init__(self) -> None:
        self._whisper_model: Any = None
        self._whisper_backend: Optional[str] = None

    @staticmethod
    def has_local_whisper() -> Optional[str]:
        if importlib.util.find_spec("faster_whisper") is not None:
            return "faster_whisper"
        if importlib.util.find_spec("whisper") is not None:
            return "whisper"
        return None

    @staticmethod
    def find_piper_binary() -> Optional[str]:
        return shutil.which("piper")

    @staticmethod
    def find_piper_model() -> Optional[str]:
        env_model = (os.getenv("PIPER_MODEL_PATH") or "").strip()
        if env_model and Path(env_model).is_file():
            return env_model
        return None

    def probe_capabilities(self) -> Dict[str, Any]:
        whisper_kind = self.has_local_whisper()
        piper_bin = self.find_piper_binary()
        piper_model = self.find_piper_model()
        piper_ready = bool(piper_bin and piper_model)
        gemini_live_ready = bool(settings.GEMINI_API_KEY) and settings.ONLINE_LLM_PROVIDER != "none"
        edge_tts_ready = importlib.util.find_spec("edge_tts") is not None

        stt_ladder = [
            *([f"local:{whisper_kind}"] if whisper_kind else []),
            *(["cloud:gemini_stt"] if gemini_live_ready else []),
        ]
        tts_ladder = [
            *(["cloud:gemini_live"] if gemini_live_ready else []),
            *(["local:piper"] if piper_ready else []),
            *(["cloud:edge_tts"] if edge_tts_ready else []),
        ]
        return {
            "gemini_live_ready": gemini_live_ready,
            "local_stt": whisper_kind,
            "gemini_stt_ready": gemini_live_ready,
            "local_piper_ready": piper_ready,
            "edge_tts_ready": edge_tts_ready,
            "stt_ladder": stt_ladder,
            "tts_ladder": tts_ladder,
            "voice_live_ladder": hybrid_model_router.get_voice_live_ladder(),
        }

    def transcribe_audio_fallback(
        self,
        *,
        audio_base64: str,
        mime_type: str = "audio/wav",
        language_hint: str = "bangla_mixed",
        prefer_local: bool = False,
    ) -> Dict[str, Any]:
        """Runs local Whisper (if installed & preferred/offline) or Gemini audio STT."""
        if prefer_local or not settings.GEMINI_API_KEY:
            local_res = self._try_local_whisper(audio_base64)
            if local_res is not None:
                return local_res

        if settings.GEMINI_API_KEY and settings.ONLINE_LLM_PROVIDER != "none":
            gem = llm_extractor.transcribe_audio_with_gemini(
                audio_base64=audio_base64,
                mime_type=mime_type,
                language_hint=language_hint,
            )
            if gem is not None:
                return {**gem, "provider": "cloud:gemini_stt"}

        if not prefer_local:
            local_res = self._try_local_whisper(audio_base64)
            if local_res is not None:
                return local_res

        return {"text": "", "language": language_hint, "emotion": "neutral", "provider": "unavailable"}

    def _try_local_whisper(self, audio_base64: str) -> Optional[Dict[str, Any]]:
        backend = self.has_local_whisper()
        if not backend:
            return None
        try:
            raw_audio = base64.b64decode(audio_base64)
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                tf.write(raw_audio)
                tmp_path = tf.name
            try:
                if backend == "faster_whisper":
                    from faster_whisper import WhisperModel  # type: ignore[import-not-found]

                    if self._whisper_model is None or self._whisper_backend != "faster_whisper":
                        model_size = os.getenv("WHISPER_MODEL_SIZE", "base")
                        self._whisper_model = WhisperModel(model_size, device="cpu", compute_type="int8")
                        self._whisper_backend = "faster_whisper"
                    segments, info = self._whisper_model.transcribe(tmp_path)
                    text = " ".join(seg.text.strip() for seg in segments).strip()
                    lang = getattr(info, "language", "mixed") or "mixed"
                    return {"text": text, "language": lang, "emotion": "neutral", "provider": "local:faster_whisper"}

                if backend == "whisper":
                    import whisper  # type: ignore[import-not-found]

                    if self._whisper_model is None or self._whisper_backend != "whisper":
                        model_size = os.getenv("WHISPER_MODEL_SIZE", "base")
                        self._whisper_model = whisper.load_model(model_size)
                        self._whisper_backend = "whisper"
                    out = self._whisper_model.transcribe(tmp_path)
                    return {
                        "text": str(out.get("text") or "").strip(),
                        "language": str(out.get("language") or "mixed"),
                        "emotion": "neutral",
                        "provider": "local:whisper",
                    }
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass
        except Exception as e:
            logger.debug("Local Whisper fallback unavailable: %s", e)
        return None

    async def synthesize_piper_wav(self, text: str, *, speed: float = 1.0) -> Optional[bytes]:
        """Synthesizes offline WAV speech via Piper CLI if both binary and model are configured."""
        piper_bin = self.find_piper_binary()
        piper_model = self.find_piper_model()
        if not piper_bin or not piper_model:
            return None
        spoken = sanitize_text_for_speech(text)
        if not spoken:
            return None

        def _run_piper() -> Optional[bytes]:
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tf:
                out_path = tf.name
            try:
                length_scale = round(max(0.5, min(2.0, 1.0 / max(0.5, speed))), 2)
                proc = subprocess.run(
                    [piper_bin, "--model", piper_model, "--length_scale", str(length_scale), "--output_file", out_path],
                    input=spoken.encode("utf-8"),
                    capture_output=True,
                    timeout=15.0,
                    shell=False,
                )
                if proc.returncode == 0 and Path(out_path).is_file():
                    data = Path(out_path).read_bytes()
                    return data if len(data) > 44 else None
            except Exception as e:
                logger.debug("Piper TTS failed: %s", e)
            finally:
                try:
                    os.unlink(out_path)
                except OSError:
                    pass
            return None

        return await asyncio.to_thread(_run_piper)

    async def synthesize_tts_fallback_stream(
        self,
        req: VoiceSynthesisRequest,
        *,
        prefer_local: bool = False,
    ) -> AsyncIterator[Dict[str, Any]]:
        """Yields streaming audio chunks from local Piper (if ready) or Edge TTS."""
        if prefer_local or not req.use_live_voice:
            wav = await self.synthesize_piper_wav(req.text, speed=req.speed)
            if wav:
                emotion = detect_emotion(req.text, user_prompt=req.user_prompt)
                yield {"type": "meta", "emotion": emotion, "voice_id": "local:piper", "total_segments": 1}
                yield {
                    "type": "audio_chunk",
                    "index": 0,
                    "text": sanitize_text_for_speech(req.text),
                    "voice_used": "local:piper",
                    "pause_after_ms": 0,
                    "audio_base64": base64.b64encode(wav).decode("ascii"),
                }
                return

        async for item in voice_engine.synthesize_stream(req):
            yield item


fallback_audio_pipeline = FallbackAudioPipeline()
