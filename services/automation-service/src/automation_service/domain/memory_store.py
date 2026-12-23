from collections import OrderedDict
from datetime import datetime, timedelta, timezone
import logging
import time
from typing import Any, Dict, List, Optional
import uuid
import httpx
from core_security.http_tls import shared_ssl_context
from contracts.memory.models import (
    MemoryCategory,
    MemoryConsolidateRequest,
    MemoryConsolidateResponse,
    MemoryEntryCreate,
    MemoryEntryResponse,
    MemoryEntryUpdate,
    MemoryEventResponse,
    MemoryRecallRequest,
    MemoryRecallResponse,
    MemorySearchRequest,
    MemoryStatsResponse,
    MemoryTier,
)
from automation_service.config import settings
from automation_service.domain.memory_budget import (
    build_core_memory_block,
    is_durable_fact,
    summarize_session_turns,
)
from automation_service.repository.in_memory import memory_repo
from automation_service.repository.memory_scoring import (
    cosine_similarity,
    infer_tier,
    lexical_overlap_score,
    local_semantic_embedding,
    normalize_content_signature,
    score_memory_entry,
)

logger = logging.getLogger("automation_service.memory")


class ContextualMemoryStore:
    """
    Self-managed cognitive memory service supporting:
      - Working Memory (active goals, scratchpad, current session state)
      - Short-Term Memory (recent episodes & reasoning observations)
      - Long-Term Memory (durable facts, preferences, procedural skills)
      - Archival Memory (compressed summaries & cold historical records)
      - Recall Reinforcement & Consolidation (STM -> LTM promotion, dedup, aging)
    """

    def __init__(self, repo=memory_repo) -> None:
        self.repo = repo
        self._embed_cache: "OrderedDict[str, List[float]]" = OrderedDict()
        self._ollama_down_until: float = 0.0
        self._gemini_embed_down_until: float = 0.0

    def _get_repo(self):
        return self.repo

    def store_memory(self, req: MemoryEntryCreate) -> MemoryEntryResponse:
        repo = self._get_repo()
        now = datetime.now(timezone.utc)
        target_tier = infer_tier(req.category, req.tier)

        # 0. Strict fact gate for auto-learned Long-Term Memory entries
        if target_tier == MemoryTier.LONG_TERM and (req.source or "").lower() not in {"manual", "user", "explicit", "consolidated", "session_summary"}:
            durable, gate_reason = is_durable_fact(
                req.content,
                category=req.category,
                source=req.source,
                tags=req.tags,
            )
            if not durable:
                repo.log_event(
                    "fact_gate_rejected_ltm",
                    f"Demoted/skipped non-durable LTM candidate ({gate_reason}): {req.content[:65]}",
                )
                target_tier = MemoryTier.SHORT_TERM

        vector = self._get_embedding(req.content)

        # 1. Check slot supersession (e.g., user changed an explicit preference/fact slot)
        slot_key = str((req.metadata or {}).get("slot_key") or "").strip().lower()
        existing_active = repo.list(include_archived=False)
        if slot_key:
            for prev in existing_active:
                prev_slot = str((prev.metadata or {}).get("slot_key") or "").strip().lower()
                if prev_slot == slot_key and prev.content.strip().lower() != req.content.strip().lower():
                    archived_prev = prev.model_copy(
                        update={
                            "tier": MemoryTier.ARCHIVAL,
                            "archived": True,
                            "updated_at": now,
                            "metadata": {**(prev.metadata or {}), "superseded_reason": f"slot:{slot_key}"},
                        }
                    )
                    repo.save(archived_prev)
                    repo.log_event(
                        "superseded_to_archival",
                        f"Archived outdated memory for slot '{slot_key}': {prev.content[:60]}",
                        memory_id=prev.id,
                    )

        # 2. Smart deduplication & reinforcement
        sig = normalize_content_signature(req.content)
        vecs = repo.get_vectors([e.id for e in existing_active])
        for prev in existing_active:
            prev_sig = normalize_content_signature(prev.content)
            vec_sim = cosine_similarity(vector, vecs.get(prev.id)) if vector and vecs.get(prev.id) else 0.0
            lex_sim = lexical_overlap_score(req.content, prev.content)
            if (sig and prev_sig == sig) or vec_sim >= 0.91 or lex_sim >= 0.88:
                merged_tags = sorted(set((prev.tags or []) + (req.tags or [])))
                merged_meta = {**(prev.metadata or {}), **(req.metadata or {})}
                new_tier = prev.tier
                if prev.tier == MemoryTier.SHORT_TERM and prev.recall_count + 1 >= 2:
                    durable, _ = is_durable_fact(
                        prev.content,
                        category=prev.category,
                        source=prev.source,
                        tags=merged_tags,
                    )
                    if durable:
                        new_tier = MemoryTier.LONG_TERM
                reinforced = prev.model_copy(
                    update={
                        "tier": new_tier,
                        "importance": round(max(prev.importance, req.importance), 3),
                        "confidence": round(min(1.0, max(prev.confidence, req.confidence) + 0.04), 3),
                        "recall_count": prev.recall_count + 1,
                        "tags": merged_tags,
                        "metadata": merged_meta,
                        "updated_at": now,
                        "last_accessed_at": now,
                    }
                )
                saved = repo.save(reinforced, vector=vector)
                repo.log_event(
                    "reinforced_duplicate",
                    f"Reinforced existing {new_tier.value} memory (#{reinforced.recall_count}): {saved.content[:65]}",
                    memory_id=saved.id,
                )
                return saved

        # 3. Cap active Working Memory to keep scratchpad focused
        if target_tier == MemoryTier.WORKING:
            working_items = repo.list(tier=MemoryTier.WORKING, include_archived=False)
            if len(working_items) >= 8:
                for stale in working_items[7:]:
                    demoted = stale.model_copy(
                        update={
                            "tier": MemoryTier.SHORT_TERM if stale.importance >= 0.6 else MemoryTier.ARCHIVAL,
                            "archived": stale.importance < 0.6,
                            "updated_at": now,
                        }
                    )
                    repo.save(demoted)

        entry = MemoryEntryResponse(
            id=str(uuid.uuid4()),
            content=req.content.strip(),
            category=req.category,
            tier=target_tier,
            importance=req.importance,
            confidence=req.confidence,
            recall_count=0,
            source=req.source,
            tags=list(req.tags or []),
            archived=(target_tier == MemoryTier.ARCHIVAL),
            metadata=dict(req.metadata or {}),
            similarity=None,
            created_at=now,
            updated_at=now,
            last_accessed_at=None,
        )
        saved = repo.save(entry, vector=vector)
        repo.log_event(
            f"stored_{target_tier.value}",
            f"[{req.source}] Stored {target_tier.value}/{req.category.value}: {saved.content[:70]}",
            memory_id=saved.id,
        )
        return saved

    def update_memory(self, entry_id: str, patch: MemoryEntryUpdate) -> Optional[MemoryEntryResponse]:
        repo = self._get_repo()
        existing = repo.get(entry_id)
        if not existing:
            return None

        updates = patch.model_dump(exclude_none=True)
        if "archived" in updates and "tier" not in updates:
            updates["tier"] = MemoryTier.ARCHIVAL if updates["archived"] else (
                MemoryTier.LONG_TERM if existing.tier == MemoryTier.ARCHIVAL else existing.tier
            )
        elif updates.get("tier") == MemoryTier.ARCHIVAL and "archived" not in updates:
            updates["archived"] = True
        elif updates.get("tier") in (MemoryTier.WORKING, MemoryTier.SHORT_TERM, MemoryTier.LONG_TERM):
            updates.setdefault("archived", False)

        updates["updated_at"] = datetime.now(timezone.utc)
        new_vector = self._get_embedding(updates["content"]) if "content" in updates else None
        updated = existing.model_copy(update=updates)
        saved = repo.save(updated, vector=new_vector)
        repo.log_event(
            "updated_memory",
            f"Updated {saved.tier.value} memory: {saved.content[:65]}",
            memory_id=saved.id,
        )
        return saved

    def delete_memory(self, entry_id: str) -> bool:
        repo = self._get_repo()
        existing = repo.get(entry_id)
        if not existing:
            return False
        deleted = repo.delete(entry_id)
        if deleted:
            repo.log_event("deleted_memory", f"Deleted memory: {existing.content[:65]}", memory_id=entry_id)
        return deleted

    def search_memory(self, req: MemorySearchRequest) -> List[MemoryEntryResponse]:
        repo = self._get_repo()
        query_vector = self._get_embedding(req.query)
        return repo.search(
            query=req.query,
            query_vector=query_vector,
            category=req.category,
            tier=req.tier,
            include_archived=req.include_archived,
            limit=req.limit,
            min_similarity=req.min_similarity,
        )

    def recall_context(self, req: MemoryRecallRequest) -> MemoryRecallResponse:
        repo = self._get_repo()
        query_vector = self._get_embedding(req.query)
        now = datetime.now(timezone.utc)
        trace: List[str] = []

        # 1. Working Memory: always keep recent active scratchpad context
        working_all = repo.list(tier=MemoryTier.WORKING, include_archived=False)
        working = working_all[: req.limit_per_tier]
        if working:
            trace.append(f"Working Memory loaded {len(working)} active scratchpad item(s).")

        # 2. Short-Term Memory: blend semantic relevance with most recent episodic items
        stm_matches = repo.search(
            query=req.query,
            query_vector=query_vector,
            tier=MemoryTier.SHORT_TERM,
            include_archived=False,
            limit=req.limit_per_tier,
            min_similarity=0.14,
        )
        stm_recent = repo.list(tier=MemoryTier.SHORT_TERM, include_archived=False)[:2]
        seen_stm = {e.id for e in stm_matches}
        short_term = list(stm_matches) + [e for e in stm_recent if e.id not in seen_stm]
        short_term = short_term[: req.limit_per_tier]

        # 3. Long-Term Memory: facts, preferences, procedural habits, reasoning
        long_term = repo.search(
            query=req.query,
            query_vector=query_vector,
            tier=MemoryTier.LONG_TERM,
            include_archived=False,
            limit=req.limit_per_tier + 1,
            min_similarity=0.15,
        )
        # Always include highest-importance pinned/preference items if query is broad
        if len(long_term) < req.limit_per_tier:
            ltm_all = repo.list(tier=MemoryTier.LONG_TERM, include_archived=False)
            top_prefs = [
                e for e in sorted(ltm_all, key=lambda x: (x.importance, x.recall_count), reverse=True)
                if e.importance >= 0.75 and e.id not in {m.id for m in long_term}
            ]
            long_term.extend(top_prefs[: max(0, req.limit_per_tier - len(long_term))])

        # 4. Archival Memory: cold historical digests only when relevant
        archival: List[MemoryEntryResponse] = []
        if req.include_archival:
            archival = repo.search(
                query=req.query,
                query_vector=query_vector,
                tier=MemoryTier.ARCHIVAL,
                include_archived=True,
                limit=max(2, req.limit_per_tier - 1),
                min_similarity=0.25,
            )

        # 5. Recall reinforcement & autonomous STM -> LTM graduation
        recalled_ids = [e.id for e in (short_term + long_term + archival)]
        if req.reinforce and recalled_ids:
            updated_entries = repo.record_recall(recalled_ids)
            for item in updated_entries:
                if item.tier == MemoryTier.SHORT_TERM and (item.recall_count >= 3 or item.importance >= 0.78):
                    durable, _ = is_durable_fact(
                        item.content,
                        category=item.category,
                        source=item.source,
                        tags=item.tags,
                    )
                    if not durable:
                        continue
                    promoted = item.model_copy(
                        update={
                            "tier": MemoryTier.LONG_TERM,
                            "updated_at": now,
                        }
                    )
                    repo.save(promoted)
                    trace.append(f"Auto-promoted Short-Term memory '{promoted.content[:40]}...' to Long-Term.")
                    repo.log_event(
                        "auto_promoted_to_long_term",
                        f"Promoted after {promoted.recall_count} recalls: {promoted.content[:65]}",
                        memory_id=promoted.id,
                    )
            trace.append(f"Reinforced {len(updated_entries)} recalled memories.")

        formatted_context = self._format_recalled_prompt_block(
            working=working,
            short_term=short_term,
            long_term=long_term,
            archival=archival,
        )
        # Ensure budgeted Core Memory facts/preferences are present when recall is sparse
        if len(formatted_context) < 1000:
            core_candidates = repo.list(tier=MemoryTier.LONG_TERM, include_archived=False)
            core_block = build_core_memory_block(
                core_candidates,
                max_chars=max(240, 1200 - len(formatted_context)),
            )
            if core_block and not formatted_context:
                formatted_context = core_block
        return MemoryRecallResponse(
            working=working,
            short_term=short_term,
            long_term=long_term,
            archival=archival,
            formatted_context=formatted_context,
            reasoning_trace=trace,
        )

    def get_core_memory_block(self, *, max_chars: int = 1200) -> str:
        repo = self._get_repo()
        candidates = repo.list(include_archived=False)
        return build_core_memory_block(candidates, max_chars=max_chars)

    def get_tier_documents(self) -> Dict[str, Any]:
        """Compiles each cognitive memory tier into ONE clean editable text block."""
        repo = self._get_repo()
        all_items = repo.list(include_archived=True)
        grouped: Dict[str, List[str]] = {
            MemoryTier.LONG_TERM.value: [],
            MemoryTier.SHORT_TERM.value: [],
            MemoryTier.WORKING.value: [],
            MemoryTier.ARCHIVAL.value: [],
        }
        seen: Dict[str, set[str]] = {k: set() for k in grouped}
        for item in all_items:
            key = MemoryTier.ARCHIVAL.value if (item.archived or item.tier == MemoryTier.ARCHIVAL) else item.tier.value
            if key not in grouped:
                key = MemoryTier.LONG_TERM.value
            line = " ".join((item.content or "").split()).strip()
            if not line:
                continue
            sig = line.lower()
            if sig in seen[key]:
                continue
            seen[key].add(sig)
            grouped[key].append(line)

        return {
            "documents": {k: "\n".join(v) for k, v in grouped.items()},
            "counts": {k: len(v) for k, v in grouped.items()},
        }

    def replace_tier_document(self, tier: MemoryTier, text: str) -> Dict[str, Any]:
        """
        Replaces all entries in a memory tier with the user's single edited text box
        (one memory item per non-empty line, deduplicated case-insensitively).
        """
        repo = self._get_repo()
        existing = repo.list(include_archived=True)
        removed = 0
        for item in existing:
            is_match = (
                (item.archived or item.tier == MemoryTier.ARCHIVAL)
                if tier == MemoryTier.ARCHIVAL
                else (not item.archived and item.tier == tier)
            )
            if is_match:
                if repo.delete(item.id):
                    removed += 1

        # Parse non-empty lines, stripping optional leading bullet markers
        lines: List[str] = []
        seen_sigs: set[str] = set()
        for raw_line in (text or "").splitlines():
            cleaned = raw_line.strip()
            if cleaned.startswith(("- ", "• ", "* ")):
                cleaned = cleaned[2:].strip()
            if not cleaned:
                continue
            sig = cleaned.lower()
            if sig in seen_sigs:
                continue
            seen_sigs.add(sig)
            lines.append(cleaned)

        default_cat = {
            MemoryTier.LONG_TERM: MemoryCategory.FACT,
            MemoryTier.SHORT_TERM: MemoryCategory.EPISODIC,
            MemoryTier.WORKING: MemoryCategory.CONTEXT,
            MemoryTier.ARCHIVAL: MemoryCategory.SUMMARY,
        }.get(tier, MemoryCategory.NOTE)

        now = datetime.now(timezone.utc)
        saved_count = 0
        for line in lines:
            vec = self._get_embedding(line)
            entry = MemoryEntryResponse(
                id=str(uuid.uuid4()),
                content=line,
                category=default_cat,
                tier=tier,
                importance=0.85 if tier == MemoryTier.LONG_TERM else 0.6,
                confidence=1.0,
                recall_count=0,
                source="tier_document",
                tags=["tier_doc", tier.value],
                archived=(tier == MemoryTier.ARCHIVAL),
                metadata={},
                similarity=None,
                created_at=now,
                updated_at=now,
                last_accessed_at=None,
            )
            repo.save(entry, vector=vec)
            saved_count += 1

        repo.log_event(
            "tier_document_saved",
            f"Saved {tier.value} memory box ({saved_count} line(s), replaced {removed} old entries).",
        )
        return {
            "tier": tier.value,
            "removed": removed,
            "saved": saved_count,
            "text": "\n".join(lines),
        }

    def close_session(
        self,
        *,
        turns: List[dict],
        summary_override: Optional[str] = None,
        session_label: Optional[str] = None,
    ) -> Optional[MemoryEntryResponse]:
        text = (summary_override or "").strip() or summarize_session_turns(
            turns,
            max_bullets=3,
            session_label=session_label,
        )
        if not text:
            return None
        return self.store_memory(
            MemoryEntryCreate(
                content=text,
                category=MemoryCategory.SUMMARY,
                tier=MemoryTier.SHORT_TERM,
                importance=0.76,
                confidence=0.9,
                source="session_summary",
                tags=["session_summary", "last_session"],
                metadata={"session_label": session_label or "default"},
            )
        )

    def consolidate(self, req: MemoryConsolidateRequest) -> MemoryConsolidateResponse:
        repo = self._get_repo()
        now = datetime.now(timezone.utc)
        promoted = 0
        archived = 0
        deduped = 0
        expired_working = 0
        notes: List[str] = []

        # 1. Persist any AI-generated conversation summary digests into Archival
        for raw_summary in req.summary_notes:
            text = (raw_summary or "").strip()
            if not text:
                continue
            self.store_memory(
                MemoryEntryCreate(
                    content=text,
                    category=MemoryCategory.SUMMARY,
                    tier=MemoryTier.ARCHIVAL,
                    importance=0.65,
                    confidence=0.85,
                    source="consolidated",
                    tags=["session_summary"],
                )
            )
            notes.append(f"Stored archival summary: {text[:60]}")

        # 2. Expire stale Working Memory
        cutoff = now - timedelta(hours=req.working_ttl_hours)
        for item in repo.list(tier=MemoryTier.WORKING, include_archived=False):
            ref = item.updated_at if item.updated_at.tzinfo else item.updated_at.replace(tzinfo=timezone.utc)
            if ref < cutoff:
                new_tier = MemoryTier.SHORT_TERM if item.importance >= 0.65 else MemoryTier.ARCHIVAL
                repo.save(
                    item.model_copy(
                        update={
                            "tier": new_tier,
                            "archived": (new_tier == MemoryTier.ARCHIVAL),
                            "updated_at": now,
                        }
                    )
                )
                expired_working += 1

        # 3. Promote high-value durable Short-Term -> Long-Term (gated by is_durable_fact)
        stm_items = repo.list(tier=MemoryTier.SHORT_TERM, include_archived=False)
        remaining_stm: List[MemoryEntryResponse] = []
        for item in stm_items:
            meets_threshold = (
                item.recall_count >= req.stm_promotion_threshold
                or (item.importance >= 0.78 and item.confidence >= 0.8)
            )
            durable = False
            if meets_threshold:
                durable, _reason = is_durable_fact(
                    item.content,
                    category=item.category,
                    source=item.source,
                    tags=item.tags,
                )
            if meets_threshold and durable:
                repo.save(item.model_copy(update={"tier": MemoryTier.LONG_TERM, "updated_at": now}))
                promoted += 1
                repo.log_event(
                    "consolidated_stm_to_ltm",
                    f"Promoted STM -> LTM: {item.content[:65]}",
                    memory_id=item.id,
                )
            else:
                remaining_stm.append(item)

        # 4. Compress excess older low-importance STM into Archival
        if len(remaining_stm) > req.stm_max_active:
            # remaining_stm is sorted newest-first; archive tail items with lower importance
            excess = remaining_stm[req.stm_max_active :]
            for old in excess:
                repo.save(old.model_copy(update={"tier": MemoryTier.ARCHIVAL, "archived": True, "updated_at": now}))
                archived += 1

        # 5. Deduplicate active LTM memories
        ltm_items = repo.list(tier=MemoryTier.LONG_TERM, include_archived=False)
        kept_sigs: Dict[str, MemoryEntryResponse] = {}
        for item in ltm_items:
            sig = normalize_content_signature(item.content)
            if sig and sig in kept_sigs:
                keeper = kept_sigs[sig]
                repo.save(
                    keeper.model_copy(
                        update={
                            "recall_count": keeper.recall_count + item.recall_count + 1,
                            "importance": max(keeper.importance, item.importance),
                            "updated_at": now,
                        }
                    )
                )
                repo.delete(item.id)
                deduped += 1
            elif sig:
                kept_sigs[sig] = item

        if promoted or archived or deduped or expired_working:
            summary_msg = (
                f"Consolidation: +{promoted} promoted to LTM, {archived} archived, "
                f"{deduped} deduplicated, {expired_working} working expired."
            )
            notes.append(summary_msg)
            repo.log_event("consolidation_run", summary_msg)

        return MemoryConsolidateResponse(
            promoted_to_long_term=promoted,
            archived_count=archived,
            deduplicated_count=deduped,
            expired_working_count=expired_working,
            notes=notes,
        )

    @staticmethod
    def _format_recalled_prompt_block(
        *,
        working: List[MemoryEntryResponse],
        short_term: List[MemoryEntryResponse],
        long_term: List[MemoryEntryResponse],
        archival: List[MemoryEntryResponse],
    ) -> str:
        sections: List[str] = []

        def _fmt(entries: List[MemoryEntryResponse], prefix: str) -> str:
            lines = [prefix]
            for e in entries:
                lines.append(f"- [{e.category.value}] {e.content}")
            return "\n".join(lines)

        if working:
            sections.append(_fmt(working[:4], "[Working Memory — Active Focus & State]"))
        if short_term:
            sections.append(_fmt(short_term[:4], "[Short-Term Memory — Recent Episodes & Reasoning]"))
        if long_term:
            sections.append(_fmt(long_term[:5], "[Long-Term Memory — User Facts, Preferences & Skills]"))
        if archival:
            sections.append(_fmt(archival[:3], "[Archival Memory — Historical Recall]"))

        joined = "\n\n".join(sections)
        if len(joined) > 1500:
            joined = joined[:1497].rstrip() + "..."
        return joined

    def _get_embedding(self, text: str) -> List[float]:
        """
        Generates semantic embedding vectors:
        1. Local cached hit
        2. Local Ollama (when reachable)
        3. Gemini Embedding (gemini-embedding-001 when GEMINI_API_KEY configured)
        4. Multilingual offline char-3gram hashing vector fallback (always available)
        """
        key = " ".join((text or "").lower().split())[:400]
        if key in self._embed_cache:
            self._embed_cache.move_to_end(key)
            return self._embed_cache[key]

        vec: Optional[List[float]] = None
        now_m = time.monotonic()

        # Optional local Ollama embedding
        if settings.EMBEDDING_PROVIDER in ("auto", "ollama") and now_m >= self._ollama_down_until:
            try:
                with httpx.Client(verify=shared_ssl_context(), base_url=settings.OLLAMA_BASE_URL, timeout=1.2) as client:
                    res = client.post(
                        "/api/embeddings",
                        json={"model": settings.EMBEDDING_MODEL, "prompt": text},
                    )
                    if res.status_code == 200 and res.json().get("embedding"):
                        vec = res.json()["embedding"]
            except Exception:
                self._ollama_down_until = now_m + 60.0

        # Gemini multilingual embedding (Bangla + English) if online and configured
        if vec is None and settings.GEMINI_API_KEY and settings.EMBEDDING_PROVIDER in ("auto", "gemini") and now_m >= self._gemini_embed_down_until:
            headers = {"Content-Type": "application/json", "x-goog-api-key": settings.GEMINI_API_KEY}
            embed_candidates = list(dict.fromkeys([
                settings.EMBEDDING_MODEL or "gemini-embedding-2",
                "gemini-embedding-2",
                "gemini-embedding-001",
            ]))
            for model_name in embed_candidates:
                try:
                    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:embedContent"
                    payload = {
                        "model": f"models/{model_name}",
                        "content": {"parts": [{"text": text[:1000]}]},
                        "outputDimensionality": 256,
                    }
                    with httpx.Client(verify=shared_ssl_context(), timeout=2.5, headers=headers) as client:
                        res = client.post(url, json=payload)
                        if res.status_code == 200:
                            emb = (res.json().get("embedding") or {}).get("values")
                            if emb:
                                vec = [float(x) for x in emb]
                                break
                        elif res.status_code == 404:
                            continue
                        elif res.status_code in (400, 429, 503):
                            self._gemini_embed_down_until = now_m + (900.0 if res.status_code == 429 else 180.0)
                            break
                except Exception:
                    self._gemini_embed_down_until = now_m + 120.0
                    break

        if vec is None:
            vec = local_semantic_embedding(text, dim=128)

        self._embed_cache[key] = vec
        self._embed_cache.move_to_end(key)
        if len(self._embed_cache) > 128:
            self._embed_cache.popitem(last=False)
        return vec


contextual_memory_store = ContextualMemoryStore()
