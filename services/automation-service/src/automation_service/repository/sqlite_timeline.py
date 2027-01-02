"""Relational SQLite repository for Job Applications, multi-phase Date Ranges, and Calendar Sync."""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Tuple
from uuid import uuid4

from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from contracts.timeline.models import (
    ItemPhaseResponse,
    PhaseStatus,
    PhaseTemplate,
    TrackedItemKind,
    TrackedItemResponse,
    TrackedItemStatus,
)

# (kind, slug, label, color_hex, sort_order, is_terminal)
_DEFAULT_TEMPLATES: List[Tuple[str, str, str, str, int, int]] = [
    # Job Application pipeline
    ("job_application", "wishlist", "Open / Wishlist", "#62B8F5", 0, 0),
    ("job_application", "applied", "Applied", "#2DD4BF", 1, 0),
    ("job_application", "assessment", "Assessment", "#F2B84B", 2, 0),
    ("job_application", "tech_interview", "Tech Interview", "#A78BFA", 3, 0),
    ("job_application", "hr_interview", "HR Interview", "#86EADD", 4, 0),
    ("job_application", "offer", "Offer", "#52CC7E", 5, 1),
    ("job_application", "rejected", "Rejected", "#F4737C", 6, 1),
    # Exam pipeline
    ("exam", "registration", "Registration", "#62B8F5", 0, 0),
    ("exam", "preparation", "Preparation", "#F2B84B", 1, 0),
    ("exam", "exam_day", "Exam", "#A78BFA", 2, 0),
    ("exam", "result", "Result", "#52CC7E", 3, 1),
    # Project pipeline
    ("project", "planning", "Planning", "#62B8F5", 0, 0),
    ("project", "in_progress", "In Progress", "#2DD4BF", 1, 0),
    ("project", "review", "Review", "#F2B84B", 2, 0),
    ("project", "done", "Done", "#52CC7E", 3, 1),
    # Trip pipeline
    ("trip", "idea", "Idea", "#62B8F5", 0, 0),
    ("trip", "booked", "Booked", "#F2B84B", 1, 0),
    ("trip", "traveling", "Traveling", "#2DD4BF", 2, 0),
    ("trip", "completed", "Completed", "#52CC7E", 3, 1),
    # Subscription pipeline
    ("subscription", "trial", "Trial", "#62B8F5", 0, 0),
    ("subscription", "active", "Active", "#52CC7E", 1, 0),
    ("subscription", "renewal_due", "Renewal Due", "#F2B84B", 2, 0),
    ("subscription", "cancelled", "Cancelled", "#F4737C", 3, 1),
    # Generic / Other pipeline
    ("other", "planned", "Planned", "#62B8F5", 0, 0),
    ("other", "in_progress", "In Progress", "#2DD4BF", 1, 0),
    ("other", "completed", "Completed", "#52CC7E", 2, 1),
]


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _parse_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    text = raw.strip().replace("Z", "+00:00")
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _slugify(value: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", value.strip().lower()).strip("_")
    return s[:50] or f"phase_{uuid4().hex[:6]}"


class SqliteTimelineRepository:
    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = str(db_path or resolve_unified_db_path())
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = connect_sqlite_wal(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def _init_schema(self) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS phase_templates (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    kind TEXT NOT NULL,
                    slug TEXT NOT NULL,
                    label TEXT NOT NULL,
                    color_hex TEXT NOT NULL DEFAULT '#2DD4BF',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    is_terminal INTEGER NOT NULL DEFAULT 0,
                    is_default INTEGER NOT NULL DEFAULT 0,
                    UNIQUE (user_id, kind, slug)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS tracked_items (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    kind TEXT NOT NULL DEFAULT 'job_application',
                    title TEXT NOT NULL,
                    organization TEXT NOT NULL DEFAULT '',
                    url TEXT NOT NULL DEFAULT '',
                    location TEXT NOT NULL DEFAULT '',
                    overall_status TEXT NOT NULL DEFAULT 'active',
                    priority TEXT NOT NULL DEFAULT 'normal',
                    start_date TEXT,
                    end_date TEXT,
                    note_id TEXT,
                    metadata_json TEXT NOT NULL DEFAULT '{}',
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS item_phases (
                    id TEXT PRIMARY KEY,
                    item_id TEXT NOT NULL REFERENCES tracked_items(id) ON DELETE CASCADE,
                    phase_type TEXT NOT NULL,
                    title TEXT NOT NULL DEFAULT '',
                    start_at TEXT NOT NULL,
                    end_at TEXT,
                    all_day INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'active',
                    sort_order INTEGER NOT NULL DEFAULT 0,
                    outcome_note TEXT NOT NULL DEFAULT '',
                    location_or_link TEXT NOT NULL DEFAULT '',
                    calendar_event_id TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS calendar_links (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    local_type TEXT NOT NULL,
                    local_id TEXT NOT NULL,
                    provider TEXT NOT NULL DEFAULT 'google',
                    external_calendar_id TEXT NOT NULL,
                    external_event_id TEXT NOT NULL,
                    etag TEXT,
                    sync_direction TEXT NOT NULL DEFAULT 'two_way',
                    last_synced_at TEXT,
                    sync_state TEXT NOT NULL DEFAULT 'synced',
                    UNIQUE (user_id, provider, local_type, local_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS google_calendar_events (
                    id TEXT PRIMARY KEY,
                    user_id TEXT NOT NULL DEFAULT 'default',
                    calendar_id TEXT NOT NULL,
                    external_event_id TEXT NOT NULL,
                    summary TEXT NOT NULL DEFAULT '',
                    description TEXT NOT NULL DEFAULT '',
                    location TEXT NOT NULL DEFAULT '',
                    start_at TEXT NOT NULL,
                    end_at TEXT,
                    all_day INTEGER NOT NULL DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'confirmed',
                    etag TEXT,
                    html_link TEXT,
                    updated_at TEXT NOT NULL,
                    UNIQUE (user_id, calendar_id, external_event_id)
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS calendar_sync_state (
                    user_id TEXT NOT NULL DEFAULT 'default',
                    provider TEXT NOT NULL DEFAULT 'google',
                    calendar_id TEXT NOT NULL DEFAULT '',
                    sync_token TEXT,
                    last_sync_at TEXT,
                    last_error TEXT,
                    ics_token_hash TEXT,
                    PRIMARY KEY (user_id, provider)
                )
                """
            )
            conn.execute("CREATE INDEX IF NOT EXISTS idx_tracked_items_user_kind ON tracked_items(user_id, kind, overall_status)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_item_phases_item ON item_phases(item_id, sort_order, start_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_item_phases_range ON item_phases(start_at, end_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_google_events_range ON google_calendar_events(user_id, start_at, end_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_calendar_links_ext ON calendar_links(provider, external_event_id)")
            self._seed_default_templates(conn, "default")

    def _seed_default_templates(self, conn: sqlite3.Connection, user_id: str) -> None:
        for kind, slug, label, color, order, terminal in _DEFAULT_TEMPLATES:
            tid = f"pt_{user_id}_{kind}_{slug}"
            conn.execute(
                """
                INSERT OR IGNORE INTO phase_templates
                    (id, user_id, kind, slug, label, color_hex, sort_order, is_terminal, is_default)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1)
                """,
                (tid, user_id, kind, slug, label, color, order, terminal),
            )

    def _ensure_templates(self, conn: sqlite3.Connection, user_id: str) -> None:
        # Always INSERT OR IGNORE missing defaults so newly added categories (e.g. subscription, other)
        # automatically appear on existing databases without overwriting user edits.
        self._seed_default_templates(conn, user_id)

    # ------------------------------------------------------------------
    # Phase Templates
    # ------------------------------------------------------------------

    def _row_to_template(self, r: sqlite3.Row) -> PhaseTemplate:
        return PhaseTemplate(
            id=r["id"],
            kind=TrackedItemKind(r["kind"]),
            slug=r["slug"],
            label=r["label"],
            color_hex=r["color_hex"],
            sort_order=int(r["sort_order"] or 0),
            is_terminal=bool(r["is_terminal"]),
            is_default=bool(r["is_default"]),
        )

    def list_templates(self, user_id: str = "default", kind: Optional[TrackedItemKind] = None) -> List[PhaseTemplate]:
        with self._lock, closing(self._connect()) as conn:
            self._ensure_templates(conn, user_id)
            if kind:
                rows = conn.execute(
                    "SELECT * FROM phase_templates WHERE user_id = ? AND kind = ? ORDER BY sort_order, label",
                    (user_id, kind.value),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM phase_templates WHERE user_id = ? ORDER BY kind, sort_order, label",
                    (user_id,),
                ).fetchall()
            return [self._row_to_template(r) for r in rows]

    def create_template(
        self,
        user_id: str,
        kind: TrackedItemKind,
        label: str,
        color_hex: str,
        sort_order: int,
        is_terminal: bool,
        slug: Optional[str] = None,
    ) -> PhaseTemplate:
        tid = f"pt_{uuid4().hex[:10]}"
        final_slug = _slugify(slug or label)
        with self._lock, closing(self._connect()) as conn, conn:
            self._ensure_templates(conn, user_id)
            conn.execute(
                """
                INSERT INTO phase_templates (id, user_id, kind, slug, label, color_hex, sort_order, is_terminal, is_default)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (tid, user_id, kind.value, final_slug, label.strip(), color_hex, sort_order, int(is_terminal)),
            )
            r = conn.execute("SELECT * FROM phase_templates WHERE id = ?", (tid,)).fetchone()
            return self._row_to_template(r)

    def update_template(self, template_id: str, user_id: str, updates: Dict[str, Any]) -> Optional[PhaseTemplate]:
        with self._lock, closing(self._connect()) as conn, conn:
            sets: List[str] = []
            params: List[Any] = []
            for col in ("label", "color_hex", "sort_order"):
                if col in updates and updates[col] is not None:
                    sets.append(f"{col} = ?")
                    params.append(updates[col])
            if "is_terminal" in updates and updates["is_terminal"] is not None:
                sets.append("is_terminal = ?")
                params.append(int(bool(updates["is_terminal"])))
            if not sets:
                r = conn.execute("SELECT * FROM phase_templates WHERE id = ? AND user_id = ?", (template_id, user_id)).fetchone()
                return self._row_to_template(r) if r else None
            params.extend([template_id, user_id])
            conn.execute(f"UPDATE phase_templates SET {', '.join(sets)} WHERE id = ? AND user_id = ?", params)
            r = conn.execute("SELECT * FROM phase_templates WHERE id = ? AND user_id = ?", (template_id, user_id)).fetchone()
            return self._row_to_template(r) if r else None

    def delete_template(self, template_id: str, user_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute(
                "DELETE FROM phase_templates WHERE id = ? AND user_id = ? AND is_default = 0",
                (template_id, user_id),
            ).rowcount > 0

    # ------------------------------------------------------------------
    # Tracked Items & Phases
    # ------------------------------------------------------------------

    def _template_map(self, conn: sqlite3.Connection, user_id: str) -> Dict[Tuple[str, str], PhaseTemplate]:
        self._ensure_templates(conn, user_id)
        rows = conn.execute("SELECT * FROM phase_templates WHERE user_id = ?", (user_id,)).fetchall()
        out: Dict[Tuple[str, str], PhaseTemplate] = {}
        for r in rows:
            t = self._row_to_template(r)
            out[(t.kind.value, t.slug)] = t
        return out

    def _row_to_phase(
        self,
        r: sqlite3.Row,
        kind_val: str,
        tmap: Dict[Tuple[str, str], PhaseTemplate],
    ) -> ItemPhaseResponse:
        tmpl = tmap.get((kind_val, r["phase_type"]))
        return ItemPhaseResponse(
            id=r["id"],
            item_id=r["item_id"],
            phase_type=r["phase_type"],
            phase_label=tmpl.label if tmpl else r["phase_type"].replace("_", " ").title(),
            color_hex=tmpl.color_hex if tmpl else "#2DD4BF",
            title=r["title"] or "",
            start_at=_parse_dt(r["start_at"]) or datetime.now(timezone.utc),
            end_at=_parse_dt(r["end_at"]),
            all_day=bool(r["all_day"]),
            status=PhaseStatus(r["status"]),
            sort_order=int(r["sort_order"] or 0),
            outcome_note=r["outcome_note"] or "",
            location_or_link=r["location_or_link"] or "",
            calendar_event_id=r["calendar_event_id"],
            created_at=_parse_dt(r["created_at"]) or datetime.now(timezone.utc),
            updated_at=_parse_dt(r["updated_at"]) or datetime.now(timezone.utc),
        )

    def _hydrate_item(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
        tmap: Dict[Tuple[str, str], PhaseTemplate],
    ) -> TrackedItemResponse:
        kind_val = row["kind"]
        phase_rows = conn.execute(
            "SELECT * FROM item_phases WHERE item_id = ? ORDER BY sort_order, start_at, created_at",
            (row["id"],),
        ).fetchall()
        phases = [self._row_to_phase(p, kind_val, tmap) for p in phase_rows]
        current = next((p for p in reversed(phases) if p.status == PhaseStatus.ACTIVE), None)
        if not current:
            current = next((p for p in phases if p.status == PhaseStatus.UPCOMING), None)
        if not current and phases:
            current = phases[-1]

        now = datetime.now(timezone.utc)
        deadlines = [
            p.end_at or p.start_at
            for p in phases
            if p.status in (PhaseStatus.ACTIVE, PhaseStatus.UPCOMING)
        ]
        next_deadline = min(deadlines) if deadlines else None
        days_remaining: Optional[int] = None
        if next_deadline is not None:
            days_remaining = (next_deadline.date() - now.date()).days

        meta: Dict[str, Any] = {}
        try:
            parsed = json.loads(row["metadata_json"] or "{}")
            if isinstance(parsed, dict):
                meta = parsed
        except ValueError:
            meta = {}

        return TrackedItemResponse(
            id=row["id"],
            kind=TrackedItemKind(kind_val),
            title=row["title"],
            organization=row["organization"] or "",
            url=row["url"] or "",
            location=row["location"] or "",
            overall_status=TrackedItemStatus(row["overall_status"]),
            priority=row["priority"] or "normal",
            start_date=row["start_date"],
            end_date=row["end_date"],
            note_id=row["note_id"],
            metadata=meta,
            current_phase_type=current.phase_type if current else None,
            current_phase_label=current.phase_label if current else None,
            current_phase_color=current.color_hex if current else "#2DD4BF",
            next_deadline=next_deadline,
            days_remaining=days_remaining,
            phase_count=len(phases),
            phases=phases,
            created_at=_parse_dt(row["created_at"]) or now,
            updated_at=_parse_dt(row["updated_at"]) or now,
        )

    def create_item(self, user_id: str, fields: Dict[str, Any]) -> TrackedItemResponse:
        iid = f"ti_{uuid4().hex[:12]}"
        now = _now_iso()
        with self._lock, closing(self._connect()) as conn, conn:
            tmap = self._template_map(conn, user_id)
            conn.execute(
                """
                INSERT INTO tracked_items
                    (id, user_id, kind, title, organization, url, location, overall_status,
                     priority, start_date, end_date, note_id, metadata_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    iid,
                    user_id,
                    fields["kind"].value if hasattr(fields["kind"], "value") else fields["kind"],
                    fields["title"].strip(),
                    (fields.get("organization") or "").strip(),
                    (fields.get("url") or "").strip(),
                    (fields.get("location") or "").strip(),
                    fields["overall_status"].value if hasattr(fields["overall_status"], "value") else fields["overall_status"],
                    fields.get("priority") or "normal",
                    fields.get("start_date"),
                    fields.get("end_date"),
                    fields.get("note_id"),
                    json.dumps(fields.get("metadata") or {}),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM tracked_items WHERE id = ?", (iid,)).fetchone()
            return self._hydrate_item(conn, row, tmap)

    def get_item(self, item_id: str, user_id: str = "default") -> Optional[TrackedItemResponse]:
        with self._lock, closing(self._connect()) as conn:
            tmap = self._template_map(conn, user_id)
            row = conn.execute("SELECT * FROM tracked_items WHERE id = ? AND user_id = ?", (item_id, user_id)).fetchone()
            return self._hydrate_item(conn, row, tmap) if row else None

    def list_items(
        self,
        user_id: str = "default",
        *,
        kind: Optional[TrackedItemKind] = None,
        status: Optional[TrackedItemStatus] = None,
        phase_type: Optional[str] = None,
        q: Optional[str] = None,
    ) -> List[TrackedItemResponse]:
        where = ["user_id = ?"]
        params: List[Any] = [user_id]
        if kind:
            where.append("kind = ?")
            params.append(kind.value)
        if status:
            where.append("overall_status = ?")
            params.append(status.value)
        if q and q.strip():
            like = f"%{q.strip().lower()}%"
            where.append("(LOWER(title) LIKE ? OR LOWER(organization) LIKE ? OR LOWER(location) LIKE ?)")
            params.extend([like, like, like])
        with self._lock, closing(self._connect()) as conn:
            tmap = self._template_map(conn, user_id)
            rows = conn.execute(
                f"SELECT * FROM tracked_items WHERE {' AND '.join(where)} ORDER BY updated_at DESC",
                params,
            ).fetchall()
            items = [self._hydrate_item(conn, r, tmap) for r in rows]
        if phase_type:
            items = [i for i in items if i.current_phase_type == phase_type]
        return items

    def update_item(self, item_id: str, user_id: str, updates: Dict[str, Any]) -> Optional[TrackedItemResponse]:
        with self._lock, closing(self._connect()) as conn, conn:
            tmap = self._template_map(conn, user_id)
            existing = conn.execute("SELECT * FROM tracked_items WHERE id = ? AND user_id = ?", (item_id, user_id)).fetchone()
            if not existing:
                return None
            sets: List[str] = ["updated_at = ?"]
            params: List[Any] = [_now_iso()]
            for col in ("title", "organization", "url", "location", "priority", "start_date", "end_date", "note_id"):
                if col in updates:
                    sets.append(f"{col} = ?")
                    params.append(updates[col])
            for col in ("kind", "overall_status"):
                if col in updates and updates[col] is not None:
                    v = updates[col]
                    sets.append(f"{col} = ?")
                    params.append(v.value if hasattr(v, "value") else v)
            if "metadata" in updates and updates["metadata"] is not None:
                sets.append("metadata_json = ?")
                params.append(json.dumps(updates["metadata"]))
            params.extend([item_id, user_id])
            conn.execute(f"UPDATE tracked_items SET {', '.join(sets)} WHERE id = ? AND user_id = ?", params)
            row = conn.execute("SELECT * FROM tracked_items WHERE id = ? AND user_id = ?", (item_id, user_id)).fetchone()
            return self._hydrate_item(conn, row, tmap)

    def delete_item(self, item_id: str, user_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM tracked_items WHERE id = ? AND user_id = ?", (item_id, user_id)).rowcount > 0

    def create_phase(self, item_id: str, user_id: str, fields: Dict[str, Any]) -> Optional[ItemPhaseResponse]:
        pid = f"ph_{uuid4().hex[:12]}"
        now = _now_iso()
        with self._lock, closing(self._connect()) as conn, conn:
            tmap = self._template_map(conn, user_id)
            item = conn.execute("SELECT * FROM tracked_items WHERE id = ? AND user_id = ?", (item_id, user_id)).fetchone()
            if not item:
                return None
            sort_order = fields.get("sort_order")
            if sort_order is None:
                max_ord = conn.execute("SELECT COALESCE(MAX(sort_order), -1) FROM item_phases WHERE item_id = ?", (item_id,)).fetchone()[0]
                sort_order = int(max_ord) + 1
            start_iso = fields["start_at"].astimezone(timezone.utc).isoformat()
            end_iso = fields["end_at"].astimezone(timezone.utc).isoformat() if fields.get("end_at") else None
            st = fields.get("status", PhaseStatus.ACTIVE)
            st_val = st.value if hasattr(st, "value") else st
            conn.execute(
                """
                INSERT INTO item_phases
                    (id, item_id, phase_type, title, start_at, end_at, all_day, status,
                     sort_order, outcome_note, location_or_link, calendar_event_id, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    item_id,
                    fields["phase_type"],
                    (fields.get("title") or "").strip(),
                    start_iso,
                    end_iso,
                    int(bool(fields.get("all_day", False))),
                    st_val,
                    sort_order,
                    (fields.get("outcome_note") or "").strip(),
                    (fields.get("location_or_link") or "").strip(),
                    fields.get("calendar_event_id"),
                    now,
                    now,
                ),
            )
            conn.execute("UPDATE tracked_items SET updated_at = ? WHERE id = ?", (now, item_id))
            prow = conn.execute("SELECT * FROM item_phases WHERE id = ?", (pid,)).fetchone()
            return self._row_to_phase(prow, item["kind"], tmap)

    def get_phase_with_item(self, phase_id: str, user_id: str = "default") -> Optional[Tuple[ItemPhaseResponse, TrackedItemResponse]]:
        with self._lock, closing(self._connect()) as conn:
            tmap = self._template_map(conn, user_id)
            prow = conn.execute(
                """
                SELECT p.*, ti.user_id AS owner_id, ti.kind AS item_kind
                FROM item_phases p
                JOIN tracked_items ti ON ti.id = p.item_id
                WHERE p.id = ? AND ti.user_id = ?
                """,
                (phase_id, user_id),
            ).fetchone()
            if not prow:
                return None
            irow = conn.execute("SELECT * FROM tracked_items WHERE id = ?", (prow["item_id"],)).fetchone()
            return (
                self._row_to_phase(prow, prow["item_kind"], tmap),
                self._hydrate_item(conn, irow, tmap),
            )

    def update_phase(self, phase_id: str, user_id: str, updates: Dict[str, Any]) -> Optional[ItemPhaseResponse]:
        with self._lock, closing(self._connect()) as conn, conn:
            tmap = self._template_map(conn, user_id)
            prow = conn.execute(
                """
                SELECT p.*, ti.kind AS item_kind
                FROM item_phases p
                JOIN tracked_items ti ON ti.id = p.item_id
                WHERE p.id = ? AND ti.user_id = ?
                """,
                (phase_id, user_id),
            ).fetchone()
            if not prow:
                return None
            now = _now_iso()
            sets = ["updated_at = ?"]
            params: List[Any] = [now]
            for col in ("phase_type", "title", "sort_order", "outcome_note", "location_or_link", "calendar_event_id"):
                if col in updates:
                    sets.append(f"{col} = ?")
                    params.append(updates[col])
            if "all_day" in updates and updates["all_day"] is not None:
                sets.append("all_day = ?")
                params.append(int(bool(updates["all_day"])))
            if "status" in updates and updates["status"] is not None:
                st = updates["status"]
                sets.append("status = ?")
                params.append(st.value if hasattr(st, "value") else st)
            for dt_col in ("start_at", "end_at"):
                if dt_col in updates:
                    val = updates[dt_col]
                    sets.append(f"{dt_col} = ?")
                    params.append(val.astimezone(timezone.utc).isoformat() if val is not None else None)
            params.append(phase_id)
            conn.execute(f"UPDATE item_phases SET {', '.join(sets)} WHERE id = ?", params)
            conn.execute("UPDATE tracked_items SET updated_at = ? WHERE id = ?", (now, prow["item_id"]))
            updated = conn.execute("SELECT * FROM item_phases WHERE id = ?", (phase_id,)).fetchone()
            return self._row_to_phase(updated, prow["item_kind"], tmap)

    def delete_phase(self, phase_id: str, user_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            prow = conn.execute(
                """
                SELECT p.item_id FROM item_phases p
                JOIN tracked_items ti ON ti.id = p.item_id
                WHERE p.id = ? AND ti.user_id = ?
                """,
                (phase_id, user_id),
            ).fetchone()
            if not prow:
                return False
            conn.execute("DELETE FROM item_phases WHERE id = ?", (phase_id,))
            conn.execute("UPDATE tracked_items SET updated_at = ? WHERE id = ?", (_now_iso(), prow["item_id"]))
            return True

    def list_phases_in_range(
        self,
        user_id: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> List[Tuple[ItemPhaseResponse, sqlite3.Row]]:
        """Returns phases whose [start_at, end_at] (or point start_at) intersects [start_dt, end_dt]."""
        s_iso = start_dt.astimezone(timezone.utc).isoformat()
        e_iso = end_dt.astimezone(timezone.utc).isoformat()
        with self._lock, closing(self._connect()) as conn:
            tmap = self._template_map(conn, user_id)
            rows = conn.execute(
                """
                SELECT p.*, ti.title AS item_title, ti.organization AS item_org,
                       ti.kind AS item_kind, ti.overall_status AS item_status
                FROM item_phases p
                JOIN tracked_items ti ON ti.id = p.item_id
                WHERE ti.user_id = ?
                  AND p.start_at <= ?
                  AND COALESCE(p.end_at, p.start_at) >= ?
                ORDER BY p.start_at
                """,
                (user_id, e_iso, s_iso),
            ).fetchall()
            return [(self._row_to_phase(r, r["item_kind"], tmap), r) for r in rows]

    # ------------------------------------------------------------------
    # Google Calendar Cache & Link Helpers (used by Phase 3 too)
    # ------------------------------------------------------------------

    def list_google_events_in_range(
        self,
        user_id: str,
        start_dt: datetime,
        end_dt: datetime,
    ) -> List[Dict[str, Any]]:
        s_iso = start_dt.astimezone(timezone.utc).isoformat()
        e_iso = end_dt.astimezone(timezone.utc).isoformat()
        with self._lock, closing(self._connect()) as conn:
            linked_ids = {
                r[0]
                for r in conn.execute(
                    "SELECT external_event_id FROM calendar_links WHERE user_id = ? AND provider = 'google'",
                    (user_id,),
                ).fetchall()
            }
            rows = conn.execute(
                """
                SELECT * FROM google_calendar_events
                WHERE user_id = ?
                  AND status != 'cancelled'
                  AND start_at <= ?
                  AND COALESCE(end_at, start_at) >= ?
                ORDER BY start_at
                """,
                (user_id, e_iso, s_iso),
            ).fetchall()
            return [dict(r) for r in rows if r["external_event_id"] not in linked_ids]

    def get_sync_state(self, user_id: str = "default", provider: str = "google") -> Dict[str, Any]:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM calendar_sync_state WHERE user_id = ? AND provider = ?",
                (user_id, provider),
            ).fetchone()
            return dict(row) if row else {
                "user_id": user_id,
                "provider": provider,
                "calendar_id": "",
                "sync_token": None,
                "last_sync_at": None,
                "last_error": None,
                "ics_token_hash": None,
            }

    def upsert_sync_state(self, user_id: str, provider: str, updates: Dict[str, Any]) -> None:
        cur = self.get_sync_state(user_id, provider)
        cur.update(updates)
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO calendar_sync_state
                    (user_id, provider, calendar_id, sync_token, last_sync_at, last_error, ics_token_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, provider) DO UPDATE SET
                    calendar_id = excluded.calendar_id,
                    sync_token = excluded.sync_token,
                    last_sync_at = excluded.last_sync_at,
                    last_error = excluded.last_error,
                    ics_token_hash = excluded.ics_token_hash
                """,
                (
                    user_id,
                    provider,
                    cur.get("calendar_id") or "",
                    cur.get("sync_token"),
                    cur.get("last_sync_at"),
                    cur.get("last_error"),
                    cur.get("ics_token_hash"),
                ),
            )

    def get_calendar_link(
        self,
        user_id: str,
        provider: str,
        local_type: str,
        local_id: str,
    ) -> Optional[Dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT * FROM calendar_links
                WHERE user_id = ? AND provider = ? AND local_type = ? AND local_id = ?
                """,
                (user_id, provider, local_type, local_id),
            ).fetchone()
            return dict(row) if row else None

    def get_calendar_link_by_external(
        self,
        user_id: str,
        provider: str,
        external_event_id: str,
    ) -> Optional[Dict[str, Any]]:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT * FROM calendar_links
                WHERE user_id = ? AND provider = ? AND external_event_id = ?
                """,
                (user_id, provider, external_event_id),
            ).fetchone()
            return dict(row) if row else None

    def upsert_calendar_link(
        self,
        user_id: str,
        provider: str,
        local_type: str,
        local_id: str,
        external_calendar_id: str,
        external_event_id: str,
        etag: Optional[str] = None,
    ) -> None:
        now = _now_iso()
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO calendar_links
                    (id, user_id, local_type, local_id, provider, external_calendar_id,
                     external_event_id, etag, sync_direction, last_synced_at, sync_state)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'two_way', ?, 'synced')
                ON CONFLICT(user_id, provider, local_type, local_id) DO UPDATE SET
                    external_calendar_id = excluded.external_calendar_id,
                    external_event_id = excluded.external_event_id,
                    etag = excluded.etag,
                    last_synced_at = excluded.last_synced_at,
                    sync_state = 'synced'
                """,
                (f"cl_{uuid4().hex[:12]}", user_id, local_type, local_id, provider, external_calendar_id, external_event_id, etag, now),
            )

    def upsert_google_event(
        self,
        user_id: str,
        calendar_id: str,
        external_event_id: str,
        *,
        summary: str,
        description: str,
        location: str,
        start_at: Optional[datetime],
        end_at: Optional[datetime],
        all_day: bool,
        status: str,
        etag: Optional[str],
        html_link: Optional[str],
    ) -> None:
        if start_at is None and status != "cancelled":
            return
        with self._lock, closing(self._connect()) as conn, conn:
            if status == "cancelled":
                conn.execute(
                    "UPDATE google_calendar_events SET status = 'cancelled', updated_at = ? WHERE user_id = ? AND calendar_id = ? AND external_event_id = ?",
                    (_now_iso(), user_id, calendar_id, external_event_id),
                )
                return
            conn.execute(
                """
                INSERT INTO google_calendar_events
                    (id, user_id, calendar_id, external_event_id, summary, description, location,
                     start_at, end_at, all_day, status, etag, html_link, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(user_id, calendar_id, external_event_id) DO UPDATE SET
                    summary = excluded.summary,
                    description = excluded.description,
                    location = excluded.location,
                    start_at = excluded.start_at,
                    end_at = excluded.end_at,
                    all_day = excluded.all_day,
                    status = excluded.status,
                    etag = excluded.etag,
                    html_link = excluded.html_link,
                    updated_at = excluded.updated_at
                """,
                (
                    f"gev_{uuid4().hex[:12]}",
                    user_id,
                    calendar_id,
                    external_event_id,
                    summary,
                    description,
                    location,
                    start_at.astimezone(timezone.utc).isoformat(),
                    end_at.astimezone(timezone.utc).isoformat() if end_at else None,
                    int(bool(all_day)),
                    status,
                    etag,
                    html_link,
                    _now_iso(),
                ),
            )

    def clear_google_events(self, user_id: str) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("DELETE FROM google_calendar_events WHERE user_id = ?", (user_id,))
            conn.execute("DELETE FROM calendar_links WHERE user_id = ? AND provider = 'google'", (user_id,))


sqlite_timeline = SqliteTimelineRepository()
