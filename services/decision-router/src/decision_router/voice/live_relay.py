"""Stonic-style real-time bidirectional Gemini Live (BidiGenerateContent) voice relay."""

import asyncio
import base64
import json
import logging
from typing import Any, Callable, Dict, List, Optional

import aiohttp
from fastapi import WebSocket, WebSocketDisconnect

from contracts.router.models import RouteRequest
from decision_router.classifiers.llm_extractor import build_chat_system_prompt
from decision_router.config import settings

logger = logging.getLogger("decision_router.voice.live_relay")

# Map companion voice profiles onto Gemini Live prebuilt expressive voices
LIVE_VOICE_MAP: Dict[str, str] = {
    "bd_mix_female": "Aoede",
    "bd_female_warm": "Kore",
    "en_bd_female": "Leda",
    "intl_ava": "Aoede",
    "bd_mix_male": "Charon",
    "bd_male_calm": "Puck",
    "en_bd_male": "Fenrir",
    "intl_andrew": "Charon",
}


def resolve_live_voice_name(voice_id: str) -> str:
    """Returns the Gemini Live prebuilt voice name matching the configured profile."""
    return LIVE_VOICE_MAP.get(voice_id, "Aoede")


def build_live_setup_payload(
    *,
    model_name: str,
    voice_id: str = "bd_mix_female",
    language_mode: str = "bangla_mixed",
    emotional_intensity: float = 0.65,
) -> Dict[str, Any]:
    """Builds the initial BidiGenerateContentSetup JSON frame for Gemini Live."""
    voice_name = resolve_live_voice_name(voice_id)
    base_instruction = build_chat_system_prompt(
        language_mode=language_mode,
        voice_mode=True,
        emotional_intensity=emotional_intensity,
    )
    live_instruction = (
        f"{base_instruction}\n\n"
        "Real-Time Spoken Companion Rules:\n"
        "- Speak expressively with natural human warmth, cadence, subtle sighs/pauses, and authentic emotion matching the user.\n"
        "- Sound genuinely upbeat on good news, gentle and empathetic when the user is tired or stressed, and calm on technical topics.\n"
        "- For files, folders, apps, CPU/battery telemetry, reminders, or web research on the user's PC, ALWAYS call `dispatch_assistant_action` first."
    )

    return {
        "setup": {
            "model": f"models/{model_name}",
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {"voiceName": voice_name},
                    }
                },
            },
            "systemInstruction": {"parts": [{"text": live_instruction}]},
            "inputAudioTranscription": {},
            "outputAudioTranscription": {},
            "tools": [
                {
                    "functionDeclarations": [
                        {
                            "name": "dispatch_assistant_action",
                            "description": (
                                "Execute workstation actions on the user's PC: search/list/open/organize files, "
                                "check CPU/RAM/battery telemetry, launch/close apps, set reminders, or research the web."
                            ),
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {
                                    "command": {
                                        "type": "STRING",
                                        "description": "Natural-language command describing the PC action to run.",
                                    }
                                },
                                "required": ["command"],
                            },
                        }
                    ]
                }
            ],
        }
    }


def _candidate_live_models() -> List[str]:
    configured = settings.GEMINI_LIVE_MODEL or "gemini-4-live"
    candidates = [configured, "gemini-4-live", "gemini-3.8-live", "gemini-2.5-flash-native-audio-latest"]
    seen = set()
    return [m for m in candidates if not (m in seen or seen.add(m))]


async def _connect_gemini_live(
    session: aiohttp.ClientSession,
    *,
    voice_id: str,
    language_mode: str,
    emotional_intensity: float,
) -> tuple[aiohttp.ClientWebSocketResponse, str]:
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    version = settings.GEMINI_LIVE_API_VERSION or "v1beta"
    ws_url = (
        f"wss://generativelanguage.googleapis.com/ws/"
        f"google.ai.generativelanguage.{version}.GenerativeService.BidiGenerateContent?key={api_key}"
    )

    last_err: Optional[Exception] = None
    for model_name in _candidate_live_models():
        ws: Optional[aiohttp.ClientWebSocketResponse] = None
        try:
            ws = await session.ws_connect(ws_url, timeout=10.0, heartbeat=25.0)
            setup_payload = build_live_setup_payload(
                model_name=model_name,
                voice_id=voice_id,
                language_mode=language_mode,
                emotional_intensity=emotional_intensity,
            )
            await ws.send_str(json.dumps(setup_payload))

            msg = await asyncio.wait_for(ws.receive(), timeout=8.0)
            if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                raw_text = msg.data if isinstance(msg.data, str) else msg.data.decode("utf-8", errors="ignore")
                parsed = json.loads(raw_text)
                if "setupComplete" in parsed:
                    logger.info("Connected Gemini Live relay on model '%s' (%s).", model_name, resolve_live_voice_name(voice_id))
                    return ws, model_name
                last_err = RuntimeError(f"Unexpected setup response from {model_name}: {raw_text[:200]}")
            else:
                last_err = RuntimeError(f"WebSocket closed during setup for {model_name}: {msg.type}")
        except Exception as e:
            last_err = e
            logger.warning("Gemini Live model '%s' failed setup (%s); trying fallback.", model_name, e)

        if ws is not None and not ws.closed:
            await ws.close()

    raise RuntimeError(f"All Gemini Live models failed to initialize: {last_err}")


