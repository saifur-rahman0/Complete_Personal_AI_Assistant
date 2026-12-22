import json
import logging
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query, WebSocket, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from contracts.router.models import RouteRequest
from decision_router.api.routes.route import dispatch_prompt
from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.config import settings
from decision_router.voice.engine import (
    VOICE_PROFILES,
    VoiceProfile,
    VoiceSynthesisRequest,
    VoiceSynthesisResponse,
    voice_engine,
)
from decision_router.voice.fallback_audio import fallback_audio_pipeline
from decision_router.voice.live_relay import relay_live_voice_session, synthesize_live_tts_stream

logger = logging.getLogger("decision_router.api.voice")
router = APIRouter(prefix="/api/v1/router/voice", tags=["voice"])


class TranscribeRequest(BaseModel):
    audio_base64: str = Field(..., min_length=8)
    mime_type: str = Field(default="audio/wav")
    language_hint: str = Field(default="bangla_mixed")


class TranscribeResponse(BaseModel):
    text: str
    language: str = "mixed"
    emotion: str = "neutral"


class ConverseStreamRequest(BaseModel):
    audio_base64: Optional[str] = Field(default=None)
    mime_type: str = Field(default="audio/wav")
    prompt: Optional[str] = Field(default=None)
    device_context: str = Field(default="windows")
    history: List[Dict[str, Any]] = Field(default_factory=list)
    language_mode: str = Field(default="bangla_mixed")
    voice_id: str = Field(default="bd_mix_female")
    speed: float = Field(default=1.0, ge=0.7, le=1.4)
    pitch: int = Field(default=0, ge=-15, le=15)
    volume: float = Field(default=1.0, ge=0.0, le=1.0)
    pause_ms: int = Field(default=320, ge=80, le=1200)
    expressiveness: float = Field(default=0.7, ge=0.0, le=1.0)
    emotional_intensity: float = Field(default=0.65, ge=0.0, le=1.0)
    mix_bangla_english: bool = Field(default=True)
    speak_reply: bool = Field(default=True)
    use_live_voice: bool = Field(default=True)
    live_model: str = Field(default="auto")


async def _stream_tts_with_fallback(req: VoiceSynthesisRequest):
    """Streams Gemini Live emotional voice first, falling back seamlessly to Edge TTS."""
    if req.use_live_voice and settings.GEMINI_API_KEY:
        emitted_audio = False
        try:
            async for item in synthesize_live_tts_stream(
                text=req.text,
                voice_id=req.voice_id,
                user_prompt=req.user_prompt,
                speed=req.speed,
                pitch=req.pitch,
                pause_ms=req.pause_ms,
                expressiveness=req.expressiveness,
                emotional_intensity=req.emotional_intensity,
                language_mode=req.language_mode,
                live_model=req.live_model,
            ):
                if item.get("type") == "audio_chunk":
                    emitted_audio = True
                yield item
            if emitted_audio:
                return
        except Exception as e:
            logger.warning(f"Gemini Live TTS fallback to Edge TTS: {e}")

    async for item in fallback_audio_pipeline.synthesize_tts_fallback_stream(req):
        yield item


@router.get("/voices", response_model=List[VoiceProfile], summary="List available AI personality voices")
def list_voices() -> List[VoiceProfile]:
    return list(VOICE_PROFILES.values())


@router.get("/capabilities", summary="Inspect voice pipeline capabilities and STT/TTS fallback ladders")
def get_voice_capabilities() -> Dict[str, Any]:
    return fallback_audio_pipeline.probe_capabilities()


@router.post("/synthesize", response_model=VoiceSynthesisResponse, summary="Synthesize emotion-aware spoken segments")
async def synthesize_voice(req: VoiceSynthesisRequest) -> VoiceSynthesisResponse:
    try:
        return await voice_engine.synthesize(req)
    except Exception as e:
        logger.error(f"Voice synthesis failed: {e}", exc_info=True)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Voice synthesis failed: {e}",
        )


@router.post("/synthesize/stream", summary="Stream emotion-aware spoken audio chunks as NDJSON")
async def synthesize_voice_stream(req: VoiceSynthesisRequest):
    async def _gen():
        try:
            async for item in _stream_tts_with_fallback(req):
                yield json.dumps(item) + "\n"
            yield json.dumps({"type": "done"}) + "\n"
        except Exception as e:
            logger.error(f"Streaming voice synthesis failed: {e}", exc_info=True)
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(_gen(), media_type="application/x-ndjson")


