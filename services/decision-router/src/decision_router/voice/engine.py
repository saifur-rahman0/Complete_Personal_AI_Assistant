import asyncio
import base64
from collections import OrderedDict
import logging
import re
from typing import Any, AsyncIterator, Dict, List, Optional, Tuple
from pydantic import BaseModel, Field

logger = logging.getLogger("decision_router.voice")


class VoiceProfile(BaseModel):
    id: str
    label: str
    accent: str
    gender: str
    primary_voice: str
    english_fallback_voice: Optional[str] = None
    description: str


VOICE_PROFILES: Dict[str, VoiceProfile] = {
    "bd_mix_female": VoiceProfile(
        id="bd_mix_female",
        label="Tanishaa + Neerja (Fast Bangla & BD English Mix)",
        accent="Natural Bangladeshi English & Bangla",
        gender="Female",
        primary_voice="bn-IN-TanishaaNeural",
        english_fallback_voice="en-IN-NeerjaNeural",
        description="Fast, warm female companion voice that speaks Bangla and South Asian English naturally.",
    ),
    "bd_mix_male": VoiceProfile(
        id="bd_mix_male",
        label="Bashkar + Prabhat (Fast Bangla & BD English Mix)",
        accent="Natural Bangladeshi English & Bangla",
        gender="Male",
        primary_voice="bn-IN-BashkarNeural",
        english_fallback_voice="en-IN-PrabhatNeural",
        description="Fast, calm male companion voice for mixed Bangla and English conversations.",
    ),
    "bd_female_warm": VoiceProfile(
        id="bd_female_warm",
        label="Nabanita (Bangladeshi Bangla & EN)",
        accent="Bangladeshi",
        gender="Female",
        primary_voice="bn-BD-NabanitaNeural",
        description="Native Bangladeshi voice handling Bangla and embedded English words smoothly.",
    ),
    "bd_male_calm": VoiceProfile(
        id="bd_male_calm",
        label="Pradeep (Bangladeshi Bangla & EN)",
        accent="Bangladeshi",
        gender="Male",
        primary_voice="bn-BD-PradeepNeural",
        description="Native Bangladeshi male voice with steady conversational pacing.",
    ),
    "en_bd_female": VoiceProfile(
        id="en_bd_female",
        label="Neerja (Fast South Asian English)",
        accent="South Asian English",
        gender="Female",
        primary_voice="en-IN-NeerjaNeural",
        description="Fast, friendly English companion voice.",
    ),
    "en_bd_male": VoiceProfile(
        id="en_bd_male",
        label="Prabhat (South Asian English)",
        accent="South Asian English",
        gender="Male",
        primary_voice="en-IN-PrabhatNeural",
        description="Clear, reassuring male South Asian English voice.",
    ),
    "intl_ava": VoiceProfile(
        id="intl_ava",
        label="Ava (Multilingual Caring Female)",
        accent="Natural Multilingual",
        gender="Female",
        primary_voice="en-US-AvaMultilingualNeural",
        description="Expressive, caring conversational companion voice.",
    ),
    "intl_andrew": VoiceProfile(
        id="intl_andrew",
        label="Andrew (Multilingual Warm Male)",
        accent="Natural Multilingual",
        gender="Male",
        primary_voice="en-US-AndrewMultilingualNeural",
        description="Warm, confident, authentic conversational male voice.",
    ),
}


class VoiceSynthesisRequest(BaseModel):
    text: str = Field(..., min_length=1, max_length=4000)
    user_prompt: Optional[str] = Field(default=None, description="Original user message for emotional context")
    voice_id: str = Field(default="bd_mix_female")
    speed: float = Field(default=1.0, ge=0.7, le=1.4)
    pitch: int = Field(default=0, ge=-15, le=15, description="Pitch shift in Hz")
    volume: float = Field(default=1.0, ge=0.0, le=1.0)
    pause_ms: int = Field(default=320, ge=80, le=1200, description="Pause between sentences in ms")
    expressiveness: float = Field(default=0.7, ge=0.0, le=1.0)
    emotional_intensity: float = Field(default=0.65, ge=0.0, le=1.0)
    mix_bangla_english: bool = Field(default=True)
    language_mode: str = Field(default="bangla_mixed")
    use_live_voice: bool = Field(default=True)
    live_model: str = Field(default="auto")


class SpeechSegmentOut(BaseModel):
    text: str
    voice_used: str
    pause_after_ms: int
    audio_base64: str


