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
    MemoryConsolidateRequest,
    MemoryEntryCreate,
    MemoryRecallRequest,
    MemoryRecallResponse,
    MemorySearchRequest,
    MemoryTier,
)
from decision_router.classifiers.llm_extractor import llm_extractor
from decision_router.config import settings

logger = logging.getLogger("decision_router.memory_coordinator")

_EXPLICIT_REMEMBER_PATTERNS = [
    re.compile(r"^\s*(?:please\s+)?(?:remember|note|save|keep in mind)(?:\s+that)?\s+(.+)$", re.IGNORECASE),
    re.compile(r"(?:মনে রাখবে|মনে রেখো|সেভ করে রাখো|লিখে রাখো)\s*(?:যে)?\s*(.+)", re.IGNORECASE),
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
    re.compile(r"\b(?:my name is|i am a|i work as|i live in|amar nam|ami)\b", re.IGNORECASE),
    re.compile(r"(?:আমার নাম|আমি পছন্দ করি|আমার প্রিয়|আমি থাকি|আমি কাজ করি)", re.IGNORECASE),
]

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
      - Post-turn: autonomously extracts, deduplicates, learns, and
        consolidates durable knowledge in background threads.
    """

    def __init__(self) -> None:
        self._service_down_until: float = 0.0
        self._learned_turn_counter: int = 0
        self._lock = threading.Lock()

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
                with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=1.6) as client:
                    resp = client.post("/api/v1/memory/recall", json=req.model_dump(mode="json"))
                    if resp.status_code == 200:
                        recalled = MemoryRecallResponse(**resp.json())
                        if recalled.formatted_context:
                            blocks.append(recalled.formatted_context)
            except Exception as e:
                self._service_down_until = time.monotonic() + 20.0
                logger.debug(f"Memory recall skipped (automation-service unreachable): {e}")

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
            req = MemorySearchRequest(query=query, include_archived=True, limit=limit, min_similarity=0.12)
            with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=2.0) as client:
                resp = client.post("/api/v1/memory/search", json=req.model_dump(mode="json"))
                if resp.status_code == 200:
                    return resp.json().get("results", [])
        except Exception:
            pass
        return []

    def capture_explicit_fast_memories(
        self,
        *,
        prompt: str,
        intent: str = "general_query",
        action_taken: Optional[str] = None,
        source: str = "auto_learned",
    ) -> bool:
        """
        Zero-token synchronous capture for explicit 'remember that...' requests and
        active working-state focus updates so the next turn sees them immediately.
        Returns True if user explicitly commanded Jarvis to remember something.
        """
        text = (prompt or "").strip()
        if not text:
            return False

        explicit_match = None
        for pat in _EXPLICIT_REMEMBER_PATTERNS:
            m = pat.search(text)
            if m and m.group(1).strip():
                explicit_match = m.group(1).strip()
                break

        if explicit_match:
            cat = MemoryCategory.PREFERENCE if any(w in explicit_match.lower() for w in ("prefer", "like", "always", "favorite", "পছন্দ")) else MemoryCategory.FACT
            self.store_memory_sync(
                content=explicit_match,
                category=cat,
                tier=MemoryTier.LONG_TERM,
                importance=0.92,
                confidence=0.95,
                source=source,
                tags=["explicit_user_memory"],
            )
            return True

        # Update Working Memory when performing workstation / research actions
        if action_taken and intent in ("file_management", "desktop_automation", "web_research", "reminder"):
            self.store_memory_sync(
                content=f"Recent task ({action_taken}): {text[:160]}",
                category=MemoryCategory.CONTEXT,
                tier=MemoryTier.WORKING,
                importance=0.6,
                confidence=0.9,
                source="working_state",
                tags=[intent, action_taken],
            )
        return False

    def schedule_learning(
        self,
        *,
        user_prompt: str,
        assistant_reply: str,
        history: Optional[List[Dict[str, Any]]] = None,
        intent: str = "general_query",
        action_taken: Optional[str] = None,
        source: str = "auto_learned",
    ) -> None:
        """
        Runs AI self-managed continuous learning in a background thread so
        user response latency stays zero.
        """
        clean_user = (user_prompt or "").strip()
        clean_reply = (assistant_reply or "").strip()
        if not clean_user or clean_user.lower().rstrip("!.?, ") in _TRIVIAL_PROMPTS:
            return
        if len(clean_user.split()) < 3 and not any(p.search(clean_user) for p in _PREFERENCE_PATTERNS):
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

        t = threading.Thread(
            target=self._run_continuous_learning,
            kwargs={
                "user_prompt": clean_user,
                "assistant_reply": clean_reply,
                "history": history or [],
                "intent": intent,
                "action_taken": action_taken,
                "source": source,
            },
            daemon=True,
        )
        t.start()

    @staticmethod
    def _is_noisy_working_note(note: str) -> bool:
        low = " ".join((note or "").lower().split())
        if len(low) < 10:
            return True
        noisy_phrases = (
            "user asked if ",
            "user asked to inspect",
            "user asked where ",
            "in bengali",
            "in bangla",
            "impatient about",
            "expressed frustration",
            "had to manually delete",
            "requested to clear",
            "requested to open ",
            "requested a list of ",
            "assist the user with",
            "feeling overwhelmed while developing",
        )
        return any(p in low for p in noisy_phrases)

    def _run_continuous_learning(
        self,
        *,
        user_prompt: str,
        assistant_reply: str,
        history: List[Dict[str, Any]],
        intent: str,
        action_taken: Optional[str],
        source: str,
    ) -> None:
        try:
            extracted = llm_extractor.extract_learned_memories(
                user_prompt=user_prompt,
                assistant_reply=assistant_reply,
                history=history,
                intent=intent,
                action_taken=action_taken,
            )

            stored_any = False
            if extracted:
                working_note = (extracted.get("working_note") or "").strip()
                if working_note and not self._is_noisy_working_note(working_note):
                    self.store_memory_sync(
                        content=working_note,
                        category=MemoryCategory.CONTEXT,
                        tier=MemoryTier.WORKING,
                        importance=0.62,
                        confidence=0.85,
                        source="working_state",
                        tags=["active_focus"],
                    )
                    stored_any = True

                for item in extracted.get("items") or []:
                    content = str(item.get("content") or "").strip()
                    if len(content) < 6:
                        continue
                    cat_raw = str(item.get("category") or "fact").lower()
                    tier_raw = str(item.get("tier") or "short_term").lower()
                    try:
                        cat = MemoryCategory(cat_raw)
                    except ValueError:
                        cat = MemoryCategory.FACT
                    try:
                        tier = MemoryTier(tier_raw)
                    except ValueError:
                        tier = MemoryTier.SHORT_TERM

                    importance = float(item.get("importance") or 0.65)
                    slot_key = str(item.get("slot_key") or "").strip() or None
                    tags = [str(t).strip() for t in (item.get("tags") or []) if str(t).strip()]
                    self.store_memory_sync(
                        content=content,
                        category=cat,
                        tier=tier,
                        importance=max(0.1, min(1.0, importance)),
                        confidence=0.86,
                        source=source,
                        tags=tags,
                        metadata={"slot_key": slot_key} if slot_key else {},
                    )
                    stored_any = True

            # Heuristic fallback if cloud extractor returned nothing on obvious self-disclosures
            if not stored_any and any(p.search(user_prompt) for p in _PREFERENCE_PATTERNS):
                self.store_memory_sync(
                    content=f"User stated: {user_prompt[:220]}",
                    category=MemoryCategory.PREFERENCE,
                    tier=MemoryTier.LONG_TERM,
                    importance=0.78,
                    confidence=0.82,
                    source=source,
                    tags=["user_disclosure"],
                )
                stored_any = True

            # Periodically run self-consolidation (STM -> LTM promotion, archival compression, dedup)
            if stored_any:
                with self._lock:
                    self._learned_turn_counter += 1
                    should_consolidate = self._learned_turn_counter % 8 == 0
                if should_consolidate and time.monotonic() >= self._service_down_until:
                    with httpx.Client(verify=shared_ssl_context(), base_url=settings.AUTOMATION_SERVICE_URL, timeout=3.0) as client:
                        client.post(
                            "/api/v1/memory/consolidate",
                            json=MemoryConsolidateRequest().model_dump(mode="json"),
                        )
        except Exception as e:
            logger.debug(f"Background memory learning skipped: {e}")


memory_coordinator = CognitiveMemoryCoordinator()
