from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
import time
import pytest

from decision_router.main import create_app
from decision_router.voice.engine import (
    VoiceSynthesisResponse,
    SpeechSegmentOut,
    detect_emotion,
    prepare_speech_segments,
    sanitize_text_for_speech,
)


@pytest.fixture
def client():
    return TestClient(create_app())


def test_detect_emotion_categories():
    assert detect_emotion("Congratulations! Your build completed with great success.") == "happy"
    assert detect_emotion("I'm really sorry you're feeling stressed about that error.") == "empathetic"
    assert detect_emotion("Let's walk through the architecture carefully step by step.") == "calm"
    assert detect_emotion("How can I help you today?") == "warm_neutral"


def test_sanitize_and_chunk_bangla_english_mixed():
    text = (
        "আমি আপনার [Resume.pdf](file:///C:/Users/Test/Resume.pdf) খুঁজে পেয়েছি! "
        "Your **Downloads** folder looks clean now."
    )
    cleaned = sanitize_text_for_speech(text)
    assert "file:///" not in cleaned
    assert "**" not in cleaned
    assert "Resume.pdf" in cleaned

    segments = prepare_speech_segments(text, base_pause_ms=300, emotion="happy")
    assert len(segments) == 2
    assert segments[0]["has_bengali"] is True
    assert segments[1]["has_bengali"] is False
    assert segments[0]["pause_after_ms"] > 0
    assert segments[1]["pause_after_ms"] == 0


def test_voice_endpoints(client):
    res = client.get("/api/v1/router/voice/voices")
    assert res.status_code == 200
    voices = res.json()
    ids = {v["id"] for v in voices}
    assert "bd_mix_female" in ids
    assert "bd_mix_male" in ids

    mock_response = VoiceSynthesisResponse(
        emotion="happy",
        voice_id="bd_mix_female",
        segments=[
            SpeechSegmentOut(
                text="Hello friend.",
                voice_used="en-IN-NeerjaExpressiveNeural",
                pause_after_ms=300,
                audio_base64="SUQzAw==",
            )
        ],
    )
    with patch("decision_router.api.routes.voice.voice_engine.synthesize", new=AsyncMock(return_value=mock_response)):
        synth = client.post(
            "/api/v1/router/voice/synthesize",
            json={"text": "Hello friend.", "voice_id": "bd_mix_female", "speed": 1.0},
        )
        assert synth.status_code == 200
        data = synth.json()
        assert data["emotion"] == "happy"
        assert len(data["segments"]) == 1
        assert data["segments"][0]["audio_base64"] == "SUQzAw=="

    with patch(
        "decision_router.api.routes.voice.llm_extractor.transcribe_audio_with_gemini",
        return_value={"text": "আমার Downloads folder দেখাও", "language": "mixed", "emotion": "neutral"},
    ):
        stt = client.post(
            "/api/v1/router/voice/transcribe",
            json={"audio_base64": "UklGRgAA", "mime_type": "audio/wav"},
        )
        assert stt.status_code == 200
        assert stt.json()["language"] == "mixed"


def test_live_relay_setup_payload_and_voice_mapping():
    from decision_router.voice.live_relay import build_live_setup_payload, resolve_live_voice_name

    assert resolve_live_voice_name("bd_mix_female") == "Aoede"
    assert resolve_live_voice_name("bd_mix_male") == "Charon"

    payload = build_live_setup_payload(
        model_name="gemini-4-live",
        voice_id="bd_mix_female",
        language_mode="bangla_mixed",
        emotional_intensity=0.85,
    )
    setup = payload["setup"]
    assert setup["model"] == "models/gemini-4-live"
    assert setup["generationConfig"]["responseModalities"] == ["AUDIO"]
    assert setup["generationConfig"]["speechConfig"]["voiceConfig"]["prebuiltVoiceConfig"]["voiceName"] == "Aoede"
    assert "dispatch_assistant_action" in str(setup["tools"])


