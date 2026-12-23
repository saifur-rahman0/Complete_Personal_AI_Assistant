import asyncio
import json
import logging
from urllib.parse import urlencode
import aiohttp
from fastapi import APIRouter, Header, HTTPException, Query, Request, WebSocket, WebSocketDisconnect, status
from fastapi.responses import StreamingResponse
import httpx
from core_security.http_tls import shared_ssl_context
from gateway.chat_store import chat_store
from gateway.config import settings

logger = logging.getLogger("gateway.api.voice")
router = APIRouter(prefix="/api/v1/voice", tags=["voice"])


@router.get("/voices", summary="List available AI speaking voices")
async def list_voices():
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=10.0) as client:
            resp = await client.get("/api/v1/router/voice/voices")
            resp.raise_for_status()
            return resp.json()
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


@router.post("/synthesize", summary="Synthesize emotion-aware AI voice segments")
async def synthesize_voice(request: Request):
    body = await request.json()
    try:
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=30.0) as client:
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
            async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=60.0) as client:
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
            async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=60.0) as client:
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
        async with httpx.AsyncClient(verify=shared_ssl_context(), base_url=settings.ROUTER_SERVICE_URL, timeout=25.0) as client:
            resp = await client.post("/api/v1/router/voice/transcribe", json=body)
            resp.raise_for_status()
            return resp.json()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=e.response.text)
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=str(e))


def _router_ws_url(path: str, query_params: dict) -> str:
    base = settings.ROUTER_SERVICE_URL.rstrip("/")
    if base.startswith("https://"):
        base = "wss://" + base[len("https://"):]
    elif base.startswith("http://"):
        base = "ws://" + base[len("http://"):]
    qs = urlencode(query_params)
    return f"{base}{path}?{qs}" if qs else f"{base}{path}"


@router.websocket("/ws/live")
async def proxy_live_voice_ws(
    websocket: WebSocket,
    voice_id: str = Query(default="bd_mix_female"),
    language_mode: str = Query(default="bangla_mixed"),
    emotional_intensity: float = Query(default=0.65),
    speed: float = Query(default=1.0),
    pitch: int = Query(default=0),
    pause_ms: int = Query(default=320),
    expressiveness: float = Query(default=0.75),
    live_model: str = Query(default="auto"),
    device_context: str = Query(default="windows"),
    device_id: str = Query(default="windows"),
    screen_consent_granted: bool = Query(default=False),
    screen_watch_enabled: bool = Query(default=False),
) -> None:
    """Proxies bidirectional Gemini Live audio WebSocket to decision-router & persists chat turns."""
    await websocket.accept()
    upstream_url = _router_ws_url(
        "/api/v1/router/voice/ws/live",
        {
            "voice_id": voice_id,
            "language_mode": language_mode,
            "emotional_intensity": emotional_intensity,
            "speed": speed,
            "pitch": pitch,
            "pause_ms": pause_ms,
            "expressiveness": expressiveness,
            "live_model": live_model,
            "device_context": device_context,
            "screen_consent_granted": str(screen_consent_granted).lower(),
            "screen_watch_enabled": str(screen_watch_enabled).lower(),
        },
    )

    user_buf: list[str] = []
    assistant_buf: list[str] = []

    def _flush_turn() -> None:
        user_text = "".join(user_buf).strip()
        assistant_text = "".join(assistant_buf).strip()
        user_buf.clear()
        assistant_buf.clear()
        if user_text:
            chat_store.add_message(role="user", text=user_text, device=device_id)
        if assistant_text:
            chat_store.add_message(role="assistant", text=assistant_text, device="assistant")

    async with aiohttp.ClientSession() as session:
        try:
            async with session.ws_connect(upstream_url, timeout=10.0, heartbeat=25.0) as upstream_ws:
                async def _c2u() -> None:
                    while True:
                        msg = await websocket.receive()
                        if msg.get("type") == "websocket.disconnect":
                            break
                        if msg.get("bytes"):
                            await upstream_ws.send_bytes(msg["bytes"])
                        elif msg.get("text"):
                            raw_txt = msg["text"]
                            try:
                                ctrl = json.loads(raw_txt)
                                if ctrl.get("type") == "text" and ctrl.get("text"):
                                    _flush_turn()
                                    user_buf.append(str(ctrl["text"]))
                            except Exception:
                                pass
                            await upstream_ws.send_str(raw_txt)

                async def _u2c() -> None:
                    async for msg in upstream_ws:
                        if msg.type == aiohttp.WSMsgType.BINARY:
                            await websocket.send_bytes(msg.data)
                        elif msg.type == aiohttp.WSMsgType.TEXT:
                            try:
                                ev = json.loads(msg.data)
                                etype = ev.get("type")
                                if etype == "input_transcript" and ev.get("text"):
                                    user_buf.append(ev["text"])
                                elif etype == "output_transcript" and ev.get("text"):
                                    assistant_buf.append(ev["text"])
                                elif etype == "action_result" and ev.get("text"):
                                    assistant_buf.clear()
                                    assistant_buf.append(ev["text"].rstrip() + "\n")
                                elif etype in ("turn_complete", "interrupted"):
                                    _flush_turn()
                            except Exception:
                                pass
                            await websocket.send_text(msg.data)
                        elif msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break

                t1 = asyncio.create_task(_c2u())
                t2 = asyncio.create_task(_u2c())
                done, pending = await asyncio.wait({t1, t2}, return_when=asyncio.FIRST_COMPLETED)
                for p in pending:
                    p.cancel()
                for d in done:
                    exc = d.exception()
                    if exc and not isinstance(exc, WebSocketDisconnect):
                        logger.warning("Gateway live voice proxy closed: %r", exc)
        except Exception as e:
            logger.warning(f"Failed connecting live voice proxy to decision-router: {e}")
            try:
                await websocket.send_json({"type": "error", "detail": str(e)})
            except Exception:
                pass
        finally:
            _flush_turn()
            try:
                await websocket.close()
            except Exception:
                pass
