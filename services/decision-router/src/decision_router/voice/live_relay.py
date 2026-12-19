"""Stonic-style real-time bidirectional Gemini Live (BidiGenerateContent) voice relay."""

import asyncio
import base64
from collections import OrderedDict
import json
import logging
import struct
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple

import aiohttp
from fastapi import WebSocket, WebSocketDisconnect
import httpx

from contracts.memory.models import MemoryCategory, MemoryTier
from contracts.router.models import RouteRequest
from decision_router.agents.orchestrator import character_store
from decision_router.classifiers.llm_extractor import build_chat_system_prompt
from decision_router.config import settings
from decision_router.memory_coordinator import memory_coordinator
from decision_router.voice.echo_guard import SelfEchoGuard
from decision_router.voice.engine import detect_emotion, sanitize_text_for_speech
from decision_router.voice.fallback_audio import fallback_audio_pipeline
from decision_router.voice.pcm_dsp import adjust_pcm24k_pauses, apply_pcm24k_prosody

logger = logging.getLogger("decision_router.voice.live_relay")
_LIVE_TTS_CACHE: "OrderedDict[Tuple[Any, ...], List[Dict[str, Any]]]" = OrderedDict()
_LIVE_TTS_CACHE_MAX = 80

# Map companion voice profiles onto distinct Gemini Live prebuilt expressive voices
LIVE_VOICE_MAP: Dict[str, str] = {
    "bd_mix_female": "Aoede",
    "bd_female_warm": "Kore",
    "en_bd_female": "Leda",
    "intl_ava": "Zephyr",
    "bd_mix_male": "Charon",
    "bd_male_calm": "Puck",
    "en_bd_male": "Fenrir",
    "intl_andrew": "Orus",
}


def resolve_live_voice_name(voice_id: str) -> str:
    """Returns the Gemini Live prebuilt voice name matching the configured profile."""
    return LIVE_VOICE_MAP.get(voice_id, "Aoede")


def _build_prosody_guidance(
    *,
    speed: float = 1.0,
    pitch: int = 0,
    pause_ms: int = 320,
    expressiveness: float = 0.75,
    emotional_intensity: float = 0.65,
) -> str:
    if speed >= 1.2:
        pace_hint = "lively, brisk pace"
    elif speed >= 1.08:
        pace_hint = "slightly upbeat conversational pace"
    elif speed <= 0.82:
        pace_hint = "deliberate, relaxed slow pace"
    elif speed <= 0.92:
        pace_hint = "unhurried, calm pace"
    else:
        pace_hint = "natural conversational pace"

    if pause_ms >= 650:
        pause_hint = "noticeable thoughtful pauses between sentences"
    elif pause_ms >= 450:
        pause_hint = "gentle unhurried pauses between sentences"
    elif pause_ms <= 200:
        pause_hint = "crisp brief pauses between sentences"
    else:
        pause_hint = "realistic conversational pauses"

    if expressiveness >= 0.82:
        expr_hint = "vivid, animated vocal inflection with clear word emphasis and lively warmth"
    elif expressiveness >= 0.62:
        expr_hint = "warm, expressive conversational intonation"
    elif expressiveness >= 0.40:
        expr_hint = "balanced, natural intonation"
    elif expressiveness >= 0.22:
        expr_hint = "calm, understated, gentle intonation"
    else:
        expr_hint = "steady, even, restrained neutral delivery with minimal pitch swings"

    pitch_hint = (
        "slightly brighter/higher vocal register"
        if pitch >= 4
        else ("slightly deeper/warmer vocal register" if pitch <= -4 else "natural pitch register")
    )
    return (
        f"Delivery Style Guidance: speak with a {pace_hint}, {pause_hint}, {expr_hint}, "
        f"{pitch_hint}, and emotional intensity {emotional_intensity:.2f}."
    )


def _live_temperature(expressiveness: float, emotional_intensity: float) -> float:
    temp = 0.45 + 0.55 * max(0.0, min(1.0, expressiveness)) + 0.20 * max(0.0, min(1.0, emotional_intensity))
    return round(max(0.45, min(1.25, temp)), 2)