def test_self_echo_guard_gating_barge_in_and_transcript_suppression():
    import struct
    from decision_router.voice.echo_guard import SelfEchoGuard, compute_pcm16_rms

    quiet_pcm = struct.pack("<64h", *([200] * 64))     # RMS ~ 0.006
    loud_pcm = struct.pack("<64h", *([12000] * 64))    # RMS ~ 0.366
    assert compute_pcm16_rms(quiet_pcm) < 0.02
    assert compute_pcm16_rms(loud_pcm) > 0.25

    guard = SelfEchoGuard(
        tail_guard_ms=450,
        barge_in_threshold=0.14,
        barge_in_confirm_frames=3,
        transcript_window_ms=2500,
    )

    # 1. Idle -> frames pass immediately
    assert guard.should_drop_mic_frame(quiet_pcm, now_ms=1000.0) == (False, False)

    # 2. While AI speaks -> quiet bleed dropped; 1-2 loud pops dropped; 3rd loud triggers barge-in
    guard.mark_ai_speaking()
    guard.mark_ai_transcript("I have checked your Downloads folder and found three PDF files.")
    assert guard.should_drop_mic_frame(quiet_pcm, now_ms=1100.0) == (True, False)
    assert guard.should_drop_mic_frame(loud_pcm, now_ms=1120.0) == (True, False)
    assert guard.should_drop_mic_frame(loud_pcm, now_ms=1140.0) == (True, False)
    assert guard.should_drop_mic_frame(loud_pcm, now_ms=1160.0) == (False, True)
    assert guard.barge_ins == 1
    assert guard.ai_speaking is False

    # 3. Tail guard suppresses room echo right after AI stops
    guard.mark_ai_speaking()
    guard.mark_ai_stopped(now_ms=2000.0)
    assert guard.should_drop_mic_frame(quiet_pcm, now_ms=2200.0) == (True, False)
    assert guard.should_drop_mic_frame(quiet_pcm, now_ms=2600.0) == (False, False)

    # 4. Transcript echo guard blocks speaker bleed during tail window, allows genuine user reply
    assert guard.is_echo_transcript("checked your downloads folder and found three pdf", now_ms=2400.0) is True
    assert guard.is_echo_transcript("please open the second file now", now_ms=2400.0) is False
    # After transcript_window_ms expires, even repeating AI text is allowed
    assert guard.is_echo_transcript("checked your downloads folder and found three pdf", now_ms=5000.0) is False

    snap = guard.snapshot()
    assert snap["dropped_frames"] >= 4
    assert snap["dropped_transcripts"] == 1


def test_fallback_audio_pipeline_and_capabilities_endpoint(client):
    from decision_router.voice.fallback_audio import FallbackAudioPipeline, pcm16k_to_wav_bytes

    wav = pcm16k_to_wav_bytes(b"\x00\x00" * 160)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    assert len(wav) == 44 + 320

    pipe = FallbackAudioPipeline()
    caps = pipe.probe_capabilities()
    assert "stt_ladder" in caps
    assert "tts_ladder" in caps
    assert "voice_live_ladder" in caps
    assert isinstance(caps["voice_live_ladder"], list)

    res = client.get("/api/v1/router/voice/capabilities")
    assert res.status_code == 200
    body = res.json()
    assert "stt_ladder" in body
    assert "tts_ladder" in body
    assert "local:stt+ollama+tts" in body["voice_live_ladder"]


