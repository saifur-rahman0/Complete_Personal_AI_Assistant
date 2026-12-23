import logging
import re
import threading
import time
import unicodedata
from typing import Any, Dict, List, Optional
import httpx
from core_security.http_tls import shared_ssl_context
from contracts.memory.models import (
    MemoryCategory,
    MemoryEntryCreate,
    MemoryRecallRequest,
    MemoryRecallResponse,
    MemorySearchRequest,
    MemoryTier,
)
from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.config import settings
from decision_router.memory_curator import memory_curator

logger = logging.getLogger("decision_router.memory_coordinator")

_EXPLICIT_REMEMBER_PATTERNS = [
    # "Remember to call him" is a reminder and "save the file" is a command, not something to know about the user.
    re.compile(r"^\s*(?:please\s+)?(?:remember|keep in mind)(?:\s+that)?\s+(?!to\b|me\b)(.+)$", re.IGNORECASE),
    re.compile(r"^\s*(?:please\s+)?(?:note|save)\s+that\s+(.+)$", re.IGNORECASE),
    re.compile(r"(?:মনে রাখবে|মনে রেখো)\s*(?:যে)?\s*(.+)", re.IGNORECASE),
]

# "Always ask me where to save" is a rule for the assistant; "I always work late" is not.
_STANDING_INSTRUCTION = re.compile(
    unicodedata.normalize(
        "NFC",
        r"(?:সবসময়|সব সময়|এখন থেকে|\bshob ?shomoy|\bsob ?somoy|\bekhon theke).*(?:বা|বে|বেন|\Bba|\Bbe|\Bben)(?=[\s।,.!?]|$)"
        r"|^(?:please |you (?:should|must) )?(?:always|never|from now on)\b.+",
    ),
    re.IGNORECASE,
)

_PREFERENCE_PATTERNS = [
    re.compile(r"\b(?:i\s+(?:always\s+)?prefer|my favorite|i like to|i don'?t like|i hate|call me)\b", re.IGNORECASE),
    re.compile(r"\b(?:my name is|i work as|i live in|amar nam)\b", re.IGNORECASE),
    re.compile(r"(?:আমার নাম|আমি পছন্দ করি|আমার প্রিয়|আমি থাকি|আমি কাজ করি)", re.IGNORECASE),
]

# One look at a whole stretch of conversation costs one model call and understands it better than single sentences.
_QUIET_SECONDS = 75.0
_TURNS_PER_LOOK = 8
_MAX_WAITING_TURNS = 24
_RETRY_SECONDS = 600.0

_TRIVIAL_PROMPTS = {
    "hi", "hello", "hey", "ok", "okay", "thanks", "thank you", "thx", "cool", "nice", "yes", "no", "bye",
}


def is_standing_instruction(text: str) -> bool:
    return bool(_STANDING_INSTRUCTION.search(unicodedata.normalize("NFC", text or "")))


