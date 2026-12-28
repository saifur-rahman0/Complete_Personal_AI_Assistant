from datetime import datetime, timedelta, timezone
import logging
from typing import Any, Dict, List, Optional
import uuid
from contracts.memory.models import (
    ArchiveCleanResponse,
    MemoryApplyRequest,
    MemoryApplyResponse,
    MemoryCategory,
    MemoryConsolidateRequest,
    MemoryConsolidateResponse,
    MemoryEntryCreate,
    MemoryEntryResponse,
    MemoryEntryUpdate,
    MemoryOperation,
    MemoryRecallRequest,
    MemoryRecallResponse,
    MemorySearchRequest,
    MemoryStatsResponse,
    MemoryTier,
)
from automation_service.domain.memory_embedding import MemoryEmbedder, is_local_vector
from automation_service.domain.memory_budget import (
    build_core_memory_block,
    is_durable_fact,
    summarize_session_turns,
)
from automation_service.domain.memory_sorting import sort_memory
from automation_service.repository.in_memory import memory_repo
from automation_service.repository.memory_scoring import (
    cosine_similarity,
    infer_tier,
    lexical_overlap_score,
    normalize_content_signature,
)

logger = logging.getLogger("automation_service.memory")


# Below this score a memory has nothing to do with the question.
_RELEVANT = 0.32
_CLEARLY_RELEVANT = 0.5
_CORE_CHARS = 900
_CONTEXT_CHARS = 2000
_MAX_WORKING = 8
_VECTORS_REFRESHED_PER_RUN = 40
_NEVER_RECALLED = ("forgotten", "replaced_by", "superseded_reason", "noise")
# Tags that say the user asked for this memory. They follow it when it is merged into another entry.
_KEPT_TAGS = {"explicit_user_memory", "standing_instruction", "pinned", "core"}
_NOT_WORTH_KEEPING = {
    "about_the_assistant",
    "passing_state",
    "scolding_or_complaint",
    "trivial_capability_or_task",
    "transient_tool_output",
    "transient_system_log",
    "transient_telemetry",
}
_ORGANIZED = "memory_organized"


def _aware(moment: datetime) -> datetime:
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def is_recallable(entry: MemoryEntryResponse) -> bool:
    """False for archived entries that were forgotten, replaced by a newer one, or judged to be noise."""
    return not any((entry.metadata or {}).get(key) for key in _NEVER_RECALLED)


# Archived events may still be asked about for a while.
_KEEP_EVENTS_DAYS = 14


def _slot_of(entry: MemoryEntryResponse) -> str:
    return str((entry.metadata or {}).get("slot_key") or "").strip().lower()