def build_live_setup_payload(
    *,
    model_name: str,
    voice_id: str = "bd_mix_female",
    language_mode: str = "bangla_mixed",
    emotional_intensity: float = 0.65,
    speed: float = 1.0,
    pitch: int = 0,
    pause_ms: int = 320,
    expressiveness: float = 0.75,
    memory_context: str = "",
) -> Dict[str, Any]:
    """Builds the initial BidiGenerateContentSetup JSON frame for Gemini Live."""
    voice_name = resolve_live_voice_name(voice_id)
    base_instruction = build_chat_system_prompt(
        language_mode=language_mode,
        voice_mode=True,
        emotional_intensity=emotional_intensity,
        memory_context=memory_context,
        character_profile=character_store.get(),
    )
    prosody_line = _build_prosody_guidance(
        speed=speed,
        pitch=pitch,
        pause_ms=pause_ms,
        expressiveness=expressiveness,
        emotional_intensity=emotional_intensity,
    )
    live_instruction = (
        f"{base_instruction}\n\n"
        f"Real-Time Spoken Companion Rules:\n"
        f"- {prosody_line}\n"
        "- Speak expressively with natural human warmth, cadence, subtle sighs/pauses, and authentic emotion matching the user.\n"
        "- Sound genuinely upbeat on good news, gentle and empathetic when the user is tired or stressed, and calm on technical topics.\n"
        "- For finding files by document content, dates ('গত মাসে', 'last month'), cross-drive lookups ('ডি ড্রাইভ', 'D:\\\\'), fuzzy folder names, or specific video/episode names ('One Punch Man Season 1 Episode 9'), call `search_indexed_files` first. For other files, folders (list, open, copy, move, rename, delete, create folder), apps, CPU/battery telemetry, Bangla/English reminders, or web research on the user's PC, ALWAYS call `dispatch_assistant_action` first—never claim you scheduled a reminder or copied/created files unless the tool returned success.\n"
        "- If creating a folder AND copying/moving files into it, pass ONE clear copy command like 'Copy all video files (*.mp4,*.mkv,*.mov) from Downloads to F:\\Saifur' (`copy_files` automatically creates the target folder!).\n"
        "- Report ONLY facts explicitly present in the returned tool JSON. NEVER invent progress or claim files are still copying unless a task status is actually 'pending' or 'running'.\n"
        "- Whenever the user asks 'is it finished?' / 'কাজটা কি শেষ হয়েছে?' / 'এখনো হয় নাই কেন?', ALWAYS call `check_task_status` before answering.\n"
        "- Use `recall_memory` when the user asks about past topics, preferences, or older facts, and `remember_fact` whenever they ask you to remember something important."
    )

    return {
        "setup": {
            "model": f"models/{model_name}",
            "generationConfig": {
                "temperature": _live_temperature(expressiveness, emotional_intensity),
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
                            "name": "search_indexed_files",
                            "description": (
                                "Hybrid search across indexed PC files and extracted document contents across all drives (C, D, E, F) with automatic live drive fallback. "
                                "Best for content questions ('budget file from last month'), fuzzy folders, or episodes ('One Punch Man Season 1 Episode 9 on D drive')."
                            ),
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {
                                    "query": {"type": "STRING", "description": "Keywords, topic, filename, or episode hint."},
                                    "folder_hint": {"type": "STRING", "description": "Optional folder hint like 'One Punch Man' or 'Movies'."},
                                    "drive_letter": {"type": "STRING", "description": "Optional drive letter ('C', 'D', 'E', 'F')."},
                                    "file_type": {"type": "STRING", "description": "Optional extension without dot (e.g. 'pdf', 'mkv')."},
                                    "media_kind": {"type": "STRING", "description": "Optional kind ('document', 'video', 'audio', 'image', 'code')."},
                                    "date_hint": {"type": "STRING", "description": "Optional date hint ('last month', 'গত মাসে', 'today')."},
                                },
                                "required": ["query"],
                            },
                        },
                        {
                            "name": "dispatch_assistant_action",
                            "description": (
                                "Execute workstation & quick tool actions on the user's PC: organize/preview Downloads, "
                                "find/list/open/copy/move/delete files or create folders (including other drives like F:\\Temporary), "
                                "check CPU/RAM/battery telemetry, launch/close apps "
                                "(terminal, notepad, calculator, vscode, explorer, edge), schedule Bangla/English reminders, or run web research."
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
                        },
                        {
                            "name": "recall_memory",
                            "description": (
                                "Search Working, Short-Term, Long-Term, and Archival memory for past conversations, preferences, facts, or habits."
                            ),
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {
                                    "query": {
                                        "type": "STRING",
                                        "description": "Keywords or topic to search across cognitive memory tiers.",
                                    }
                                },
                                "required": ["query"],
                            },
                        },
                        {
                            "name": "remember_fact",
                            "description": "Store an important fact, user preference, or learned rule into persistent AI memory.",
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {
                                    "content": {
                                        "type": "STRING",
                                        "description": "Concise fact or preference to remember.",
                                    },
                                    "category": {
                                        "type": "STRING",
                                        "description": "One of: fact, preference, procedural, episodic, reasoning.",
                                    },
                                    "tier": {
                                        "type": "STRING",
                                        "description": "One of: working, short_term, long_term.",
                                    },
                                },
                                "required": ["content"],
                            },
                        },
                        {
                            "name": "check_task_status",
                            "description": (
                                "Check the live status (pending, running, completed, failed) and exact result summary "
                                "of recent background workstation tasks (file searches, copies, folder creation, telemetry)."
                            ),
                            "parameters": {
                                "type": "OBJECT",
                                "properties": {
                                    "task_id": {
                                        "type": "STRING",
                                        "description": "Optional specific Task ID; omit to inspect the latest tasks.",
                                    }
                                },
                            },
                        },
                    ]
                }
            ],
        }
    }


