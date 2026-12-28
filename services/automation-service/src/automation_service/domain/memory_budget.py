from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from contracts.memory.models import MemoryCategory, MemoryEntryResponse, MemoryTier

# Who the user is and how to talk to them: needed in every conversation, whatever it is about.
_IDENTITY_SLOTS = {"user_name", "name", "preferred_language", "language"}

_TRIVIAL_EXACT = {
    "hi", "hello", "hey", "yo", "ok", "okay", "k", "kk", "thanks", "thank you",
    "thx", "cool", "nice", "good", "great", "awesome", "yes", "yeah", "yep",
    "no", "nope", "bye", "goodbye", "good night", "good morning", "hmm", "uh",
    "আচ্ছা", "হুম", "হ্যাঁ", "না", "ধন্যবাদ", "হ্যালো", "হাই", "ওকে", "ঠিক আছে",
}

_TRANSIENT_PREFIXES = (
    "action failed:",
    "http ",
    "traceback",
    "error:",
    "timeout",
    "recent task (",
    "completed tool",
    "cpu usage",
    "ram usage",
    "battery is",
    "current time is",
    "it is currently",
)

_QUESTION_STARTERS = (
    "what ", "when ", "where ", "who ", "why ", "how ", "can you ", "could you ",
    "would you ", "do you ", "is there ", "are there ", "did you ", "will you ",
    "কি ", "কী ", "কেন ", "কোথায় ", "কখন ", "কিভাবে ",
)

# "Jarvis cannot see the screen" describes this program, changes with every version and is often simply wrong.
_ABOUT_THE_ASSISTANT = re.compile(
    r"^(?:the\s+)?(?:system|assistant|jarvis|ai(?:\s+assistant)?|(?:\w+\s+){0,2}(?:agent|tool)s?)\s+"
    r"(?:is|are|was|can|can't|cannot|could|does|do|did|has|have|had|lacks?|supports?|currently|now|will|needs?|requires?)\b"
    r"|^(?:জার্ভিস|সিস্টেম|অ্যাসিস্ট্যান্ট)",
    re.IGNORECASE,
)
_PASSING_STATE = re.compile(
    r"^(?:the\s+)?user\s+(?:is\s+(?:currently|now|feeling|testing|checking|asking|waiting|happy|unhappy|satisfied|frustrated|confused"
    r"|impatient|thinking)|expressed|noticed|thanked|confirmed|mentioned\s+that\s+they\s+are|pointed\s+out|wants\s+to\s+know|asked)\b"
    r"|^ব্যবহারকারী\s+(?:বর্তমানে|এখন)",
    re.IGNORECASE,
)
_STANDING_PREFIX = re.compile(
    r"^standing\s+instruction(?:\s+from\s+the\s+user)?\s*:\s*",
    re.IGNORECASE,
)
_SCOLDING_COMPLAINT = re.compile(
    r"(?:"
    r"কেন\s*[?？]"
    r"|কত\s*বার"
    r"|why\s+(?:don't|do\s+not|didn't|did\s+not|won't|can't|aren't|haven't)\s+you\b"
    r"|how\s+many\s+times\b"
    r"|how\s+often\s+do\s+i\s+(?:have|need)\s+to\s+(?:tell|remind)\s+you\b"
    r")",
    re.IGNORECASE,
)
_TRIVIAL_CAPABILITY_TASK = re.compile(
    r"^(?:the\s+)?user\s+(?:wants|expects|asks|needs)\s+(?:jarvis|the\s+assistant|the\s+ai(?:\s+assistant)?)\s+to\s+"
    r"(?:(?:perform|do|run|handle|execute|conduct|carry\s+out)\s+(?:[\w\-]+\s+){0,3}(?:tasks?|research|operations?|actions?|jobs?|queries?)"
    r"|(?:have|support|provide|use)\s+(?:[\w\-]+\s+){0,3}(?:capabilit(?:y|ies)|features?|tools?|perception)"
    r"|(?:be\s+able\s+to\s+)?(?:browse|research|search)\s+the\s+web)\b",
    re.IGNORECASE,
)

_EXPLICIT_SOURCES = {"manual", "user", "explicit", "consolidated", "session_summary"}


