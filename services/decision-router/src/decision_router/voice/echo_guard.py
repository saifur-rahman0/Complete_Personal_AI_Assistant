"""
Server-side Self-Echo Guard (Mark-LVIII pattern).

Prevents the assistant's own spoken output (speaker bleed or room tail) from
being fed back into the live model as user speech or triggering false barge-ins.
"""

from __future__ import annotations

from collections import deque
import difflib
import math
import re
import struct
import time
from typing import Deque, Dict, Optional


def compute_pcm16_rms(pcm_bytes: bytes) -> float:
    """Computes normalized RMS amplitude [0.0, 1.0] for 16-bit little-endian mono PCM."""
    if not pcm_bytes or len(pcm_bytes) < 2:
        return 0.0
    sample_count = len(pcm_bytes) // 2
    step = max(1, sample_count // 64)
    total_sq = 0.0
    counted = 0
    for i in range(0, sample_count, step):
        sample = struct.unpack_from("<h", pcm_bytes, i * 2)[0] / 32768.0
        total_sq += sample * sample
        counted += 1
    if counted == 0:
        return 0.0
    return math.sqrt(total_sq / counted)


def _normalize_phrase(text: str) -> str:
    cleaned = re.sub(r"[^\w\u0980-\u09FF\s]+", " ", (text or "").lower())
    return re.sub(r"\s+", " ", cleaned).strip()


class SelfEchoGuard:
    """
    Stateful echo gate combining:
      1. Acoustic RMS gating while AI is speaking (requiring consecutive loud frames
         for deliberate barge-in so pops/coughs never cut off AI speech).
      2. Post-speech room-tail suppression (`tail_guard_ms`).
      3. Fuzzy transcript similarity check against recent AI phrases so speaker bleed
         never enters conversation history or autonomous memory learning.
    """

    def __init__(
        self,
        *,
        tail_guard_ms: int = 450,
        barge_in_threshold: float = 0.14,
        barge_in_confirm_frames: int = 3,
        transcript_window_ms: int = 2500,
        echo_similarity_threshold: float = 0.78,
        max_phrases: int = 8,
    ) -> None:
        self.tail_guard_ms = max(0, int(tail_guard_ms))
        self.barge_in_threshold = max(0.01, min(1.0, float(barge_in_threshold)))
        self.barge_in_confirm_frames = max(1, int(barge_in_confirm_frames))
        self.transcript_window_ms = max(200, int(transcript_window_ms))
        self.echo_similarity_threshold = max(0.5, min(0.99, float(echo_similarity_threshold)))

        self.ai_speaking: bool = False
        self.ai_stopped_at_ms: float = 0.0
        self._barge_in_streak: int = 0
        self._recent_ai_phrases: Deque[str] = deque(maxlen=max(2, max_phrases))
        self._active_ai_buf: list[str] = []

        self.dropped_frames: int = 0
        self.dropped_transcripts: int = 0
        self.barge_ins: int = 0

    @staticmethod
    def _now_ms(now_ms: Optional[float] = None) -> float:
        return now_ms if now_ms is not None else (time.monotonic() * 1000.0)

    def mark_ai_speaking(self) -> None:
        self.ai_speaking = True
        self._barge_in_streak = 0

    def mark_ai_transcript(self, text: str) -> None:
        norm = _normalize_phrase(text)
        if not norm:
            return
        self._active_ai_buf.append(norm)
        full = " ".join(self._active_ai_buf).strip()
        # Keep both recent rolling chunk and growing turn phrase for partial echo matching
        if len(norm) >= 6:
            self._recent_ai_phrases.append(norm)
        if len(full) >= 6 and len(full) <= 400:
            self._recent_ai_phrases.append(full)

    def mark_ai_stopped(self, *, now_ms: Optional[float] = None) -> None:
        self.ai_speaking = False
        self.ai_stopped_at_ms = self._now_ms(now_ms)
        self._barge_in_streak = 0
        if self._active_ai_buf:
            full = " ".join(self._active_ai_buf).strip()
            if len(full) >= 6:
                self._recent_ai_phrases.append(full)
            self._active_ai_buf.clear()

    def is_in_echo_window(self, *, now_ms: Optional[float] = None, window_ms: Optional[int] = None) -> bool:
        if self.ai_speaking:
            return True
        if self.ai_stopped_at_ms <= 0.0:
            return False
        limit = self.tail_guard_ms if window_ms is None else max(0, int(window_ms))
        return (self._now_ms(now_ms) - self.ai_stopped_at_ms) < limit

    def should_drop_mic_frame(
        self,
        pcm_bytes: bytes,
        *,
        barge_in_enabled: bool = True,
        now_ms: Optional[float] = None,
    ) -> tuple[bool, bool]:
        """
        Inspects an incoming 16kHz PCM16 mic frame.
        Returns `(should_drop, triggered_barge_in)`.
        When AI is idle and outside the post-speech tail window, returns `(False, False)` immediately.
        """
        ts = self._now_ms(now_ms)
        in_tail = not self.ai_speaking and self.ai_stopped_at_ms > 0.0 and (ts - self.ai_stopped_at_ms) < self.tail_guard_ms

        if not self.ai_speaking and not in_tail:
            self._barge_in_streak = 0
            return False, False

        rms = compute_pcm16_rms(pcm_bytes)
        if barge_in_enabled and rms >= self.barge_in_threshold:
            self._barge_in_streak += 1
            if self._barge_in_streak >= self.barge_in_confirm_frames:
                self.barge_ins += 1
                self.mark_ai_stopped(now_ms=ts)
                # Suppress immediate tail right after deliberate barge-in so user audio passes
                self.ai_stopped_at_ms = 0.0
                return False, True
        else:
            self._barge_in_streak = 0

        self.dropped_frames += 1
        return True, False

    def is_echo_transcript(
        self,
        user_text: str,
        *,
        now_ms: Optional[float] = None,
        force_check: bool = False,
    ) -> bool:
        """
        Returns True if `user_text` strongly matches recently spoken AI text while
        the AI is speaking or within `transcript_window_ms` after stopping.
        """
        if not force_check and not self.is_in_echo_window(now_ms=now_ms, window_ms=self.transcript_window_ms):
            return False
        norm = _normalize_phrase(user_text)
        if len(norm) < 4:
            return False

        for phrase in self._recent_ai_phrases:
            if len(phrase) < 4:
                continue
            if len(norm) >= 8 and (norm in phrase or phrase in norm):
                self.dropped_transcripts += 1
                return True
            if difflib.SequenceMatcher(None, norm, phrase).ratio() >= self.echo_similarity_threshold:
                self.dropped_transcripts += 1
                return True
        return False

    def snapshot(self) -> Dict[str, object]:
        return {
            "ai_speaking": self.ai_speaking,
            "dropped_frames": self.dropped_frames,
            "dropped_transcripts": self.dropped_transcripts,
            "barge_ins": self.barge_ins,
            "tracked_phrases": len(self._recent_ai_phrases),
            "tail_guard_ms": self.tail_guard_ms,
            "barge_in_threshold": self.barge_in_threshold,
        }