def _candidate_live_models(preferred_model: Optional[str] = None) -> List[str]:
    pref = (preferred_model or "").strip()
    configured = settings.GEMINI_LIVE_MODEL or "gemini-4-live"
    candidates = [
        *([pref] if pref and pref.lower() != "auto" else []),
        configured,
        "gemini-live-1",
        "gemini-4-live",
        "gemini-3.8-live",
        "gemini-3.1-flash-live-preview",
        "gemini-2.5-flash-native-audio-latest",
    ]
    seen = set()
    return [m for m in candidates if not (m in seen or seen.add(m))]


async def _connect_gemini_live(
    session: aiohttp.ClientSession,
    *,
    voice_id: str,
    language_mode: str,
    emotional_intensity: float,
    speed: float = 1.0,
    pitch: int = 0,
    pause_ms: int = 320,
    expressiveness: float = 0.75,
    live_model: Optional[str] = None,
    memory_context: str = "",
    setup_builder: Optional[Callable[[str], Dict[str, Any]]] = None,
) -> tuple[aiohttp.ClientWebSocketResponse, str]:
    api_key = settings.GEMINI_API_KEY
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not configured.")

    version = settings.GEMINI_LIVE_API_VERSION or "v1beta"
    ws_url = (
        f"wss://generativelanguage.googleapis.com/ws/"
        f"google.ai.generativelanguage.{version}.GenerativeService.BidiGenerateContent"
    )
    ws_headers = {"x-goog-api-key": api_key}

    last_err: Optional[Exception] = None
    for model_name in _candidate_live_models(live_model):
        ws: Optional[aiohttp.ClientWebSocketResponse] = None
        try:
            ws = await session.ws_connect(ws_url, headers=ws_headers, timeout=10.0, heartbeat=25.0)
            setup_payload = (
                setup_builder(model_name)
                if setup_builder is not None
                else build_live_setup_payload(
                    model_name=model_name,
                    voice_id=voice_id,
                    language_mode=language_mode,
                    emotional_intensity=emotional_intensity,
                    speed=speed,
                    pitch=pitch,
                    pause_ms=pause_ms,
                    expressiveness=expressiveness,
                    memory_context=memory_context,
                )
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
    speed: float = 1.0,
    pitch: int = 0,
    pause_ms: int = 320,
    expressiveness: float = 0.75,
    live_model: Optional[str] = None,
    device_context: str = "windows",
) -> None:
    """Runs bidirectional audio + tool-calling relay between client WebSocket and Gemini Live."""
    await client_ws.accept()
    live_memory_context = await asyncio.to_thread(
        memory_coordinator.recall_for_prompt,
        "user preferences, personal profile, habits, and active focus",
        device_context=device_context,
        limit_per_tier=4,
    )
    turn_user_buf: List[str] = []
    turn_assistant_buf: List[str] = []
    session_history: List[Dict[str, str]] = []
    dsp_pcm_buf = bytearray()
    needs_dsp = abs(speed - 1.0) >= 0.02 or pitch != 0 or not (0.55 <= expressiveness <= 0.80)
    echo_guard = SelfEchoGuard()

    async with aiohttp.ClientSession() as session:
        try:
            gemini_ws, active_model = await _connect_gemini_live(
                session,
                voice_id=voice_id,
                language_mode=language_mode,
                emotional_intensity=emotional_intensity,
                speed=speed,
                pitch=pitch,
                pause_ms=pause_ms,
                expressiveness=expressiveness,
                live_model=live_model,
                memory_context=live_memory_context,
            )
        except Exception as e:
            logger.warning("Gemini Live session start failed: %s", e)
            await client_ws.send_json({
                "type": "fallback",
                "mode": "stt_llm_tts",
                "detail": str(e),
                "capabilities": fallback_audio_pipeline.probe_capabilities(),
            })
            await client_ws.send_json({"type": "error", "detail": str(e)})
            await client_ws.close(code=1011)
            return

        await client_ws.send_json({
            "type": "ready",
            "model": active_model,
            "voice_name": resolve_live_voice_name(voice_id),
            "echo_guard": True,
        })

        async def _client_to_gemini() -> None:
            while True:
                msg = await client_ws.receive()
                if msg.get("type") == "websocket.disconnect":
                    break
                pcm_bytes = msg.get("bytes")
                if pcm_bytes:
                    drop, barged_in = echo_guard.should_drop_mic_frame(pcm_bytes)
                    if barged_in:
                        await client_ws.send_json({"type": "barge_in"})
                    if drop:
                        continue
                    b64_pcm = base64.b64encode(pcm_bytes).decode("ascii")
                    await gemini_ws.send_str(json.dumps({
                        "realtimeInput": {
                            "audio": {"mimeType": "audio/pcm;rate=16000", "data": b64_pcm}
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
                        typed = str(ctrl["text"])
                        turn_user_buf.append(typed)
                        await gemini_ws.send_str(json.dumps({
                            "clientContent": {
                                "turns": [{"role": "user", "parts": [{"text": typed}]}],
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

                # 1. Server audio, transcriptions, VAD, interruption & turn boundaries
                va = data.get("voiceActivity")
                if va and va.get("type"):
                    await client_ws.send_json({"type": "voice_activity", "activity": va.get("type")})

                sc = data.get("serverContent")
                if sc:
                    in_tx = (sc.get("inputTranscription") or {}).get("text")
                    if in_tx:
                        if echo_guard.is_echo_transcript(in_tx):
                            logger.debug("SelfEchoGuard suppressed echo transcript: %s", in_tx[:80])
                        else:
                            turn_user_buf.append(in_tx)
                            await client_ws.send_json({"type": "input_transcript", "text": in_tx})

                    out_tx = (sc.get("outputTranscription") or {}).get("text")
                    if out_tx:
                        echo_guard.mark_ai_speaking()
                        echo_guard.mark_ai_transcript(out_tx)
                        turn_assistant_buf.append(out_tx)
                        await client_ws.send_json({"type": "output_transcript", "text": out_tx})

                    for part in (sc.get("modelTurn") or {}).get("parts", []):
                        inline = part.get("inlineData")
                        if inline and inline.get("data"):
                            pcm_out = base64.b64decode(inline["data"])
                            if pcm_out:
                                echo_guard.mark_ai_speaking()
                                if needs_dsp:
                                    dsp_pcm_buf.extend(pcm_out)
                                    if len(dsp_pcm_buf) >= 14400:
                                        mod = apply_pcm24k_prosody(
                                            bytes(dsp_pcm_buf),
                                            speed=speed,
                                            pitch=pitch,
                                            expressiveness=expressiveness,
                                        )
                                        dsp_pcm_buf.clear()
                                        if mod:
                                            await client_ws.send_bytes(mod)
                                else:
                                    await client_ws.send_bytes(pcm_out)

                    if sc.get("interrupted"):
                        echo_guard.mark_ai_stopped()
                        dsp_pcm_buf.clear()
                        await client_ws.send_json({"type": "interrupted"})
                    if sc.get("turnComplete"):
                        echo_guard.mark_ai_stopped()
                        if needs_dsp and dsp_pcm_buf:
                            mod = apply_pcm24k_prosody(
                                bytes(dsp_pcm_buf),
                                speed=speed,
                                pitch=pitch,
                                expressiveness=expressiveness,
                            )
                            dsp_pcm_buf.clear()
                            if mod:
                                await client_ws.send_bytes(mod)
                        u_txt = "".join(turn_user_buf).strip()
                        a_txt = "".join(turn_assistant_buf).strip()
                        turn_user_buf.clear()
                        turn_assistant_buf.clear()
                        if u_txt:
                            session_history.append({"role": "user", "text": u_txt})
                        if a_txt:
                            session_history.append({"role": "assistant", "text": a_txt})
                        if len(session_history) > 12:
                            del session_history[:-12]
                        if u_txt:
                            memory_coordinator.schedule_learning(
                                user_prompt=u_txt,
                                assistant_reply=a_txt,
                                source="voice_live",
                            )
                        await client_ws.send_json({"type": "turn_complete", "echo_guard": echo_guard.snapshot()})

                # 2. Workstation + cognitive memory tool calls from Gemini Live
                tool_call = data.get("toolCall")
                if tool_call:
                    responses = []
                    for fn in tool_call.get("functionCalls", []):
                        fn_id = fn.get("id", "")
                        fn_name = fn.get("name", "")
                        args = fn.get("args") or {}
                        if fn_name == "recall_memory":
                            query = str(args.get("query") or "").strip()
                            hits = await asyncio.to_thread(memory_coordinator.search_memory_sync, query, 5)
                            summary_lines = [
                                f"[{h.get('tier', 'long_term')}/{h.get('category', 'fact')}] {h.get('content', '')}"
                                for h in hits
                            ]
                            responses.append({
                                "id": fn_id,
                                "name": fn_name,
                                "response": {
                                    "matches": summary_lines or ["No matching archived or long-term memory found."]
                                },
                            })
                        elif fn_name == "remember_fact":
                            content = str(args.get("content") or "").strip()
                            cat_s = str(args.get("category") or "fact").lower()
                            tier_s = str(args.get("tier") or "long_term").lower()
                            try:
                                cat_enum = MemoryCategory(cat_s)
                            except ValueError:
                                cat_enum = MemoryCategory.FACT
                            try:
                                tier_enum = MemoryTier(tier_s)
                            except ValueError:
                                tier_enum = MemoryTier.LONG_TERM
                            saved = await asyncio.to_thread(
                                memory_coordinator.store_memory_sync,
                                content=content,
                                category=cat_enum,
                                tier=tier_enum,
                                importance=0.88,
                                source="voice_live",
                            )
                            responses.append({
                                "id": fn_id,
                                "name": fn_name,
                                "response": {"stored": bool(saved), "content": content},
                            })
                        elif fn_name == "search_indexed_files":
                            from decision_router.agents.file_agent import autonomous_file_agent

                            q_str = str(args.get("query") or "").strip()
                            try:
                                res = await asyncio.to_thread(
                                    autonomous_file_agent.resolve_file_query,
                                    prompt=q_str,
                                    query=q_str,
                                    folder_hint=args.get("folder_hint"),
                                    drive_letter=args.get("drive_letter"),
                                    file_type=args.get("file_type"),
                                    media_kind=args.get("media_kind"),
                                    date_hint=args.get("date_hint"),
                                )
                                summary = str(res.get("message") or "No matching files found.")
                                session_history.append({"role": "user", "text": q_str})
                                session_history.append({"role": "assistant", "text": summary})
                                await client_ws.send_json({
                                    "type": "action_result",
                                    "command": q_str,
                                    "text": summary,
                                    "task": res["task"].model_dump(mode="json") if res.get("task") else None,
                                })
                                responses.append({
                                    "id": fn_id,
                                    "name": fn_name,
                                    "response": {"result": summary},
                                })
                            except Exception as e:
                                logger.warning("Indexed file search failed inside Live relay: %s", e)
                                responses.append({
                                    "id": fn_id,
                                    "name": fn_name,
                                    "response": {"error": str(e)},
                                })
                        elif fn_name == "dispatch_assistant_action":
                            cmd = str(args.get("command") or "").strip()
                            try:
                                dispatch_res = await asyncio.to_thread(
                                    dispatch_fn,
                                    RouteRequest(
                                        prompt=cmd,
                                        history=list(session_history[-6:]),
                                        device_context=device_context,
                                        voice_mode=True,
                                        language_mode=language_mode,
                                        emotional_intensity=emotional_intensity,
                                    ),
                                )
                                msg_text = (dispatch_res.message or "").strip()
                                task_sum = (dispatch_res.task.result_summary or "").strip() if dispatch_res.task else ""
                                summary = msg_text if ("file://" in msg_text or not task_sum) else task_sum
                                session_history.append({"role": "user", "text": cmd})
                                session_history.append({"role": "assistant", "text": summary})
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
                        elif fn_name == "check_task_status":
                            tid = str(args.get("task_id") or "").strip()

                            def _fetch_status() -> Dict[str, Any]:
                                with httpx.Client(base_url=settings.TASK_SERVICE_URL, timeout=3.5) as c:
                                    if tid:
                                        r = c.get(f"/api/v1/tasks/{tid}")
                                        if r.status_code == 200:
                                            return {"tasks": [r.json()]}
                                    r = c.get("/api/v1/tasks")
                                    r.raise_for_status()
                                    items = r.json().get("items", [])[:5]
                                    return {
                                        "tasks": [
                                            {
                                                "id": t.get("id"),
                                                "title": t.get("title"),
                                                "status": t.get("status"),
                                                "result_summary": t.get("result_summary"),
                                                "error_message": t.get("error_message"),
                                            }
                                            for t in items
                                        ]
                                    }

                            try:
                                task_data = await asyncio.to_thread(_fetch_status)
                                responses.append({"id": fn_id, "name": fn_name, "response": task_data})
                            except Exception as e:
                                responses.append({"id": fn_id, "name": fn_name, "response": {"error": str(e)}})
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


def pcm24k_to_wav_bytes(pcm_bytes: bytes) -> bytes:
    """Wraps raw 24 kHz 16-bit mono little-endian PCM into a WAV container."""
    sample_rate = 24000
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


def build_live_readback_setup(
    *,
    model_name: str,
    voice_id: str = "bd_mix_female",
    emotion: str = "warm_neutral",
    emotional_intensity: float = 0.65,
    speed: float = 1.0,
    pitch: int = 0,
    pause_ms: int = 320,
    expressiveness: float = 0.75,
    language_mode: str = "bangla_mixed",
) -> Dict[str, Any]:
    voice_name = resolve_live_voice_name(voice_id)
    tone_hint = {
        "happy": "bright, warm, and genuinely cheerful",
        "enthusiastic": "upbeat and warmly energetic",
        "calm": "steady, reassuring, and clear",
        "empathetic": "gentle, caring, and supportive",
    }.get(emotion, "warm, friendly, and naturally conversational")
    prosody_hint = _build_prosody_guidance(
        speed=speed,
        pitch=pitch,
        pause_ms=pause_ms,
        expressiveness=expressiveness,
        emotional_intensity=emotional_intensity,
    )
    lang_hint = (
        "Use crisp natural English pronunciation."
        if language_mode == "english"
        else "Pronounce both English and Bengali smoothly and naturally."
    )
    return {
        "setup": {
            "model": f"models/{model_name}",
            "generationConfig": {
                "temperature": _live_temperature(expressiveness, emotional_intensity),
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice_name}}
                },
            },
            "systemInstruction": {
                "parts": [
                    {
                        "text": (
                            f"You are Jarvis, an expressive human-sounding voice companion. "
                            f"Speak ONLY the exact message provided by the user, word for word, "
                            f"with a {tone_hint} tone. {prosody_hint} {lang_hint} "
                            f"Never add extra words or commentary."
                        )
                    }
                ]
            },
        }
    }


async def synthesize_live_tts_stream(
    *,
    text: str,
    voice_id: str = "bd_mix_female",
    user_prompt: Optional[str] = None,
    speed: float = 1.0,
    pitch: int = 0,
    pause_ms: int = 320,
    expressiveness: float = 0.75,
    emotional_intensity: float = 0.65,
    language_mode: str = "bangla_mixed",
    live_model: Optional[str] = None,
) -> AsyncIterator[Dict[str, Any]]:
    """
    Streams natural emotional WAV audio from Gemini Live (4 Live / Live 1) with full prosody control
    (voice, speed, pitch, pause_ms, expressiveness, emotion) and accurate caching.
    """
    spoken = sanitize_text_for_speech(text)
    emotion = detect_emotion(text, user_prompt=user_prompt)
    voice_name = resolve_live_voice_name(voice_id)
    yield {"type": "meta", "emotion": emotion, "voice_id": voice_id, "total_segments": 1 if spoken else 0}
    if not spoken:
        return

    norm_model = (live_model or "auto").strip() or "auto"
    cache_key = (
        spoken,
        voice_id,
        emotion,
        round(speed, 2),
        int(pitch),
        int(pause_ms),
        round(expressiveness, 2),
        round(emotional_intensity, 2),
        language_mode,
        norm_model,
    )
    if cache_key in _LIVE_TTS_CACHE:
        _LIVE_TTS_CACHE.move_to_end(cache_key)
        for idx, cached_chunk in enumerate(_LIVE_TTS_CACHE[cache_key]):
            yield {"type": "audio_chunk", "index": idx, **cached_chunk}
        return

    async with aiohttp.ClientSession() as session:
        gemini_ws, active_model = await _connect_gemini_live(
            session,
            voice_id=voice_id,
            language_mode=language_mode,
            emotional_intensity=emotional_intensity,
            speed=speed,
            pitch=pitch,
            pause_ms=pause_ms,
            expressiveness=expressiveness,
            live_model=norm_model,
            setup_builder=lambda m: build_live_readback_setup(
                model_name=m,
                voice_id=voice_id,
                emotion=emotion,
                emotional_intensity=emotional_intensity,
                speed=speed,
                pitch=pitch,
                pause_ms=pause_ms,
                expressiveness=expressiveness,
                language_mode=language_mode,
            ),
        )
        try:
            await gemini_ws.send_str(json.dumps({
                "clientContent": {
                    "turns": [{"role": "user", "parts": [{"text": spoken}]}],
                    "turnComplete": True,
                }
            }))

            pcm_buf = bytearray()
            chunk_idx = 0
            cached_chunks: List[Dict[str, Any]] = []
            while True:
                msg = await asyncio.wait_for(gemini_ws.receive(), timeout=12.0)
                if msg.type in (aiohttp.WSMsgType.CLOSE, aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                    break
                if msg.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                    continue
                raw_str = msg.data if isinstance(msg.data, str) else msg.data.decode("utf-8", errors="ignore")
                data = json.loads(raw_str)
                sc = data.get("serverContent") or {}
                for part in (sc.get("modelTurn") or {}).get("parts", []):
                    inline = part.get("inlineData")
                    if inline and inline.get("data"):
                        pcm_buf.extend(base64.b64decode(inline["data"]))
                        # Keep normal replies in one single uninterrupted WAV buffer
                        # (15s = 720,000 bytes @ 24kHz PCM16) so audioplayers never
                        # inserts mid-sentence gaps between chunks.
                        if len(pcm_buf) >= 720000:
                            processed = apply_pcm24k_prosody(
                                bytes(pcm_buf),
                                speed=speed,
                                pitch=pitch,
                                expressiveness=expressiveness,
                            )
                            processed = adjust_pcm24k_pauses(processed, pause_ms=pause_ms)
                            wav_b64 = base64.b64encode(pcm24k_to_wav_bytes(processed)).decode("ascii")
                            pcm_buf.clear()
                            payload = {
                                "text": spoken if chunk_idx == 0 else "",
                                "voice_used": f"{active_model}/{voice_name}",
                                "pause_after_ms": 0,
                                "audio_base64": wav_b64,
                            }
                            cached_chunks.append(payload)
                            yield {"type": "audio_chunk", "index": chunk_idx, **payload}
                            chunk_idx += 1

                if sc.get("turnComplete"):
                    if pcm_buf:
                        processed = apply_pcm24k_prosody(
                            bytes(pcm_buf),
                            speed=speed,
                            pitch=pitch,
                            expressiveness=expressiveness,
                        )
                        processed = adjust_pcm24k_pauses(processed, pause_ms=pause_ms)
                        wav_b64 = base64.b64encode(pcm24k_to_wav_bytes(processed)).decode("ascii")
                        pcm_buf.clear()
                        payload = {
                            "text": spoken if chunk_idx == 0 else "",
                            "voice_used": f"{active_model}/{voice_name}",
                            "pause_after_ms": 0,
                            "audio_base64": wav_b64,
                        }
                        cached_chunks.append(payload)
                        yield {"type": "audio_chunk", "index": chunk_idx, **payload}
                    break

            if cached_chunks:
                _LIVE_TTS_CACHE[cache_key] = cached_chunks
                _LIVE_TTS_CACHE.move_to_end(cache_key)
                if len(_LIVE_TTS_CACHE) > _LIVE_TTS_CACHE_MAX:
                    _LIVE_TTS_CACHE.popitem(last=False)
        finally:
            if not gemini_ws.closed:
                await gemini_ws.close()