def test_live_relay_ws_bidirectional_and_tool_call(client):
    import base64
    import json
    import aiohttp
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    pcm_sample = b"\x01\x02\x03\x04"

    class _FakeGeminiWs:
        def __init__(self):
            self.closed = False
            self.sent = []
            self._msgs = [
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "voiceActivity": {"type": "ACTIVITY_START"},
                    }),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "serverContent": {
                            "inputTranscription": {"text": "Find my PDFs"},
                            "outputTranscription": {"text": "Checking now!"},
                            "modelTurn": {
                                "parts": [
                                    {
                                        "inlineData": {
                                            "mimeType": "audio/pcm;rate=24000",
                                            "data": base64.b64encode(pcm_sample).decode("ascii"),
                                        }
                                    }
                                ]
                            },
                        }
                    }),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "toolCall": {
                            "functionCalls": [
                                {
                                    "id": "call-1",
                                    "name": "dispatch_assistant_action",
                                    "args": {"command": "Find all PDFs in Downloads"},
                                }
                            ]
                        }
                    }),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "serverContent": {
                            "interrupted": True,
                            "turnComplete": True,
                        }
                    }),
                ),
            ]

        async def send_str(self, payload: str):
            self.sent.append(json.loads(payload))

        async def close(self):
            self.closed = True

        def __aiter__(self):
            return self

        async def __anext__(self):
            import asyncio
            if not self._msgs:
                raise StopAsyncIteration
            await asyncio.sleep(0.02)
            return self._msgs.pop(0)

    fake_ws = _FakeGeminiWs()
    mock_dispatch_res = MagicMock()
    mock_dispatch_res.message = "Found 2 PDF files in Downloads."
    mock_dispatch_res.task = None
    mock_dispatch_res.decision.model_dump.return_value = {"intent": "file_management"}

    async def _fake_connect(*args, **kwargs):
        return fake_ws, "gemini-4-live"

    with patch("decision_router.voice.live_relay._connect_gemini_live", side_effect=_fake_connect):
        with patch("decision_router.api.routes.voice.dispatch_prompt", return_value=mock_dispatch_res):
            with client.websocket_connect("/api/v1/router/voice/ws/live?voice_id=bd_mix_female") as ws:
                ready = ws.receive_json()
                assert ready == {
                    "type": "ready",
                    "model": "gemini-4-live",
                    "voice_name": "Aoede",
                    "echo_guard": True,
                }

                ws.send_bytes(b"\x10\x20\x30\x40")

                seen_types = []
                seen_binary = []
                for _ in range(8):
                    msg = ws.receive()
                    if msg.get("bytes"):
                        seen_binary.append(msg["bytes"])
                    elif msg.get("text"):
                        ev = json.loads(msg["text"])
                        seen_types.append(ev["type"])
                        if ev["type"] == "turn_complete":
                            break

                assert seen_binary == [pcm_sample]
                assert "voice_activity" in seen_types
                assert "input_transcript" in seen_types
                assert "output_transcript" in seen_types
                assert "action_result" in seen_types
                assert "interrupted" in seen_types
                assert "turn_complete" in seen_types
                assert any(
                    "realtimeInput" in s and s["realtimeInput"].get("audio", {}).get("mimeType") == "audio/pcm;rate=16000"
                    for s in fake_ws.sent
                )
                assert all("mediaChunks" not in (s.get("realtimeInput") or {}) for s in fake_ws.sent)
                assert any("toolResponse" in s for s in fake_ws.sent)


def test_synthesize_stream_uses_live_voice_and_falls_back_to_edge(client):
    async def _fake_live_stream(*args, **kwargs):
        yield {"type": "meta", "emotion": "happy", "voice_id": "bd_mix_female", "total_segments": 1}
        yield {
            "type": "audio_chunk",
            "index": 0,
            "text": "Hello!",
            "voice_used": "gemini-4-live/Aoede",
            "pause_after_ms": 0,
            "audio_base64": "UklGRg==",
        }

    with patch("decision_router.config.settings.GEMINI_API_KEY", "test-key"):
        with patch("decision_router.api.routes.voice.synthesize_live_tts_stream", side_effect=_fake_live_stream):
            res = client.post(
                "/api/v1/router/voice/synthesize/stream",
                json={"text": "Hello!", "voice_id": "bd_mix_female", "use_live_voice": True},
            )
            assert res.status_code == 200
            lines = [line for line in res.text.strip().splitlines() if line]
            assert any("gemini-4-live/Aoede" in ln for ln in lines)

    async def _failing_live(*args, **kwargs):
        raise RuntimeError("Live quota reached")
        yield  # pragma: no cover

    async def _edge_stream(*args, **kwargs):
        yield {"type": "meta", "emotion": "warm_neutral", "voice_id": "bd_mix_female", "total_segments": 1}
        yield {
            "type": "audio_chunk",
            "index": 0,
            "text": "Hello!",
            "voice_used": "en-IN-NeerjaNeural",
            "pause_after_ms": 0,
            "audio_base64": "SUQzAw==",
        }

    with patch("decision_router.config.settings.GEMINI_API_KEY", "test-key"):
        with patch("decision_router.api.routes.voice.synthesize_live_tts_stream", side_effect=_failing_live):
            with patch("decision_router.api.routes.voice.voice_engine.synthesize_stream", side_effect=_edge_stream):
                res = client.post(
                    "/api/v1/router/voice/synthesize/stream",
                    json={"text": "Hello!", "voice_id": "bd_mix_female", "use_live_voice": True},
                )
                assert res.status_code == 200
                assert "en-IN-NeerjaNeural" in res.text