class CognitiveMemoryCoordinator:
    """
    Connects decision-router conversations and live voice sessions to the
    cognitive memory tiers in automation-service:
      - Pre-turn: recalls Working, Short-Term, Long-Term & Archival context
        and enriches system prompts + working reasoning scratchpad.
      - Afterwards: collects the turns, and once the conversation pauses lets the
        curator decide what of it is worth remembering.
    """

    def __init__(self) -> None:
        self._service_down_until: float = 0.0
        self._lock = threading.Lock()
        self._waiting_turns: List[Dict[str, str]] = []
        self._timer: Optional[threading.Timer] = None

    def recall_for_prompt(
        self,
        prompt: str,
        *,
        history: Optional[List[Dict[str, Any]]] = None,
        device_context: str = "windows",
        limit_per_tier: int = 4,
    ) -> str:
        """
        Recalls relevant Working, Short-Term, Long-Term & Archival memory blocks
        and appends lightweight working-reasoning cues over recent history.
        """
        blocks: List[str] = []

        # 1. Remote cognitive recall from automation-service
        if time.monotonic() >= self._service_down_until:
            try:
                req = MemoryRecallRequest(
                    query=(prompt or "user preferences profile active tasks")[:600],
                    device_context=device_context,
                    limit_per_tier=limit_per_tier,
                    include_archival=True,
                    reinforce=True,
                )
                with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=3.0) as client:
                    resp = client.post("/api/v1/memory/recall", json=req.model_dump(mode="json"))
                    if resp.status_code == 200:
                        recalled = MemoryRecallResponse(**resp.json())
                        if recalled.formatted_context:
                            blocks.append(recalled.formatted_context)
            except httpx.TimeoutException:
                logger.info("Memory recall took too long, so this answer goes without it.")
            except Exception as e:
                self._service_down_until = time.monotonic() + 20.0
                logger.info("Memory recall skipped (automation-service unreachable): %s", type(e).__name__)

        # 2. Fast zero-token working reasoning scratchpad from immediate history
        working_cue = self._derive_working_reasoning(prompt=prompt, history=history)
        if working_cue:
            blocks.append(f"[Active Reasoning & Session Focus]\n{working_cue}")

        return "\n\n".join(blocks).strip()

    @staticmethod
    def _derive_working_reasoning(
        *,
        prompt: str,
        history: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        cues: List[str] = []
        lower = (prompt or "").lower()

        if any(tok in lower for tok in ("why", "how", "compare", "plan", "should i", "ki korbo", "কিভাবে", "কেন")):
            cues.append("- User is asking for reasoned guidance; synthesize preferences & recent context before answering.")

        if history:
            recent_user = [
                str(h.get("text", "")).strip()
                for h in history[-4:]
                if h.get("role") == "user" and str(h.get("text", "")).strip()
            ]
            if recent_user:
                cues.append(f"- Immediate session topic continuity: {llm_extractor.prune_text(recent_user[-1], max_chars=140)}")

            # Detect active file/folder focus referenced across turns
            paths = re.findall(r"(?:[A-Za-z]:[\\/][^\s\)\]`]+)", " ".join(h.get("text", "") for h in history[-4:]))
            if paths:
                cues.append(f"- Active workstation path focus: {paths[-1]}")

        return "\n".join(cues)

    def store_memory_sync(
        self,
        *,
        content: str,
        category: MemoryCategory = MemoryCategory.NOTE,
        tier: Optional[MemoryTier] = None,
        importance: float = 0.65,
        confidence: float = 0.85,
        source: str = "auto_learned",
        tags: Optional[List[str]] = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Optional[Dict[str, Any]]:
        if time.monotonic() < self._service_down_until:
            return None
        try:
            payload = MemoryEntryCreate(
                content=content.strip(),
                category=category,
                tier=tier,
                importance=importance,
                confidence=confidence,
                source=source,
                tags=tags or [],
                metadata=metadata or {},
            )
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=5.0) as client:
                resp = client.post("/api/v1/memory", json=payload.model_dump(mode="json"))
                if resp.status_code in (200, 201):
                    return resp.json()
        except Exception as e:
            self._service_down_until = time.monotonic() + 20.0
            logger.debug(f"Could not persist learned memory: {e}")
        return None

    def search_memory_sync(self, query: str, limit: int = 5) -> List[Dict[str, Any]]:
        if time.monotonic() < self._service_down_until:
            return []
        try:
            req = MemorySearchRequest(query=query, include_archived=True, limit=limit, min_similarity=0.3)
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=2.0) as client:
                resp = client.post("/api/v1/memory/search", json=req.model_dump(mode="json"))
                if resp.status_code == 200:
                    return resp.json().get("results", [])
        except Exception:
            pass
        return []

    def capture_explicit_fast_memories(self, *, prompt: str, source: str = "auto_learned") -> bool:
        """
        Stores "remember that ..." at once, so the next turn already knows it.
        Returns True if the user explicitly asked to remember something.
        """
        text = (prompt or "").strip()
        match = next((m for pattern in _EXPLICIT_REMEMBER_PATTERNS if (m := pattern.search(text)) and m.group(1).strip()), None)
        if match is None:
            return False
        fact = match.group(1).strip()
        is_preference = any(w in fact.lower() for w in ("prefer", "like", "always", "favorite", "পছন্দ"))
        self.store_memory_sync(
            content=fact,
            category=MemoryCategory.PREFERENCE if is_preference else MemoryCategory.FACT,
            tier=MemoryTier.LONG_TERM,
            importance=0.92,
            confidence=0.95,
            source=source,
            tags=["explicit_user_memory"],
        )
        return True

    def schedule_learning(
        self,
        *,
        user_prompt: str,
        assistant_reply: str,
        action_taken: Optional[str] = None,
        source: str = "auto_learned",
    ) -> None:
        """
        Notes one turn for later. The curator looks at the collected turns when the conversation pauses,
        so answering never waits for it.
        """
        clean_user = (user_prompt or "").strip()
        if not clean_user or clean_user.lower().rstrip("!.?, ") in _TRIVIAL_PROMPTS:
            return
        says_something_personal = any(p.search(clean_user) for p in _PREFERENCE_PATTERNS)
        if len(clean_user.split()) < 3 and not says_something_personal:
            return

        if is_standing_instruction(clean_user):
            threading.Thread(
                target=self.store_memory_sync,
                kwargs={
                    "content": f"Standing instruction from the user: {clean_user[:300]}",
                    "category": MemoryCategory.PREFERENCE,
                    "tier": MemoryTier.LONG_TERM,
                    "importance": 0.95,
                    "confidence": 0.95,
                    "source": source,
                    "tags": ["standing_instruction"],
                },
                daemon=True,
            ).start()
        elif action_taken == "manage_memory":
            return  # the memory was already changed; learning from it again could only undo or repeat that
        elif action_taken not in (None, "chat_completion") and not says_something_personal:
            return  # "open notepad" was carried out; there is nothing to learn from it

        with self._lock:
            self._waiting_turns.append({"user": clean_user, "assistant": (assistant_reply or "").strip()})
            del self._waiting_turns[:-_MAX_WAITING_TURNS]
            enough = len(self._waiting_turns) >= _TURNS_PER_LOOK
            self._set_timer(0.1 if enough else _QUIET_SECONDS)

    def _set_timer(self, seconds: float) -> None:
        """Starts the countdown again. The caller holds the lock."""
        if self._timer is not None:
            self._timer.cancel()
        self._timer = threading.Timer(seconds, self.learn_now)
        self._timer.daemon = True
        self._timer.start()

    def learn_now(self) -> None:
        """Lets the curator look at the collected turns. When the model does not answer they wait for the next try."""
        with self._lock:
            turns, self._waiting_turns = self._waiting_turns, []
        if not turns:
            return
        if not settings.GEMINI_API_KEY or settings.ONLINE_LLM_PROVIDER == "none":
            self._learn_without_model(turns)
            return
        try:
            result = memory_curator.learn_from(turns)
        except Exception as e:
            logger.info("Learning from the conversation did not work: %s", type(e).__name__)
            result = None
        if result is None:
            with self._lock:
                self._waiting_turns = (turns + self._waiting_turns)[-_MAX_WAITING_TURNS:]
                self._set_timer(_RETRY_SECONDS)
        else:
            logger.info("Learned from %d turn(s): %d stored, %d archived.", len(turns), result.added, result.archived)

    def _learn_without_model(self, turns: List[Dict[str, str]]) -> None:
        for turn in turns:
            if any(p.search(turn["user"]) for p in _PREFERENCE_PATTERNS):
                self.store_memory_sync(
                    content=f"User stated: {turn['user'][:220]}",
                    category=MemoryCategory.PREFERENCE,
                    tier=MemoryTier.LONG_TERM,
                    importance=0.78,
                    confidence=0.82,
                    tags=["user_disclosure"],
                )


memory_coordinator = CognitiveMemoryCoordinator()
