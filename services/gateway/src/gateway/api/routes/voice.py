import json
import logging
from fastapi import APIRouter, Header, HTTPException, Request, status
from fastapi.responses import StreamingResponse
import httpx
from gateway.chat_store import chat_store
from gateway.config import settings

logger = logging.getLogger("gateway.api.voice")
router = APIRouter(prefix="/api/v1/voice", tags=["voice"])


@router.get("/voices", summary="List available AI speaking voices")
async def list_voices():
    try:
        async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=10.0) as client:
            resp = await client.get("/api/v1/router/voice/voices")
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/synthesize", summary="Synthesize emotion-aware AI voice segments")
async def synthesize_voice(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=30.0) as client:
            resp = await client.post("/api/v1/router/voice/synthesize", json=body)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/synthesize/stream", summary="Stream emotion-aware TTS chunks as NDJSON")
async def synthesize_voice_stream(request: Request):
    body = await request.json()

    async def _proxy():
        try:
            async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=60.0) as client:
                async with client.stream("POST", "/api/v1/router/voice/synthesize/stream", json=body) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if line:
                            yield line + "\n"
        except Exception as e:
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(_proxy(), media_type="application/x-ndjson")


@router.post("/converse/stream", summary="Stream real-time STT -> AI reply -> TTS audio chunks")
async def converse_voice_stream(
    request: Request,
    x_device_id: str = Header(default="unknown"),
):
    body = await request.json()
    all_msgs = chat_store.get_messages(limit=10)
    body["history"] = [{"role": m["role"], "text": m["text"]} for m in all_msgs]

    async def _proxy():
        try:
            async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=60.0) as client:
                async with client.stream("POST", "/api/v1/router/voice/converse/stream", json=body) as resp:
                    resp.raise_for_status()
                    async for line in resp.aiter_lines():
                        if not line:
                            continue
                        try:
                            event = json.loads(line)
                            etype = event.get("type")
                            if etype == "transcript" and event.get("text"):
                                chat_store.add_message(role="user", text=event["text"], device=x_device_id)
                            elif etype == "reply":
                                if not body.get("audio_base64") and event.get("user_text"):
                                    chat_store.add_message(role="user", text=event["user_text"], device=x_device_id)
                                if event.get("text"):
                                    chat_store.add_message(role="assistant", text=event["text"], device="assistant")
                        except Exception:
                            pass
                        yield line + "\n"
        except Exception as e:
            logger.error(f"Voice stream proxy failed: {e}")
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"

    return StreamingResponse(_proxy(), media_type="application/x-ndjson")


@router.post("/transcribe", summary="Transcribe Bangla/English mixed audio via Gemini")
async def transcribe_voice(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(base_url=settings.ROUTER_SERVICE_URL, timeout=25.0) as client:
            resp = await client.post("/api/v1/router/voice/transcribe", json=body)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))