def test_synthesize_live_tts_stream_keeps_multi_chunk_reply_in_single_wav():
    import asyncio
    import base64
    import json
    import aiohttp
    from types import SimpleNamespace
    from decision_router.voice.live_relay import _LIVE_TTS_CACHE, synthesize_live_tts_stream

    _LIVE_TTS_CACHE.clear()
    # Two chunks totaling 260,000 bytes (~5.4s @ 24kHz PCM16) > old 192KB split threshold
    chunk_a = b"\x01\x02" * 65000
    chunk_b = b"\x03\x04" * 65000

    class _FakeTtsWs:
        def __init__(self):
            self.closed = False
            self._msgs = [
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "serverContent": {
                            "modelTurn": {
                                "parts": [{"inlineData": {"data": base64.b64encode(chunk_a).decode("ascii")}}]
                            }
                        }
                    }),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "serverContent": {
                            "modelTurn": {
                                "parts": [{"inlineData": {"data": base64.b64encode(chunk_b).decode("ascii")}}]
                            },
                            "turnComplete": True,
                        }
                    }),
                ),
            ]

        async def send_str(self, payload: str):
            return None

        async def close(self):
            self.closed = True

        async def receive(self):
            if not self._msgs:
                raise RuntimeError("EOF")
            return self._msgs.pop(0)

    async def _fake_connect(*args, **kwargs):
        return _FakeTtsWs(), "gemini-4-live"

    async def _collect():
        events = []
        with patch("decision_router.voice.live_relay._connect_gemini_live", side_effect=_fake_connect):
            async for ev in synthesize_live_tts_stream(
                text="This is a five second uninterrupted test reply.",
                voice_id="bd_mix_female",
            ):
                events.append(ev)
        return events

    events = asyncio.run(_collect())
    audio_chunks = [e for e in events if e.get("type") == "audio_chunk"]
    assert len(audio_chunks) == 1
    decoded = base64.b64decode(audio_chunks[0]["audio_base64"])
    assert decoded[:4] == b"RIFF"
    assert len(decoded) == 44 + len(chunk_a) + len(chunk_b)


def test_pcm_dsp_prosody_distinct_voices_and_cache_sensitivity():
    import asyncio
    import base64
    import json
    import math
    import struct
    import aiohttp
    from types import SimpleNamespace
    from decision_router.voice.engine import VOICE_PROFILES
    from decision_router.voice.live_relay import (
        LIVE_VOICE_MAP,
        _LIVE_TTS_CACHE,
        synthesize_live_tts_stream,
    )
    from decision_router.voice.pcm_dsp import adjust_pcm24k_pauses, apply_pcm24k_prosody

    # Every profile maps to a unique Gemini Live prebuilt voice
    mapped = [LIVE_VOICE_MAP[vid] for vid in VOICE_PROFILES]
    assert len(mapped) == len(set(mapped)) == len(VOICE_PROFILES)

    # 1.0 second 220 Hz sine wave @ 24kHz PCM16
    tone = struct.pack("<24000h", *(int(8000 * math.sin(2 * math.pi * 220 * i / 24000)) for i in range(24000)))
    faster = apply_pcm24k_prosody(tone, speed=1.35, pitch=0)
    slower = apply_pcm24k_prosody(tone, speed=0.75, pitch=0)
    pitched = apply_pcm24k_prosody(tone, speed=1.0, pitch=12)
    vivid = apply_pcm24k_prosody(tone, speed=1.0, pitch=0, expressiveness=1.0)
    calm = apply_pcm24k_prosody(tone, speed=1.0, pitch=0, expressiveness=0.1)
    assert len(faster) < len(tone) * 0.85
    assert len(slower) > len(tone) * 1.2
    assert abs(len(pitched) - len(tone)) < len(tone) * 0.08
    assert pitched != tone
    assert vivid != tone and calm != tone and vivid != calm

    # Pause resizing shrinks or expands internal silence gaps deterministically
    speech_half = struct.pack("<7200h", *(int(6000 * math.sin(2 * math.pi * 300 * i / 24000)) for i in range(7200)))  # 300ms
    gap_240ms = b"\x00\x00" * 5760  # 240ms internal pause
    two_sentence_pcm = speech_half + gap_240ms + speech_half
    short_pause = adjust_pcm24k_pauses(two_sentence_pcm, pause_ms=100)
    long_pause = adjust_pcm24k_pauses(two_sentence_pcm, pause_ms=900)
    assert len(short_pause) < len(two_sentence_pcm) - 4000
    assert len(long_pause) > len(two_sentence_pcm) + 25000

    # Cache key must vary when speed/pitch change
    _LIVE_TTS_CACHE.clear()
    calls = 0

    class _FakeWs:
        closed = False

        async def send_str(self, _):
            return None

        async def close(self):
            self.closed = True

        async def receive(self):
            return SimpleNamespace(
                type=aiohttp.WSMsgType.TEXT,
                data=json.dumps({
                    "serverContent": {
                        "modelTurn": {"parts": [{"inlineData": {"data": base64.b64encode(tone[:4800]).decode("ascii")}}]},
                        "turnComplete": True,
                    }
                }),
            )

    async def _fake_connect(*args, **kwargs):
        nonlocal calls
        calls += 1
        return _FakeWs(), "gemini-4-live"

    async def _run(spd: float, pt: int):
        with patch("decision_router.voice.live_relay._connect_gemini_live", side_effect=_fake_connect):
            return [e async for e in synthesize_live_tts_stream(text="Testing voice sliders.", speed=spd, pitch=pt)]

    asyncio.run(_run(1.0, 0))
    asyncio.run(_run(1.3, 8))
    assert calls == 2