class ContextualMemoryStore:
    """
    The assistant's memory about the user:
      - Working: what this session is about. One entry per slot, archived after a few hours.
      - Short-term: things that matter for some days. Archived after about a week without a change.
      - Long-term: lasting facts, preferences and standing rules.
      - Archive: everything that is no longer active. Nothing is deleted unless the user does it on the Memory page.
    A short-term entry becomes long-term only when the user says it again, never because it was recalled often.
    """

    def __init__(self, repo=memory_repo) -> None:
        self.repo = repo
        self._embedder = MemoryEmbedder()

    def _get_repo(self):
        return self.repo

    def store_memory(self, req: MemoryEntryCreate) -> MemoryEntryResponse:
        repo = self._get_repo()
        now = datetime.now(timezone.utc)
        if req.category is None:
            kind, usual_tier = sort_memory(req.content)
            req = req.model_copy(update={"category": kind, "tier": req.tier or usual_tier})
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
                if gate_reason in _NOT_WORTH_KEEPING:
                    target_tier = MemoryTier.ARCHIVAL
                    req = req.model_copy(update={"metadata": {**(req.metadata or {}), "noise": gate_reason}})
                else:
                    target_tier = MemoryTier.SHORT_TERM

        vector = self._get_embedding(req.content)

        # 1. Check slot supersession (e.g., user changed an explicit preference/fact slot)
        slot_key = str((req.metadata or {}).get("slot_key") or "").strip().lower()
        superseded: set[str] = set()
        existing_active = repo.list(include_archived=False)
        if slot_key and target_tier == MemoryTier.WORKING:
            current = next(
                (e for e in existing_active if e.tier == MemoryTier.WORKING and _slot_of(e) == slot_key), None
            )
            if current is not None:
                # The focus of the session just moves on; its former wording is worth nothing later.
                return repo.save(
                    current.model_copy(update={"content": req.content.strip(), "importance": req.importance, "updated_at": now}),
                    vector=vector,
                )
        if slot_key and target_tier != MemoryTier.ARCHIVAL:
            for prev in existing_active:
                if _slot_of(prev) == slot_key and prev.content.strip().lower() != req.content.strip().lower():
                    archived_prev = prev.model_copy(
                        update={
                            "tier": MemoryTier.ARCHIVAL,
                            "archived": True,
                            "updated_at": now,
                            "metadata": {**(prev.metadata or {}), "superseded_reason": f"slot:{slot_key}"},
                        }
                    )
                    repo.save(archived_prev)
                    superseded.add(prev.id)
                    repo.log_event(
                        "superseded_to_archival",
                        f"Archived outdated memory for slot '{slot_key}': {prev.content[:60]}",
                        memory_id=prev.id,
                    )

        # 2. Smart deduplication & reinforcement
        sig = normalize_content_signature(req.content)
        existing_active = [e for e in existing_active if e.id not in superseded] if target_tier != MemoryTier.ARCHIVAL else []
        vecs = repo.get_vectors([e.id for e in existing_active])
        for prev in existing_active:
            prev_sig = normalize_content_signature(prev.content)
            vec_sim = cosine_similarity(vector, vecs.get(prev.id)) if vector and vecs.get(prev.id) else 0.0
            lex_sim = lexical_overlap_score(req.content, prev.content)
            if (sig and prev_sig == sig) or vec_sim >= 0.91 or lex_sim >= 0.88:
                merged_tags = sorted(set((prev.tags or []) + (req.tags or [])))
                mentions = int((prev.metadata or {}).get("mentions") or 1) + 1
                merged_meta = {**(prev.metadata or {}), **(req.metadata or {}), "mentions": mentions}
                new_tier = MemoryTier.LONG_TERM if target_tier == MemoryTier.LONG_TERM else prev.tier
                if prev.tier == MemoryTier.SHORT_TERM and mentions >= 2:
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
            for stale in working_items[_MAX_WORKING - 1 :]:
                repo.save(stale.model_copy(update={"tier": MemoryTier.ARCHIVAL, "archived": True}))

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
        found = self._get_repo().search(
            query=req.query,
            query_vector=self._get_embedding(req.query),
            category=req.category,
            tier=req.tier,
            include_archived=req.include_archived,
            limit=req.limit * 4,
            min_similarity=req.min_similarity,
        )
        return [e for e in found if is_recallable(e)][: req.limit]

    def recall_context(self, req: MemoryRecallRequest) -> MemoryRecallResponse:
        """
        What the model should know for this question: who the user is (always), the memories that have to do with it,
        what the session is about, and the newest events of the last days.
        """
        repo = self._get_repo()
        now = datetime.now(timezone.utc)
        limit = req.limit_per_tier
        active = [e for e in repo.list(include_archived=False) if is_recallable(e)]
        hits = [
            e
            for e in repo.search(
                query=req.query,
                query_vector=self._get_embedding(req.query),
                include_archived=req.include_archival,
                limit=200,
                min_similarity=_RELEVANT,
            )
            if is_recallable(e)
        ]

        def _hits(tier: MemoryTier, count: int, at_least: float = _RELEVANT) -> List[MemoryEntryResponse]:
            wanted = [
                e for e in hits
                if (MemoryTier.ARCHIVAL if e.archived else e.tier) == tier and (e.similarity or 0.0) >= at_least
            ]
            return wanted[:count]

        fresh_since = now - timedelta(hours=MemoryConsolidateRequest().working_ttl_hours)
        working = [e for e in active if e.tier == MemoryTier.WORKING and _aware(e.updated_at) >= fresh_since][:limit]
        long_term = _hits(MemoryTier.LONG_TERM, limit + 1)
        short_term = _hits(MemoryTier.SHORT_TERM, limit)
        known = {e.id for e in short_term}
        newest = [e for e in active if e.tier == MemoryTier.SHORT_TERM and e.id not in known][:2]
        short_term = (short_term + newest)[:limit]
        archival = _hits(MemoryTier.ARCHIVAL, 2, _CLEARLY_RELEVANT) if req.include_archival else []

        related_ids = {e.id for e in long_term}
        core = build_core_memory_block([e for e in active if e.id not in related_ids], max_chars=_CORE_CHARS)
        recalled = [e.id for e in long_term + archival] + sorted(known)
        if req.reinforce and recalled:
            repo.record_recall(recalled)
        return MemoryRecallResponse(
            working=working,
            short_term=short_term,
            long_term=long_term,
            archival=archival,
            formatted_context=self._format_recalled_prompt_block(
                core=core, working=working, short_term=short_term, long_term=long_term, archival=archival
            ),
            reasoning_trace=[
                f"{len(long_term)} long-term, {len(short_term)} short-term, {len(working)} working and "
                f"{len(archival)} archived memories; profile of {len(core)} characters."
            ],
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
        existing = [
            item
            for item in repo.list(include_archived=True)
            if ((item.archived or item.tier == MemoryTier.ARCHIVAL) if tier == MemoryTier.ARCHIVAL else (not item.archived and item.tier == tier))
        ]

        # Parse non-empty lines, stripping optional leading bullet markers
        lines: List[str] = []
        seen_sigs: set[str] = set()
        for raw_line in (text or "").splitlines():
            cleaned = raw_line.strip()
            if cleaned.startswith(("- ", "• ", "* ")):
                cleaned = cleaned[2:].strip()
            if not cleaned:
                continue
            sig = " ".join(cleaned.split()).lower()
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

        # Lines the user did not touch keep their entry, with its age, tags and vector.
        kept_lines: set[str] = set()
        removed = 0
        for item in existing:
            line = " ".join((item.content or "").split()).lower()
            if line in seen_sigs:
                kept_lines.add(line)
            elif repo.delete(item.id):
                removed += 1
        new_lines = [line for line in lines if " ".join(line.split()).lower() not in kept_lines]

        now = datetime.now(timezone.utc)
        for line, vec in zip(new_lines, self._embedder.embed_many(new_lines)):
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

        repo.log_event(
            "tier_document_saved",
            f"Saved {tier.value} memory box ({len(lines)} line(s), {len(new_lines)} new, {removed} removed).",
        )
        return {
            "tier": tier.value,
            "removed": removed,
            "saved": len(lines),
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

        # 2. The focus of a finished session goes to the archive
        cutoff = now - timedelta(hours=req.working_ttl_hours)
        for item in repo.list(tier=MemoryTier.WORKING, include_archived=False):
            if _aware(item.updated_at) < cutoff:
                repo.save(item.model_copy(update={"tier": MemoryTier.ARCHIVAL, "archived": True}))
                expired_working += 1

        # 3. Short-term entries that the user said more than once become long-term
        remaining_stm: List[MemoryEntryResponse] = []
        for item in repo.list(tier=MemoryTier.SHORT_TERM, include_archived=False):
            said_again = int((item.metadata or {}).get("mentions") or 1) >= req.stm_promotion_threshold
            if said_again and is_durable_fact(item.content, category=item.category, source=item.source, tags=item.tags)[0]:
                repo.save(item.model_copy(update={"tier": MemoryTier.LONG_TERM}))
                promoted += 1
                repo.log_event("consolidated_stm_to_ltm", f"Promoted STM -> LTM: {item.content[:65]}", memory_id=item.id)
            else:
                remaining_stm.append(item)

        # 4. Old short-term entries, and those beyond the limit, go to the archive (the list is newest first)
        stm_cutoff = now - timedelta(days=req.stm_ttl_days)
        for position, old in enumerate(remaining_stm):
            if position >= req.stm_max_active or _aware(old.updated_at) < stm_cutoff:
                repo.save(old.model_copy(update={"tier": MemoryTier.ARCHIVAL, "archived": True}))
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
                            "recall_count": keeper.recall_count + item.recall_count,
                            "importance": max(keeper.importance, item.importance),
                        }
                    )
                )
                self._archive_replaced(item, keeper.id)
                deduped += 1
            elif sig:
                kept_sigs[sig] = item

        self._refresh_local_vectors()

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

    def clean_archive(
        self, *, confirmed: bool, everything: bool = False, older_than_days: int = 0, by: str = "The user"
    ) -> ArchiveCleanResponse:
        """
        Deletes what the archive holds without any use: notes of finished sessions, copies that live on in another entry, and
        old events. Facts, preferences and rules stay unless `everything` should go. Only counts until it is confirmed,
        because it cannot be undone.
        """
        repo = self._get_repo()
        now = datetime.now(timezone.utc)
        old_event, newest = now - timedelta(days=_KEEP_EVENTS_DAYS), now - timedelta(days=older_than_days)
        archived = [e for e in repo.list(include_archived=True) if e.archived]
        useless = [
            e for e in archived
            if _aware(e.updated_at) <= newest and (
                everything or e.category in (MemoryCategory.CONTEXT, MemoryCategory.REASONING)
                or (e.metadata or {}).get("replaced_by") or (e.metadata or {}).get("noise")
                or (e.category == MemoryCategory.EPISODIC and _aware(e.updated_at) < old_event)
            )
        ]
        removed = sum(repo.delete(e.id) for e in useless) if confirmed else 0
        if removed:
            repo.log_event("archive_cleaned", f"{by} removed {removed} {'entries' if everything else 'old notes and copies'} from the archive for good")
        return ArchiveCleanResponse(removable=len(useless), kept=len(archived) - len(useless), removed=removed)

    def _archive_replaced(self, entry: MemoryEntryResponse, replaced_by: str) -> None:
        self._get_repo().save(
            entry.model_copy(
                update={
                    "tier": MemoryTier.ARCHIVAL,
                    "archived": True,
                    "metadata": {**(entry.metadata or {}), "replaced_by": replaced_by},
                }
            )
        )

    def _refresh_local_vectors(self) -> None:
        """Entries stored while the embedding model was unreachable get their real vector later."""
        repo = self._get_repo()
        active = repo.list(include_archived=False)
        vectors = repo.get_vectors([e.id for e in active])
        waiting = [e for e in active if e.id in vectors and is_local_vector(vectors[e.id])][:_VECTORS_REFRESHED_PER_RUN]
        if not waiting:
            return
        for entry, vector in zip(waiting, self._embedder.embed_many([e.content for e in waiting])):
            if not is_local_vector(vector):
                repo.save(entry, vector=vector)

    def stats(self) -> MemoryStatsResponse:
        repo = self._get_repo()
        stored = 0
        organized_at: Optional[datetime] = None
        for event in repo.list_events(limit=500):
            if event.event_type == _ORGANIZED:
                organized_at = event.created_at
                break
            if event.event_type in ("stored_long_term", "stored_short_term"):
                stored += 1
        return repo.stats().model_copy(update={"last_organized_at": organized_at, "stored_since_organized": stored})

    def apply_operations(self, req: MemoryApplyRequest) -> MemoryApplyResponse:
        """
        Applies the changes that the memory curator (or the user, by voice or chat) decided on.
        A new entry is saved before the ones it replaces are archived, so an interruption can only leave a duplicate.
        """
        repo = self._get_repo()
        result = MemoryApplyResponse()
        by_id = {e.id: e for e in repo.list(include_archived=True)}
        additions = [op for op in req.operations if op.op == "add" and (op.content or "").strip()]
        vectors = dict(zip(map(id, additions), self._embedder.embed_many([str(op.content) for op in additions])))

        for op in req.operations:
            if op.op == "add":
                if id(op) not in vectors:
                    result.skipped.append("add without content")
                    continue
                entry = self._add_replacing(op, req.source, vectors[id(op)], by_id, result)
                by_id[entry.id] = entry
                result.entries.append(entry)
                result.added += 1
                continue
            target = by_id.get(op.id or "")
            if target is None:
                result.skipped.append(f"{op.op}: no memory with id {op.id}")
            elif op.op == "archive":
                meta = {**(target.metadata or {}), "archived_reason": op.reason or "no longer needed"}
                if op.forget:
                    meta["forgotten"] = True
                by_id[target.id] = repo.save(
                    target.model_copy(update={"tier": MemoryTier.ARCHIVAL, "archived": True, "metadata": meta})
                )
                result.archived += 1
                repo.log_event("archived_memory", f"{op.reason or 'Archived'}: {target.content[:90]}", memory_id=target.id)
            else:
                tier = op.tier if op.tier != MemoryTier.ARCHIVAL else MemoryTier.LONG_TERM
                meta = {k: v for k, v in (target.metadata or {}).items() if k not in (*_NEVER_RECALLED, "archived_reason")}
                restored = repo.save(
                    target.model_copy(
                        update={"tier": tier, "archived": False, "metadata": meta, "updated_at": datetime.now(timezone.utc)}
                    )
                )
                by_id[target.id] = restored
                result.entries.append(restored)
                result.restored += 1
                repo.log_event("restored_memory", f"Restored: {target.content[:90]}", memory_id=target.id)

        if req.organized:
            repo.log_event(
                _ORGANIZED,
                f"Tidied the memory: {result.added} kept or rewritten, {result.archived} archived, {result.restored} brought back.",
            )
        return result

    def _add_replacing(
        self,
        op: MemoryOperation,
        source: str,
        vector: List[float],
        by_id: Dict[str, MemoryEntryResponse],
        result: MemoryApplyResponse,
    ) -> MemoryEntryResponse:
        repo = self._get_repo()
        now = datetime.now(timezone.utc)
        content = str(op.content).strip()
        signature = normalize_content_signature(content)
        replaced = [by_id[i] for i in dict.fromkeys(op.replaces) if i in by_id]
        slot = (op.slot_key or "").strip().lower()
        if slot and op.tier != MemoryTier.ARCHIVAL:
            # A slot holds one value, e.g. the user's name; an older value is outdated.
            seen = {e.id for e in replaced}
            replaced += [e for e in by_id.values() if not e.archived and _slot_of(e) == slot and e.id not in seen]
        same = next((e for e in replaced if normalize_content_signature(e.content) == signature), None) or next(
            (e for e in by_id.values() if not e.archived and normalize_content_signature(e.content) == signature), None
        )
        tags = sorted({t for e in replaced for t in e.tags if t in _KEPT_TAGS} | set(same.tags if same else []))
        meta: Dict[str, Any] = {**((same.metadata or {}) if same else {}), **({"slot_key": slot} if slot else {})}
        for key in (*_NEVER_RECALLED, "archived_reason"):
            meta.pop(key, None)
        entry = MemoryEntryResponse(
            id=same.id if same else str(uuid.uuid4()),
            content=content,
            category=op.category,
            tier=op.tier,
            importance=op.importance,
            confidence=max([0.85, *(e.confidence for e in replaced)]),
            recall_count=same.recall_count if same else 0,
            source=same.source if same else source,
            tags=tags,
            archived=op.tier == MemoryTier.ARCHIVAL,
            metadata=meta,
            created_at=min([same.created_at if same else now, *(e.created_at for e in replaced)], key=_aware),
            updated_at=same.updated_at if same and not same.archived else now,
            last_accessed_at=same.last_accessed_at if same else None,
        )
        repo.save(entry, vector=vector)
        for old in replaced:
            if old.id != entry.id:
                self._archive_replaced(old, entry.id)
                if not old.archived:
                    result.archived += 1
        if same is None:
            merged = f" (from {len(replaced)} older)" if replaced else ""
            repo.log_event(f"stored_{op.tier.value}", f"[{source}] {content[:110]}{merged}", memory_id=entry.id)
        return entry

    @staticmethod
    def _format_recalled_prompt_block(
        *,
        core: str,
        working: List[MemoryEntryResponse],
        short_term: List[MemoryEntryResponse],
        long_term: List[MemoryEntryResponse],
        archival: List[MemoryEntryResponse],
    ) -> str:
        """The most useful parts come first, because the text is cut at a fixed length."""
        sections = [core] if core else []
        for heading, entries in (
            ("[Long-Term Memory — Related to this question]", long_term),
            ("[Working Memory — What this session is about]", working),
            ("[Short-Term Memory — The last days]", short_term),
            ("[Archival Memory — Older, may be outdated]", archival),
        ):
            if entries:
                sections.append("\n".join([heading, *(f"- [{e.category.value}] {e.content}" for e in entries)]))
        joined = "\n\n".join(sections)
        return joined if len(joined) <= _CONTEXT_CHARS else joined[: _CONTEXT_CHARS - 3].rstrip() + "..."

    def _get_embedding(self, text: str) -> List[float]:
        return self._embedder.embed(text)


contextual_memory_store = ContextualMemoryStore()