def is_durable_fact(
    content: str,
    *,
    category: MemoryCategory = MemoryCategory.FACT,
    source: str = "auto_learned",
    tags: Optional[Iterable[str]] = None,
) -> Tuple[bool, str]:
    """
    Strict fact gate preventing conversational noise, greetings, questions,
    and transient tool outputs from polluting Long-Term Memory.
    Manual/explicit user-saved memories always pass (unless empty).
    """
    cleaned = " ".join((content or "").split()).strip()
    if not cleaned:
        return False, "empty"

    src = (source or "").strip().lower()
    if src in _EXPLICIT_SOURCES or category == MemoryCategory.SUMMARY:
        return True, "explicit_source"

    body = _STANDING_PREFIX.sub("", cleaned).strip()
    low = body.lower().strip(" .!?,।")
    if low in _TRIVIAL_EXACT:
        return False, "trivial_greeting_or_ack"

    if len(body) < 12 or len(body.split()) < 3:
        return False, "too_short"

    if _SCOLDING_COMPLAINT.search(body):
        return False, "scolding_or_complaint"

    if body.endswith("?") or body.endswith("？"):
        return False, "question_not_fact"
    if any(low.startswith(p) for p in _QUESTION_STARTERS) and ("?" in body or "？" in body):
        return False, "question_not_fact"

    if any(low.startswith(p) for p in _TRANSIENT_PREFIXES):
        return False, "transient_tool_output"

    if _TRIVIAL_CAPABILITY_TASK.search(low):
        return False, "trivial_capability_or_task"

    if re.search(
        r"^(?:the\s+)?user\s+(?:requested|asked\s+(?:to|if|where|when|how|for)|"
        r"had\s+to\s+manually|is\s+feeling\s+(?:impatient|frustrated|stressed|overwhelmed)|"
        r"wants\s+(?:jarvis|the\s+assistant)\s+to\s+(?:read|open|check|list|clear|delete|search))",
        low,
    ):
        return False, "transient_request_or_mood"
    if _ABOUT_THE_ASSISTANT.search(body):
        return False, "about_the_assistant"
    if _PASSING_STATE.search(body):
        return False, "passing_state"

    if re.search(r"\b(?:127\.0\.0\.1:\d+|localhost:\d+|status_code=\d{3}|http/1\.\d)\b", low):
        return False, "transient_system_log"

    tag_set = {t.lower() for t in (tags or [])}
    if "ephemeral" in tag_set or "transient" in tag_set:
        return False, "ephemeral_tag"

    # Generic timestamp-only or CPU-percentage telemetry strings are transient
    if re.fullmatch(r"[\d:%\s\.\-/a-z]*(?:cpu|ram|battery)[\d:%\s\.\-/a-z]*", low):
        return False, "transient_telemetry"

    return True, "durable"


def _core_priority_key(entry: MemoryEntryResponse) -> Tuple[int, float, int, float]:
    tag_set = {t.lower() for t in (entry.tags or [])}
    slot = str((entry.metadata or {}).get("slot_key") or "").lower()
    is_core = 1 if tag_set & {"core", "pinned", "standing_instruction"} or slot in _IDENTITY_SLOTS else 0
    is_rule = 1 if entry.category in (MemoryCategory.PREFERENCE, MemoryCategory.PROCEDURAL) else 0
    ts = entry.updated_at.timestamp() if entry.updated_at else 0.0
    return (is_core, float(entry.importance), is_rule, ts)


def build_core_memory_block(
    memories: Sequence[MemoryEntryResponse],
    *,
    max_chars: int = 1200,
) -> str:
    """
    Packs the highest-value Core / Long-Term facts, preferences, and procedures
    into a strictly budgeted system-prompt block (`max_chars`, default 1200).
    """
    if max_chars <= 0 or not memories:
        return ""

    eligible = [
        m for m in memories
        if not m.archived and m.tier == MemoryTier.LONG_TERM
    ]
    if not eligible:
        return ""

    ranked = sorted(eligible, key=_core_priority_key, reverse=True)
    header = "[Core Memory — Budgeted Profile & Preferences]"
    lines: List[str] = [header]
    used = len(header)

    for entry in ranked:
        snippet = " ".join((entry.content or "").split())
        if len(snippet) > 190:
            snippet = snippet[:187].rstrip() + "..."
        line = f"- [{entry.category.value}] {snippet}"
        extra = len(line) + 1  # newline
        if used + extra > max_chars:
            if len(lines) == 1:
                allow = max(20, max_chars - used - 4)
                lines.append(line[:allow].rstrip() + "...")
            break
        lines.append(line)
        used += extra

    return "\n".join(lines) if len(lines) > 1 else ""


def summarize_session_turns(
    turns: Sequence[Dict[str, Any]],
    *,
    max_bullets: int = 3,
    session_label: Optional[str] = None,
) -> str:
    """
    Deterministic, zero-LLM-dependency episodic session summary generator
    used on graceful shutdown (`POST /api/v1/memory/session-close`) so the
    next launch can immediately recall "last time we worked on...".
    """
    meaningful_user: List[str] = []
    meaningful_actions: List[str] = []

    for turn in turns:
        role = str(turn.get("role") or "").strip().lower()
        text = " ".join(str(turn.get("text") or turn.get("content") or "").split()).strip()
        if not text:
            continue
        low = text.lower().strip(" .!?,।")
        if low in _TRIVIAL_EXACT or len(text) < 6:
            continue
        if role == "user":
            meaningful_user.append(text[:140])
        elif role in ("assistant", "system", "tool"):
            if any(k in low for k in ("created", "updated", "fixed", "reminder", "indexed", "moved", "copied", "summary")):
                meaningful_actions.append(text[:140])

    if not meaningful_user and not meaningful_actions:
        return ""

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    label = f" ({session_label})" if session_label else ""
    bullets: List[str] = []

    # Deduplicate keeping most recent distinct items
    seen: set[str] = set()
    for item in reversed(meaningful_user):
        sig = item.lower()[:48]
        if sig not in seen:
            seen.add(sig)
            bullets.append(item)
        if len(bullets) >= max_bullets:
            break
    bullets.reverse()

    parts = [f"Last session{label} [{stamp}]:"]
    if bullets:
        parts.append("Topics: " + " | ".join(bullets))
    if meaningful_actions:
        parts.append("Outcomes: " + " | ".join(meaningful_actions[-2:]))
    return " ".join(parts)[:600]