def test_candidate_live_models_includes_live_1_alongside_4_live():
    from decision_router.voice.live_relay import _candidate_live_models

    default_order = _candidate_live_models()
    assert "gemini-4-live" in default_order
    assert "gemini-live-1" in default_order
    assert len(default_order) == len(set(default_order))

    prefer_live_1 = _candidate_live_models("gemini-live-1")
    assert prefer_live_1[0] == "gemini-live-1"
    assert "gemini-4-live" in prefer_live_1
    assert len(prefer_live_1) == len(set(prefer_live_1))

    prefer_4_live = _candidate_live_models("gemini-4-live")
    assert prefer_4_live[0] == "gemini-4-live"
    assert "gemini-live-1" in prefer_4_live


def test_live_expressive_voice_skills_tools_and_character_profile():
    from pathlib import Path
    import json
    from contracts.companion import CharacterMood, CharacterProfile
    from decision_router.classifiers.llm_extractor import build_chat_system_prompt
    from decision_router.voice.live_relay import (
        _live_temperature,
        build_live_setup_payload,
        resolve_live_voice_name,
    )

    assert resolve_live_voice_name("bd_mix_female") == "Aoede"
    assert resolve_live_voice_name("en_bd_female") == "Leda"
    assert 0.95 <= _live_temperature(0.9, 0.8) <= 1.10
    assert 0.95 <= _live_temperature(1.0, 1.0) <= 1.10

    payload = build_live_setup_payload(
        model_name="gemini-4-live",
        voice_id="bd_mix_female",
        language_mode="bangla_mixed",
        emotional_intensity=0.85,
        expressiveness=0.9,
    )
    setup = payload["setup"]
    assert 0.95 <= setup["generationConfig"]["temperature"] <= 1.10
    sys_text = setup["systemInstruction"]["parts"][0]["text"]
    assert "তুমি/তোমার" in sys_text
    assert "Capabilities & Honesty Playbook" in sys_text
    assert "Available Skills" in sys_text
    assert "daily_digest" in sys_text
    assert "find_media_episode" in sys_text
    assert "organize_downloads" in sys_text

    tool_names = {
        fn["name"]
        for t in setup["tools"]
        for fn in t.get("functionDeclarations", [])
    }
    assert {"activate_skill", "copy_files", "create_folder", "search_indexed_files", "check_task_status", "dispatch_assistant_action"}.issubset(tool_names)

    chat_prompt = build_chat_system_prompt(language_mode="bangla_mixed")
    assert "Available Skills" in chat_prompt

    profile_path = Path(__file__).resolve().parents[1] / "data" / "character_profile.json"
    profile = CharacterProfile(**json.loads(profile_path.read_text(encoding="utf-8")))
    assert profile.mood == CharacterMood.WARM
    assert profile.warmth == 0.92
    assert profile.playfulness == 0.78
    assert "Bangla/Banglish" in profile.custom_persona


