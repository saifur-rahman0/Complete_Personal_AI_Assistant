from unittest.mock import AsyncMock, patch
from fastapi.testclient import TestClient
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
