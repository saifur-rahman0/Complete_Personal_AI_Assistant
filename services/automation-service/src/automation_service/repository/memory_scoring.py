from datetime import datetime, timezone
import hashlib
import math
import re
from typing import List, Optional, Set
from contracts.memory.models import MemoryCategory, MemoryEntryResponse, MemoryTier

LOCAL_VECTOR_DIM = 128
# Unrelated texts still reach a cosine of about 0.6 with the embedding model, so only what lies above counts.
_MODEL_COSINE_FLOOR = 0.58
_MODEL_COSINE_FULL = 0.80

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
    # \w leaves out the Bangla vowel signs, which would cut a word such as "টাকা" into single letters.
    tokens = re.findall(r"(?:[^\s\W_]|[\u0981-\u0983\u09bc-\u09d7])+", (text or "").lower(), flags=re.UNICODE)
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


def local_semantic_embedding(text: str, dim: int = LOCAL_VECTOR_DIM) -> List[float]:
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


def relevance(
    query: str,
    query_vector: Optional[List[float]],
    content: str,
    content_vector: Optional[List[float]],
) -> float:
    """How much a memory has to do with the question, from 0.0 (nothing) to 1.0. Importance and age play no part."""
    lexical = lexical_overlap_score(query, content)
    comparable = query_vector and content_vector and len(query_vector) == len(content_vector)
    if comparable and len(query_vector or []) != LOCAL_VECTOR_DIM:
        cosine = cosine_similarity(query_vector, content_vector)
        meaning = min(1.0, max(0.0, (cosine - _MODEL_COSINE_FLOOR) / (_MODEL_COSINE_FULL - _MODEL_COSINE_FLOOR)))
        return max(0.8 * meaning + 0.2 * lexical, 0.5 * lexical)
    if comparable:
        cosine = cosine_similarity(query_vector, content_vector)
    else:
        cosine = cosine_similarity(local_semantic_embedding(query), local_semantic_embedding(content))
    return min(1.0, max(lexical, 0.7 * max(0.0, cosine) + 0.3 * lexical))


def score_memory_entry(
    entry: MemoryEntryResponse,
    entry_vector: Optional[List[float]],
    query: str,
    query_vector: Optional[List[float]],
    *,
    now: Optional[datetime] = None,
) -> float:
    """
    Relevance decides; importance, confidence and age only order entries that are about equally relevant.
    An important memory that has nothing to do with the question therefore scores near zero. How often an entry was
    recalled does not count, because that would make it be recalled ever more often.
    """
    related = relevance(query, query_vector, entry.content, entry_vector)
    changed = entry.updated_at or entry.created_at
    if changed.tzinfo is None:
        changed = changed.replace(tzinfo=timezone.utc)
    age_hours = max(0.0, ((now or datetime.now(timezone.utc)) - changed).total_seconds() / 3600.0)
    half_life_hours = 720.0 if entry.tier == MemoryTier.LONG_TERM else 48.0
    recency = math.exp(-math.log(2.0) * (age_hours / half_life_hours))
    return related * (0.75 + 0.10 * entry.importance + 0.05 * entry.confidence + 0.10 * recency)