def test_live_relay_bypasses_dsp_and_handles_new_tools(client):
    import asyncio
    import base64
    import json
    import aiohttp
    from types import SimpleNamespace
    from unittest.mock import MagicMock
    from contracts.router.models import IntentType, RouteDecision
    from contracts.tasks.models import TaskPriority, TaskResponse, TaskStatus, TaskTargetDevice
    from decision_router.api.routes.route import DispatchResponse

    pcm_sample = b"\x01\x02" * 4000

    class _FakeGeminiWs:
        def __init__(self):
            self.closed = False
            self.sent = []
            self._msgs = [
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "serverContent": {
                            "modelTurn": {
                                "parts": [
                                    {
                                        "inlineData": {
                                            "mimeType": "audio/pcm;rate=24000",
                                            "data": base64.b64encode(pcm_sample).decode("ascii"),
                                        }
                                    }
                                ]
                            }
                        }
                    }),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({
                        "toolCall": {
                            "functionCalls": [
                                {"id": "sk-1", "name": "activate_skill", "args": {"name": "daily_digest"}},
                                {"id": "cf-1", "name": "create_folder", "args": {"directory_path": "F:\\Saifur"}},
                                {"id": "cp-1", "name": "copy_files", "args": {"directory_path": "C:\\Users\\Test\\Downloads", "pattern": "*.mp4", "destination_path": "F:\\Saifur"}},
                            ]
                        }
                    }),
                ),
                SimpleNamespace(
                    type=aiohttp.WSMsgType.TEXT,
                    data=json.dumps({"serverContent": {"turnComplete": True}}),
                ),
            ]

        async def send_str(self, payload: str):
            self.sent.append(json.loads(payload))

        async def close(self):
            self.closed = True

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self._msgs:
                await asyncio.Event().wait()  # an idle connection stays open
            return self._msgs.pop(0)

    fake_ws = _FakeGeminiWs()
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    fake_task = TaskResponse(
        id="t-copy-1",
        title="File Action: Copy File",
        description="Copy videos",
        target_device=TaskTargetDevice.WINDOWS,
        priority=TaskPriority.NORMAL,
        status=TaskStatus.COMPLETED,
        payload={"action": "copy_file"},
        result_summary="Copied 2 file(s) to F:\\Saifur",
        created_at=now,
        updated_at=now,
    )
    fake_dispatch = DispatchResponse(
        decision=RouteDecision(intent=IntentType.FILE_MANAGEMENT, confidence=0.98, target_service="windows-agent"),
        task=fake_task,
        message="Copied 2 file(s) to F:\\Saifur",
    )

    with (
        patch("decision_router.voice.live_relay._connect_gemini_live", new=AsyncMock(return_value=(fake_ws, "gemini-4-live"))),
        patch("decision_router.voice.live_relay.apply_pcm24k_prosody", side_effect=AssertionError("DSP must not run in Live session")),
        patch("decision_router.api.routes.route._execute_single_decision", return_value=fake_dispatch) as mock_exec,
    ):
        with client.websocket_connect("/api/v1/router/voice/ws/live?speed=1.3&pitch=8&expressiveness=1.0") as ws:
            ready = ws.receive_json()
            assert ready["type"] == "ready"
            audio_out = ws.receive_bytes()
            assert audio_out == pcm_sample
            # Tools run beside the conversation, so their results may arrive before or after the turn ends.
            events = [ws.receive_json()["type"] for _ in range(3)]
            assert sorted(events) == ["action_result", "action_result", "turn_complete"]
            deadline = time.monotonic() + 3
            while not any("toolResponse" in f for f in fake_ws.sent) and time.monotonic() < deadline:
                time.sleep(0.01)

    assert mock_exec.call_count == 2
    tool_res_frames = [f for f in fake_ws.sent if "toolResponse" in f]
    assert len(tool_res_frames) == 1
    fn_res = {r["name"]: r["response"] for r in tool_res_frames[0]["toolResponse"]["functionResponses"]}
    assert fn_res["activate_skill"]["found"] is True
    assert fn_res["create_folder"]["status"] == "completed"
    assert fn_res["copy_files"]["status"] == "completed"


def test_proactive_alert_does_not_persist_concerned_mood(client):
    from contracts.companion import CharacterMood, DeviceActivitySnapshot
    from decision_router.agents.orchestrator import character_store
    from decision_router.api.routes import agents as agents_route

    agents_route._LAST_REASON_CHECKIN_AT.clear()
    character_store.set_mood(CharacterMood.WARM)
    snap = DeviceActivitySnapshot(
        device_id="windows-test",
        cpu_percent=99.0,
        ram_percent=80.0,
        battery_percent=10,
        is_charging=False,
        continuous_active_minutes=10.0,
    )
    with (
        patch("decision_router.api.routes.agents.llm_extractor.generate_chat_response", return_value="CPU একটু বেশি চলছে, খেয়াল রেখো!"),
        patch("decision_router.api.routes.agents.agent_orchestrator.push_gateway_event"),
    ):
        res = client.post(
            "/api/v1/router/proactive/evaluate",
            json={"snapshot": snap.model_dump(mode="json"), "recent_checkin_minutes_ago": 999},
        )
    assert res.status_code == 200
    body = res.json()
    assert body["triggered"] is True
    assert body["mood"] == "concerned"
    # Persistent character profile mood must stay warm, never locked to concerned.
    assert character_store.get().mood == CharacterMood.WARM