class VoiceSynthesisResponse(BaseModel):
    emotion: str
    voice_id: str
    segments: List[SpeechSegmentOut]


_EMPATHETIC_WORDS = {
    "sorry", "unfortunately", "upset", "sad", "stressed", "worried", "tired",
    "frustrated", "failed", "error", "hard time", "দুঃখিত", "কষ্ট", "চিন্তা", "মন খারাপ",
}
_HAPPY_WORDS = {
    "great", "awesome", "congrats", "congratulations", "happy", "glad", "done",
    "success", "completed", "good news", "wonderful", "দারুণ", "অভিনন্দন", "খুশি", "ভালো",
}
_ENTHUSIASTIC_WORDS = {
    "exciting", "amazing", "incredible", "breakthrough", "interesting", "cool", "love",
    "fascinating", "অসাধারণ", "চমৎকার",
}
_CALM_WORDS = {
    "explain", "step by step", "architecture", "carefully", "because", "therefore",
    "remember", "let's break", "বুঝিয়ে", "শান্ত", "ধীরে",
}

_BENGALI_CHAR_RE = re.compile(r"[\u0980-\u09FF]")


def detect_emotion(text: str, user_prompt: Optional[str] = None) -> str:
    """Detects natural, context-aware conversational emotion without exaggerated swings."""
    combined = f"{user_prompt or ''} {text}".lower()
    if any(w in combined for w in _EMPATHETIC_WORDS):
        return "empathetic"
    if any(w in combined for w in _ENTHUSIASTIC_WORDS) or text.count("!") >= 2:
        return "enthusiastic"
    if any(w in combined for w in _HAPPY_WORDS):
        return "happy"
    if any(w in combined for w in _CALM_WORDS) or len(text) > 260:
        return "calm"
    return "warm_neutral"