async def relay_live_voice_session(
    client_ws: WebSocket,
    *,
    dispatch_fn: Callable[[RouteRequest], Any],
    voice_id: str = "bd_mix_female",
    language_mode: str = "bangla_mixed",
    emotional_intensity: float = 0.65,
    device_context: str = "windows",
) -> None:
    """Runs bidirectional audio + tool-calling relay between client WebSocket and Gemini Live."""
    await client_ws.accept()

    async with aiohttp.ClientSession() as session:
        try:
            gemini_ws, active_model = await _connect_gemini_live(
                session,
                voice_id=voice_id,
                language_mode=language_mode,
                emotional_intensity=emotional_intensity,
            )
        except Exception as e:
            logger.warning("Gemini Live session start failed: %s", e)
            await client_ws.send_json({"type": "error", "detail": str(e)})
            await client_ws.close(code=1011)
            return

        await client_ws.send_json({
            "type": "ready",
            "model": active_model,
            "voice_name": resolve_live_voice_name(voice_id),
        })

        async def _client_to_gemini() -> None:
            while True:
                msg = await client_ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                pcm_bytes = msg.get("bytes")
                if pcm_bytes:
                    b64_pcm = base64.b64encode(pcm_bytes).decode("ascii")
                    await gemini_ws.send_str(json.dumps({
                        "realtimeInput": {
                            "mediaChunks": [{"mimeType": "audio/pcm;rate=16000", "data": b64_pcm}]
                        }
                    }))
                    continue

                raw_text = msg.get("text")
                if raw_text:
                    try:
                        ctrl = json.loads(raw_text)
                    except Exception:
                        continue
                    ctype = ctrl.get("type")
                    if ctype == "audio_end":
                        await gemini_ws.send_str(json.dumps({"realtimeInput": {"audioStreamEnd": True}}))
                    elif ctype == "text" and ctrl.get("text"):
                        await gemini_ws.send_str(json.dumps({
                            "clientContent": {
                                "turns": [{"role": "user", "parts": [{"text": str(ctrl["text"])}]}],
                                "turnComplete": True,
                            }
                        }))
                    elif ctype == "stop":
                        break

        async def _gemini_to_client() -> None:
            async for msg in gemini_ws:
                if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    break
                if msg.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                    continue

                raw_str = msg.data if isinstance(msg.data, str) else msg.data.decode("utf-8", errors="ignore")
                try:
                    data = json.loads(raw_str)
                except Exception:
                    continue

                # 1. Server audio, transcriptions, interruption & turn boundaries
                sc = data.get("serverContent")
                if sc:
                    in_tx = (sc.get("inputTranscription") or {}).get("text")
                    if in_tx:
                        await client_ws.send_json({"type": "input_transcript", "text": in_tx})

                    out_tx = (sc.get("outputTranscription") or {}).get("text")
                    if out_tx:
                        await client_ws.send_json({"type": "output_transcript", "text": out_tx})

                    for part in (sc.get("modelTurn") or {}).get("parts", []):
                        inline = part.get("inlineData")
                        if inline and inline.get("data"):
                            pcm_out = base64.b64decode(inline["data"])
                            if pcm_out:
                                await client_ws.send_bytes(pcm_out)

                    if sc.get("interrupted"):
                        await client_ws.send_json({"type": "interrupted"})
                    if sc.get("turnComplete"):
                        await client_ws.send_json({"type": "turn_complete"})

                # 2. Workstation tool calls from Gemini Live
                tool_call = data.get("toolCall")
                if tool_call:
                    responses = []
                    for fn in tool_call.get("functionCalls", []):
                        fn_id = fn.get("id", "")
                        fn_name = fn.get("name", "")
                        args = fn.get("args") or {}
                        if fn_name == "dispatch_assistant_action":
                            cmd = str(args.get("command") or "").strip()
                            try:
                                dispatch_res = await asyncio.to_thread(
                                    dispatch_fn,
                                    RouteRequest(
                                        prompt=cmd,
                                        device_context=device_context,
                                        voice_mode=True,
                                        language_mode=language_mode,
                                        emotional_intensity=emotional_intensity,
                                    ),
                                )
                                summary = (
                                    dispatch_res.task.result_summary
                                    if (dispatch_res.task and dispatch_res.task.result_summary)
                                    else dispatch_res.message
                                )
                                await client_ws.send_json({
                                    "type": "action_result",
                                    "command": cmd,
                                    "text": summary,
                                    "decision": dispatch_res.decision.model_dump(mode="json"),
                                    "task": dispatch_res.task.model_dump(mode="json") if dispatch_res.task else None,
                                })
                                responses.append({
                                    "id": fn_id,
                                    "name": fn_name,
                                    "response": {"result": summary},
                                })
                            except Exception as e:
                                logger.warning("Tool dispatch failed inside Live relay: %s", e)
                                responses.append({
                                    "id": fn_id,
                                    "name": fn_name,
                                    "response": {"error": str(e)},
                                })
                    if responses:
                        await gemini_ws.send_str(json.dumps({
                            "toolResponse": {"functionResponses": responses}
                        }))

        c2g = asyncio.create_task(_client_to_gemini())
        g2c = asyncio.create_task(_gemini_to_client())
        try:
            done, pending = await asyncio.wait({c2g, g2c}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
            for task in done:
                exc = task.exception()
                if exc and not isinstance(exc, WebSocketDisconnect):
                    logger.debug("Live relay task exited: %s", exc)
        finally:
            if not gemini_ws.closed:
                await gemini_ws.close()
            try:
                await client_ws.close()
            except Exception:
                pass
