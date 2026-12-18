from datetime import datetime, timezone
import hashlib
import math
import re
from typing import List, Optional, Set
from contracts.memory.models import MemoryCategory, MemoryEntryResponse, MemoryTier

_STOPWORDS: Set[str] = {
    "a", "an", "and", "are", "as", "at", "be", "by", "did", "do", "does",
    "for", "from", "had", "has", "have", "he", "her", "here", "his", "how",
    "i", "in", "is", "it", "its", "me", "my", "of", "on", "or", "our",
    "she", "that", "the", "their", "them", "there", "these", "they", "this",
    "to", "us", "was", "we", "what", "when", "where", "which", "who", "why",
    "will", "with", "would", "you", "your",
    # Common Bangla/Banglish particles
    "আমি", "আমার", "তুমি", "তোমার", "আপনি", "আপনার", "কি", "কী", "এই", "ওই",
    "এবং", "আর", "করে", "হয়", "আছে", "থেকে", "জন্য", "না", "হ্যাঁ",
    "ami", "amar", "tumi", "tomar", "apni", "apnar", "ki", "ei", "ar", "kore",
}


def tokenize_text(text: str) -> List[str]:
    """Extracts Unicode-aware lowercase tokens across English, Banglish, and Bangla."""
    tokens = re.findall(r"[^\s\W_]+", (text or "").lower(), flags=re.UNICODE)
    filtered = [t for t in tokens if len(t) > 1 and t not in _STOPWORDS]
    return filtered or tokens


def cosine_similarity(v1: Optional[List[float]], v2: Optional[List[float]]) -> float:
    if not v1 or not v2 or len(v1) != len(v2):
        return 0.0
    dot = sum(a * b for a, b in zip(v1, v2))
    norm1 = math.sqrt(sum(a * a for a in v1))
    norm2 = math.sqrt(sum(b * b for b in v2))
    if norm1 == 0.0 or norm2 == 0.0:
        return 0.0
    return max(-1.0, min(1.0, dot / (norm1 * norm2)))


def local_semantic_embedding(text: str, dim: int = 128) -> List[float]:
    """
    Deterministic multilingual hashing embedding (words + character 3-grams).
    Captures morphology and cross-script Banglish/English overlap with zero external API latency.
    """
    vec = [0.0] * dim
    norm_text = " ".join((text or "").lower().split())
    if not norm_text:
        return vec

    tokens = tokenize_text(norm_text)
    features: List[tuple[str, float]] = []
    for tok in tokens:
        features.append((f"w:{tok}", 2.0))
        padded = f"#{tok}#"
        if len(padded) >= 3:
            for i in range(len(padded) - 2):
                features.append((f"g:{padded[i:i+3]}", 1.0))

    if not features:
        features.append((f"raw:{norm_text}", 1.0))

    for feat, weight in features:
        digest = hashlib.blake2b(feat.encode("utf-8"), digest_size=8).digest()
        h = int.from_bytes(digest[:4], "little")
        sign = 1.0 if (digest[4] & 1) == 0 else -1.0
        vec[h % dim] += sign * weight

    norm = math.sqrt(sum(x * x for x in vec))
    if norm > 0.0:
        return [round(x / norm, 6) for x in vec]
    return vec


def infer_tier(category: MemoryCategory, requested_tier: Optional[MemoryTier]) -> MemoryTier:
    if requested_tier is not None:
        return requested_tier
    if category in (MemoryCategory.FACT, MemoryCategory.PREFERENCE, MemoryCategory.PROCEDURAL, MemoryCategory.NOTE):
        return MemoryTier.LONG_TERM
    if category in (MemoryCategory.EPISODIC, MemoryCategory.CONTEXT, MemoryCategory.REASONING):
        return MemoryTier.SHORT_TERM
    if category == MemoryCategory.SUMMARY:
        return MemoryTier.ARCHIVAL
    return MemoryTier.LONG_TERM


def lexical_overlap_score(query: str, content: str) -> float:
    q_tokens = set(tokenize_text(query))
    c_tokens = set(tokenize_text(content))
    if not q_tokens or not c_tokens:
        return 0.0
    inter = len(q_tokens.intersection(c_tokens))
    # Combine recall over query and Dice coefficient for crisp multi-word matches
    recall = inter / max(len(q_tokens), 1)
    dice = (2.0 * inter) / (len(q_tokens) + len(c_tokens))
    return min(1.0, 0.65 * recall + 0.35 * dice)


def normalize_content_signature(text: str) -> str:
    return " ".join(tokenize_text(text))


def score_memory_entry(
    entry: MemoryEntryResponse,
    entry_vector: Optional[List[float]],
    query: str,
    query_vector: Optional[List[float]],
    *,
    now: Optional[datetime] = None,
) -> float:
    """
    Hybrid cognitive memory scoring:
      - Semantic embedding similarity (vector cosine)
      - Lexical token overlap (with multilingual stopwords stripped)
      - Memory importance & confidence
      - Exponential recency decay (gentler for Long-Term, sharper for Working/STM)
      - Recall frequency reinforcement
    """
    current_time = now or datetime.now(timezone.utc)
    lex_sim = lexical_overlap_score(query, entry.content)

    vec_sim = 0.0
    if query_vector and entry_vector and len(query_vector) == len(entry_vector):
        vec_sim = max(0.0, cosine_similarity(query_vector, entry_vector))
    else:
        q_local = local_semantic_embedding(query)
        c_local = local_semantic_embedding(entry.content)
        vec_sim = max(0.0, cosine_similarity(q_local, c_local))

    semantic_signal = max(lex_sim, 0.7 * vec_sim + 0.3 * lex_sim)

    ref_ts = entry.last_accessed_at or entry.updated_at or entry.created_at
    if ref_ts.tzinfo is None:
        ref_ts = ref_ts.replace(tzinfo=timezone.utc)
    age_hours = max(0.0, (current_time - ref_ts).total_seconds() / 3600.0)
    half_life_hours = 168.0 if entry.tier == MemoryTier.LONG_TERM else 24.0
    recency = math.exp(-math.log(2.0) * (age_hours / half_life_hours))

    recall_boost = min(1.0, entry.recall_count / 8.0)

    blended = (
        0.58 * semantic_signal
        + 0.17 * entry.importance
        + 0.10 * entry.confidence
        + 0.10 * recency
        + 0.05 * recall_boost
    )
    return max(0.0, min(1.0, blended))
