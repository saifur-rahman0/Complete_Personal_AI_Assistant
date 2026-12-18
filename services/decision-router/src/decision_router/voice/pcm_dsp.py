"""Lightweight 24 kHz 16-bit mono PCM speed & pitch prosody DSP (pure stdlib)."""

from array import array
import math
from typing import List

_HANN_LEN = 720  # 30ms @ 24kHz
_HOP_OUT = 360   # 50% overlap (15ms)
_SEARCH_RADIUS = 72
_HANN_WIN: List[float] = [
    0.5 * (1.0 - math.cos((2.0 * math.pi * i) / (_HANN_LEN - 1)))
    for i in range(_HANN_LEN)
]


def _wsola_stretch(samples: array, stretch: float) -> array:
    """Time-scales 16-bit mono samples by `stretch` (>1 = slower/longer, <1 = faster/shorter)."""
    n = len(samples)
    if n < _HANN_LEN * 2 or abs(stretch - 1.0) < 0.015:
        return samples

    hop_in = _HOP_OUT / stretch
    out_len = max(_HANN_LEN, int(round(n * stretch)))
    acc = [0.0] * (out_len + _HANN_LEN)
    norm = [0.0] * (out_len + _HANN_LEN)

    in_pos = 0.0
    out_pos = 0
    prev_end = _HANN_LEN // 2

    while out_pos < out_len and int(in_pos) + _HANN_LEN <= n:
        nominal = int(round(in_pos))
        best_offset = 0
        if out_pos > 0 and prev_end + _HOP_OUT < n:
            best_score = -1e18
            lo = max(0, nominal - _SEARCH_RADIUS)
            hi = min(n - _HANN_LEN, nominal + _SEARCH_RADIUS)
            # Sample every 4th point during correlation for fast phase alignment
            for cand in range(lo, hi + 1, 4):
                score = 0.0
                for k in range(0, _HOP_OUT, 4):
                    idx_a = min(n - 1, prev_end - _HOP_OUT + k)
                    score += samples[idx_a] * samples[cand + k]
                if score > best_score:
                    best_score = score
                    best_offset = cand - nominal

        src = max(0, min(n - _HANN_LEN, nominal + best_offset))
        for i in range(_HANN_LEN):
            w = _HANN_WIN[i]
            acc[out_pos + i] += samples[src + i] * w
            norm[out_pos + i] += w

        prev_end = src + _HANN_LEN
        in_pos += hop_in
        out_pos += _HOP_OUT

    result = array("h")
    final_len = min(out_len, len(acc))
    for i in range(final_len):
        val = acc[i] / norm[i] if norm[i] > 1e-6 else 0.0
        if val > 32767.0:
            val = 32767.0
        elif val < -32768.0:
            val = -32768.0
        result.append(int(round(val)))
    return result


def _linear_resample(samples: array, pitch_ratio: float) -> array:
    """Resamples PCM samples by `pitch_ratio` (>1 = higher pitch, <1 = lower pitch)."""
    n = len(samples)
    if n < 4 or abs(pitch_ratio - 1.0) < 0.01:
        return samples
    out_len = max(2, int(round(n / pitch_ratio)))
    out = array("h")
    for i in range(out_len):
        pos = i * pitch_ratio
        idx = int(pos)
        if idx >= n - 1:
            out.append(samples[n - 1])
        else:
            frac = pos - idx
            val = samples[idx] * (1.0 - frac) + samples[idx + 1] * frac
            if val > 32767.0:
                val = 32767.0
            elif val < -32768.0:
                val = -32768.0
            out.append(int(round(val)))
    return out


def _apply_expressiveness(samples: array, expressiveness: float) -> array:
    """Shapes vocal warmth vs crisp presence/dynamic contrast for expressiveness (0.0..1.0)."""
    exp = max(0.0, min(1.0, float(expressiveness)))
    n = len(samples)
    if n < 8 or (0.55 <= exp <= 0.80):
        return samples

    out = array("h")
    if exp < 0.55:
        # Calmer, softer, gently smoothed delivery
        strength = (0.55 - exp) / 0.55  # 0..1
        alpha = 1.0 - (0.38 * strength)
        gain = 1.0 - (0.12 * strength)
        prev = float(samples[0])
        for s in samples:
            prev = prev + alpha * (s - prev)
            val = prev * gain
            out.append(max(-32768, min(32767, int(round(val)))))
        return out

    # Higher expressiveness (> 0.80): crisp upper-harmonic presence & lively dynamic boost
    strength = (exp - 0.80) / 0.20  # 0..1
    pre_emph = 0.28 * strength
    gain = 1.0 + (0.12 * strength)
    prev_s = samples[0]
    for s in samples:
        diff = s - prev_s
        prev_s = s
        val = (s + pre_emph * diff) * gain
        out.append(max(-32768, min(32767, int(round(val)))))
    return out