def sanitize_text_for_speech(text: str) -> str:
    """Converts markdown/chat artifacts into clean spoken phrasing so TTS never reads syntax aloud."""
    if not text:
        return ""

    # Summarize bulky file listing responses into a natural spoken sentence
    links = re.findall(r"\[([^\]]+)\]\((?:file:///)?([^\)]+)\)", text)
    if len(links) > 4:
        first_names = ", ".join(name for name, _ in links[:3])
        folder_match = re.search(r"in\s+\*\*([^*]+)\*\*", text)
        folder_name = folder_match.group(1).split("\\")[-1].split("/")[-1] if folder_match else "that folder"
        return (
            f"I found {len(links)} matching files in {folder_name}. "
            f"The top ones are {first_names}. You can click any card on screen to open them."
        )

    cleaned = text
    # Replace markdown links [label](url) with just label
    cleaned = re.sub(r"\[([^\]]+)\]\([^\)]+\)", r"\1", cleaned)
    # Remove raw URLs
    cleaned = re.sub(r"https?://\S+", "", cleaned)
    # Remove code blocks
    cleaned = re.sub(r"```[\s\S]*?```", " I've shown the code details on your screen. ", cleaned)
    # Strip markdown formatting markers and bullet symbols
    cleaned = cleaned.replace("**", "").replace("__", "").replace("`", "")
    cleaned = re.sub(r"^[\s•\-*#]+", "", cleaned, flags=re.MULTILINE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned


def prepare_speech_segments(
    text: str,
    base_pause_ms: int = 320,
    emotion: str = "warm_neutral",
) -> List[Dict[str, Any]]:
    """Splits text into natural spoken sentences with realistic trailing pauses and script detection."""
    spoken = sanitize_text_for_speech(text)
    if not spoken:
        return []

    # Split on sentence-ending punctuation (English . ! ? and Bengali dari ।)
    raw_parts = re.split(r"(?<=[.!?।])\s+|\n+", spoken)
    segments: List[Dict[str, Any]] = []

    emotion_pause_factor = {
        "empathetic": 1.25,
        "calm": 1.15,
        "warm_neutral": 1.0,
        "happy": 0.95,
        "enthusiastic": 0.90,
    }.get(emotion, 1.0)

    for idx, part in enumerate(raw_parts):
        chunk = part.strip()
        if not chunk or not re.search(r"[A-Za-z0-9\u0980-\u09FF]", chunk):
            continue

        has_bengali = bool(_BENGALI_CHAR_RE.search(chunk))
        is_last = idx == len(raw_parts) - 1

        if is_last:
            pause_after = 0
        elif chunk.endswith(("?", "!")):
            pause_after = int(base_pause_ms * emotion_pause_factor * 1.15)
        elif "..." in chunk or chunk.endswith((":", ";")):
            pause_after = int(base_pause_ms * emotion_pause_factor * 1.2)
        else:
            pause_after = int(base_pause_ms * emotion_pause_factor)

        segments.append({
            "text": chunk,
            "has_bengali": has_bengali,
            "pause_after_ms": max(0, min(pause_after, 1400)),
        })

    return segments


class VoiceEngine:
    """Synthesizes natural, emotion-modulated speech via Edge Neural TTS with coalescing & LRU cache."""

    def __init__(self, max_cache_items: int = 160) -> None:
        self._cache: "OrderedDict[Tuple[str, str, str, str, str], str]" = OrderedDict()
        self._max_cache_items = max_cache_items

    @staticmethod
    def _coalesce_segments(segments: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Merges adjacent same-script sentences after the first sentence so TTS avoids
        opening 4-6 separate WebSockets. Keeps short replies in 1 call (~1.2s) and
        longer replies in <=2-3 chunks so Sentence #1 begins speaking immediately.
        """
        if len(segments) <= 1:
            return segments

        total_chars = sum(len(s["text"]) for s in segments)
        # If short overall (<= 180 chars) and all same language, synthesize in ONE single call
        first_lang = segments[0]["has_bengali"]
        if total_chars <= 180 and all(s["has_bengali"] == first_lang for s in segments):
            return [{
                "text": " ".join(s["text"] for s in segments),
                "has_bengali": first_lang,
                "pause_after_ms": segments[-1]["pause_after_ms"],
            }]

        # Keep first short sentence standalone for fast time-to-first-audio, merge remaining same-lang groups
        coalesced: List[Dict[str, Any]] = [segments[0]]
        for seg in segments[1:]:
            prev = coalesced[-1]
            # Merge into previous ONLY if index >= 2 (preserving chunk 0 fast start) and same script & reasonable length
            if (
                len(coalesced) >= 2
                and prev["has_bengali"] == seg["has_bengali"]
                and len(prev["text"]) + len(seg["text"]) <= 350
            ):
                prev["text"] = f"{prev['text']} {seg['text']}"
                prev["pause_after_ms"] = seg["pause_after_ms"]
            else:
                coalesced.append(dict(seg))
        return coalesced

    def _prepare_prosody(
        self, req: VoiceSynthesisRequest
    ) -> Tuple[VoiceProfile, str, List[Dict[str, Any]], str, str, str]:
        profile = VOICE_PROFILES.get(req.voice_id, VOICE_PROFILES["bd_mix_female"])
        emotion = detect_emotion(req.text, user_prompt=req.user_prompt)
        raw_segments = prepare_speech_segments(req.text, base_pause_ms=req.pause_ms, emotion=emotion)
        segments = self._coalesce_segments(raw_segments)

        mod_scale = (0.4 * req.expressiveness + 0.6 * req.emotional_intensity)
        emotion_offsets = {
            "happy": (4.0, 3.0),
            "enthusiastic": (6.0, 4.0),
            "calm": (-5.0, -1.0),
            "empathetic": (-7.0, -3.0),
            "warm_neutral": (0.0, 0.0),
        }
        base_rate_delta, base_pitch_delta = emotion_offsets.get(emotion, (0.0, 0.0))

        effective_rate_pct = int(round(((req.speed - 1.0) * 100.0) + base_rate_delta * mod_scale))
        effective_rate_pct = max(-35, min(45, effective_rate_pct))
        rate_str = f"{effective_rate_pct:+d}%"

        effective_pitch_hz = int(round(req.pitch + base_pitch_delta * mod_scale))
        effective_pitch_hz = max(-20, min(20, effective_pitch_hz))
        pitch_str = f"{effective_pitch_hz:+d}Hz"

        vol_delta = int(round((req.volume - 1.0) * 100.0))
        vol_delta = max(-90, min(0, vol_delta))
        vol_str = f"{vol_delta:+d}%"

        return profile, emotion, segments, rate_str, pitch_str, vol_str

    async def _synth_one(
        self,
        seg: Dict[str, Any],
        profile: VoiceProfile,
        req: VoiceSynthesisRequest,
        rate_str: str,
        pitch_str: str,
        vol_str: str,
        sem: asyncio.Semaphore,
    ) -> SpeechSegmentOut:
        import edge_tts

        if (
            req.mix_bangla_english
            and not seg["has_bengali"]
            and profile.english_fallback_voice
        ):
            chosen_voice = profile.english_fallback_voice
        else:
            chosen_voice = profile.primary_voice

        if seg["has_bengali"]:
            if profile.gender == "Female":
                candidates = [chosen_voice, "bn-IN-TanishaaNeural", "en-US-AvaMultilingualNeural"]
            else:
                candidates = [chosen_voice, "bn-IN-BashkarNeural", "bn-BD-PradeepNeural", "en-US-AndrewMultilingualNeural"]
        else:
            if profile.gender == "Female":
                candidates = [chosen_voice, "en-IN-NeerjaNeural", "en-US-AvaMultilingualNeural"]
            else:
                candidates = [chosen_voice, "en-IN-PrabhatNeural", "en-US-AndrewMultilingualNeural"]

        seen = set()
        voice_chain = [v for v in candidates if not (v in seen or seen.add(v))]

        # Fast LRU cache lookup (0ms for repeated phrases & greetings)
        for candidate_voice in voice_chain:
            cache_key = (seg["text"], candidate_voice, rate_str, pitch_str, vol_str)
            if cache_key in self._cache:
                self._cache.move_to_end(cache_key)
                return SpeechSegmentOut(
                    text=seg["text"],
                    voice_used=candidate_voice,
                    pause_after_ms=seg["pause_after_ms"],
                    audio_base64=self._cache[cache_key],
                )

        last_err: Optional[Exception] = None
        async with sem:
            for candidate_voice in voice_chain:
                try:
                    communicate = edge_tts.Communicate(
                        text=seg["text"],
                        voice=candidate_voice,
                        rate=rate_str,
                        pitch=pitch_str,
                        volume=vol_str,
                    )
                    audio_chunks = bytearray()
                    async for chunk in communicate.stream():
                        if chunk["type"] == "audio":
                            audio_chunks.extend(chunk["data"])
                    if audio_chunks:
                        b64 = base64.b64encode(bytes(audio_chunks)).decode("ascii")
                        cache_key = (seg["text"], candidate_voice, rate_str, pitch_str, vol_str)
                        self._cache[cache_key] = b64
                        self._cache.move_to_end(cache_key)
                        if len(self._cache) > self._max_cache_items:
                            self._cache.popitem(last=False)
                        return SpeechSegmentOut(
                            text=seg["text"],
                            voice_used=candidate_voice,
                            pause_after_ms=seg["pause_after_ms"],
                            audio_base64=b64,
                        )
                except Exception as e:
                    last_err = e
                    logger.warning("Edge TTS voice '%s' failed (%s); trying fallback.", candidate_voice, e)

        raise RuntimeError(f"All TTS voice candidates failed for segment: {last_err}")

    async def synthesize(self, req: VoiceSynthesisRequest) -> VoiceSynthesisResponse:
        profile, emotion, segments, rate_str, pitch_str, vol_str = self._prepare_prosody(req)
        if not segments:
            return VoiceSynthesisResponse(emotion=emotion, voice_id=profile.id, segments=[])

        sem = asyncio.Semaphore(3)
        synthesized = await asyncio.gather(*[
            self._synth_one(s, profile, req, rate_str, pitch_str, vol_str, sem)
            for s in segments
        ])
        return VoiceSynthesisResponse(
            emotion=emotion,
            voice_id=profile.id,
            segments=list(synthesized),
        )

    async def synthesize_stream(
        self, req: VoiceSynthesisRequest
    ) -> AsyncIterator[Dict[str, Any]]:
        """Yields metadata and ordered audio segments as soon as each sentence is synthesized."""
        profile, emotion, segments, rate_str, pitch_str, vol_str = self._prepare_prosody(req)
        yield {"type": "meta", "emotion": emotion, "voice_id": profile.id, "total_segments": len(segments)}
        if not segments:
            return

        sem = asyncio.Semaphore(3)
        tasks = [
            asyncio.create_task(self._synth_one(s, profile, req, rate_str, pitch_str, vol_str, sem))
            for s in segments
        ]
        try:
            for idx, task in enumerate(tasks):
                seg_out = await task
                yield {"type": "audio_chunk", "index": idx, **seg_out.model_dump()}
        finally:
            for t in tasks:
                if not t.done():
                    t.cancel()


voice_engine = VoiceEngine()