@router.post("/converse/stream", summary="Single-turn real-time STT -> AI reply -> streaming TTS pipeline")
async def converse_voice_stream(req: ConverseStreamRequest):
    async def _gen():
        import asyncio

        user_text = (req.prompt or "").strip()
        detected_lang = req.language_mode

        # 1. Speech-to-Text if audio was provided
        if not user_text and req.audio_base64:
            stt = await asyncio.to_thread(
                llm_extractor.transcribe_audio_with_gemini,
                req.audio_base64,
                req.mime_type,
                req.language_mode,
            )
            if stt is None:
                yield json.dumps({"type": "error", "detail": "Speech transcription unavailable."}) + "\n"
                return
            user_text = stt.get("text", "").strip()
            detected_lang = stt.get("language", req.language_mode)
            yield json.dumps({
                "type": "transcript",
                "text": user_text,
                "language": detected_lang,
                "emotion": stt.get("emotion", "neutral"),
            }) + "\n"

        if not user_text:
            yield json.dumps({"type": "done"}) + "\n"
            return

        # 2. Classify & Generate warm companion reply / execute tool action
        dispatch_res = await asyncio.to_thread(
            dispatch_prompt,
            RouteRequest(
                prompt=user_text,
                device_context=req.device_context,
                history=req.history,
                voice_mode=True,
                language_mode=req.language_mode,
                emotional_intensity=req.emotional_intensity,
            ),
        )

        task_summary = (dispatch_res.task.result_summary or "").strip() if dispatch_res.task else ""
        msg_text = (dispatch_res.message or "").strip()
        reply_text = msg_text if ("file://" in msg_text or not task_summary) else task_summary
        yield json.dumps({
            "type": "reply",
            "user_text": user_text,
            "text": reply_text,
            "decision": dispatch_res.decision.model_dump(mode="json"),
            "task": dispatch_res.task.model_dump(mode="json") if dispatch_res.task else None,
        }) + "\n"

        # 3. Stream ordered TTS audio chunks immediately sentence-by-sentence
        if req.speak_reply and reply_text:
            synth_req = VoiceSynthesisRequest(
                text=reply_text,
                user_prompt=user_text,
                voice_id=req.voice_id,
                speed=req.speed,
                pitch=req.pitch,
                volume=req.volume,
                pause_ms=req.pause_ms,
                expressiveness=req.expressiveness,
                emotional_intensity=req.emotional_intensity,
                mix_bangla_english=req.mix_bangla_english,
                language_mode=req.language_mode,
                use_live_voice=req.use_live_voice,
                live_model=req.live_model,
            )
            try:
                async for item in _stream_tts_with_fallback(synth_req):
                    yield json.dumps(item) + "\n"
            except Exception as e:
                logger.warning(f"TTS stream error: {e}")
                yield json.dumps({"type": "tts_error", "detail": str(e)}) + "\n"

        yield json.dumps({"type": "done"}) + "\n"

    return StreamingResponse(_gen(), media_type="application/x-ndjson")


@router.post("/transcribe", response_model=TranscribeResponse, summary="Transcribe Bangla/English mixed user speech")
def transcribe_voice(req: TranscribeRequest) -> TranscribeResponse:
    res = llm_extractor.transcribe_audio_with_gemini(
        audio_base64=req.audio_base64,
        mime_type=req.mime_type,
        language_hint=req.language_hint,
    )
    if res is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Speech transcription unavailable (check GEMINI_API_KEY or network).",
        )
    return TranscribeResponse(
        text=res.get("text", ""),
        language=res.get("language", "mixed"),
        emotion=res.get("emotion", "neutral"),
    )


@router.websocket("/ws/live")
async def voice_live_ws(
    websocket: WebSocket,
    voice_id: str = Query(default="bd_mix_female"),
    language_mode: str = Query(default="bangla_mixed"),
    emotional_intensity: float = Query(default=0.65, ge=0.0, le=1.0),
    speed: float = Query(default=1.0, ge=0.7, le=1.4),
    pitch: int = Query(default=0, ge=-15, le=15),
    pause_ms: int = Query(default=320, ge=80, le=1200),
    expressiveness: float = Query(default=0.75, ge=0.0, le=1.0),
    live_model: str = Query(default="auto"),
    device_context: str = Query(default="windows"),
    screen_consent_granted: bool = Query(default=False),
    screen_watch_enabled: bool = Query(default=False),
) -> None:
    """Bidirectional Stonic-style Gemini Live (gemini-4-live / gemini-live-1) audio + optional screen relay."""
    await relay_live_voice_session(
        websocket,
        dispatch_fn=dispatch_prompt,
        voice_id=voice_id,
        language_mode=language_mode,
        emotional_intensity=emotional_intensity,
        speed=speed,
        pitch=pitch,
        pause_ms=pause_ms,
        expressiveness=expressiveness,
        live_model=live_model,
        device_context=device_context,
        screen_consent_granted=screen_consent_granted,
        screen_watch_enabled=screen_watch_enabled,
    )