def adjust_pcm24k_pauses(pcm_bytes: bytes, *, pause_ms: int = 320) -> bytes:
    """
    Detects internal inter-sentence pauses (>= 160ms low-energy runs) in 24 kHz PCM16
    audio and deterministically resizes each pause to match `pause_ms`.
    """
    even_len = len(pcm_bytes) & ~1
    clamped_pause = max(80, min(1200, int(pause_ms)))
    if even_len < 4800 or abs(clamped_pause - 320) < 25:
        return pcm_bytes[:even_len]

    samples = array("h")
    samples.frombytes(pcm_bytes[:even_len])
    total = len(samples)

    frame_len = 480  # 20ms @ 24kHz
    num_frames = total // frame_len
    if num_frames < 20:
        return pcm_bytes[:even_len]

    quiet_flags: List[bool] = []
    rms_thresh_sq = 260.0 * 260.0
    for f in range(num_frames):
        start = f * frame_len
        end = start + frame_len
        sq_sum = 0.0
        for s in samples[start:end]:
            sq_sum += s * s
        quiet_flags.append((sq_sum / frame_len) < rms_thresh_sq)

    # Ignore leading/trailing 120ms (6 frames) so we only touch internal pauses
    guard = 6
    runs: List[tuple[int, int]] = []
    idx = guard
    limit = num_frames - guard
    while idx < limit:
        if quiet_flags[idx]:
            end_idx = idx + 1
            while end_idx < limit and quiet_flags[end_idx]:
                end_idx += 1
            if (end_idx - idx) >= 8:  # >= 160ms internal pause
                runs.append((idx * frame_len, end_idx * frame_len))
            idx = end_idx
        else:
            idx += 1

    if not runs:
        return pcm_bytes[:even_len]

    target_samples = max(1920, int(round(24000 * clamped_pause / 1000.0)))
    fade_len = min(240, target_samples // 3)  # 10ms smooth fade-out / fade-in
    mid_zeros = array("h", [0]) * max(0, target_samples - (fade_len * 2))

    out = array("h")
    cursor = 0
    for r_start, r_end in runs:
        if r_start > cursor:
            out.extend(samples[cursor:r_start])
        # Fade out into silence
        for i in range(fade_len):
            factor = 1.0 - (i / fade_len)
            out.append(int(round(samples[min(r_start + i, total - 1)] * factor)))
        out.extend(mid_zeros)
        # Fade back in at sentence resume
        fade_in_base = max(r_start, r_end - fade_len)
        for i in range(fade_len):
            factor = i / fade_len
            out.append(int(round(samples[min(fade_in_base + i, total - 1)] * factor)))
        cursor = r_end

    if cursor < total:
        out.extend(samples[cursor:])
    return out.tobytes()


def apply_pcm24k_prosody(
    pcm_bytes: bytes,
    *,
    speed: float = 1.0,
    pitch: int = 0,
    expressiveness: float = 0.75,
) -> bytes:
    """
    Applies independent acoustic speed (`0.7`..`1.4`), pitch (`-15`..`+15`),
    and expressiveness (`0.0`..`1.0`) modulation to raw 24 kHz 16-bit mono PCM.
    """
    even_len = len(pcm_bytes) & ~1
    if even_len < 4:
        return pcm_bytes[:even_len]

    clamped_speed = max(0.7, min(1.4, float(speed)))
    clamped_pitch = max(-15, min(15, int(pitch)))
    clamped_exp = max(0.0, min(1.0, float(expressiveness)))
    no_speed_pitch = abs(clamped_speed - 1.0) < 0.02 and clamped_pitch == 0
    no_exp = 0.55 <= clamped_exp <= 0.80
    if no_speed_pitch and no_exp:
        return pcm_bytes[:even_len]

    samples = array("h")
    samples.frombytes(pcm_bytes[:even_len])

    if not no_speed_pitch:
        pitch_ratio = 2.0 ** (clamped_pitch / 48.0)
        stretch = pitch_ratio / clamped_speed
        samples = _wsola_stretch(samples, stretch)
        samples = _linear_resample(samples, pitch_ratio)

    if not no_exp:
        samples = _apply_expressiveness(samples, clamped_exp)
    return samples.tobytes()
