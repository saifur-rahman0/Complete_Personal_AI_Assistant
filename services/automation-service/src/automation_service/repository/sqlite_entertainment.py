"""Normalized relational SQLite repository for the Entertainment Management module.

Lives inside the existing unified WAL database (`data/ai_workforce.db` via `contracts.db`),
enforcing `PRAGMA foreign_keys = ON`, unique constraints, indexes, and transactional writes.
"""

from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Dict, List, Optional, Sequence, Tuple
from uuid import uuid4

from contracts.db import connect_sqlite_wal, resolve_unified_db_path
from contracts.entertainment.models import (
    ContentType,
    CustomWatchStatus,
    EntertainmentNoteResponse,
    EntertainmentReminderResponse,
    EpisodeResponse,
    ExternalIdInput,
    MediaExternalId,
    MediaRelationshipResponse,
    MediaRelationshipType,
    PriorityLevel,
    RatingResponse,
    SeasonPartResponse,
    SeasonResponse,
    SeasonStatus,
    TaxonomyCategory,
    TaxonomyItem,
    WatchHistoryEntry,
    WatchlistRecord,
    WatchOrderMode,
    WatchSessionResponse,
    WatchStatus,
)

_DEFAULT_TAXONOMIES: Dict[TaxonomyCategory, List[str]] = {
    TaxonomyCategory.INDUSTRY: [
        "Hollywood", "Bollywood", "South Indian", "Tollywood", "Bangla",
        "Korean", "Japanese", "Chinese", "European", "Other",
    ],
    TaxonomyCategory.LANGUAGE: [
        "English", "Bangla", "Hindi", "Tamil", "Telugu",
        "Korean", "Japanese", "Chinese", "Malayalam", "Spanish", "French",
    ],
    TaxonomyCategory.COUNTRY: [
        "United States", "Bangladesh", "India", "South Korea", "Japan",
        "China", "United Kingdom", "France", "Germany", "Spain", "Canada",
    ],
    TaxonomyCategory.GENRE: [
        "Action", "Adventure", "Animation", "Comedy", "Crime", "Documentary",
        "Drama", "Fantasy", "Horror", "Mystery", "Romance", "Sci-Fi", "Thriller",
    ],
}


_DEFAULT_WATCH_STATUSES: List[Tuple[str, str, str, int]] = [
    ("want_to_watch", "Want to Watch", "#62B8F5", 0),
    ("watching", "Watching", "#2DD4BF", 1),
    ("completed", "Completed", "#52CC7E", 2),
    ("on_hold", "On Hold", "#F2B84B", 3),
    ("dropped", "Dropped", "#F4737C", 4),
    ("rewatching", "Rewatching", "#86EADD", 5),
]


def _slugify(name: str) -> str:
    s = re.sub(r"[^a-z0-9\u0980-\u09ff]+", "-", (name or "").strip().lower()).strip("-")
    return s or uuid4().hex[:8]


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat()


def _parse_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _loads_list(raw: Optional[str]) -> List[Any]:
    if not raw:
        return []
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except (ValueError, TypeError):
        return []


def _schema_statements() -> List[str]:
    return [
        """
        CREATE TABLE IF NOT EXISTS entertainment_taxonomies (
            id TEXT PRIMARY KEY,
            category TEXT NOT NULL CHECK (category IN ('industry','language','country','genre')),
            name TEXT NOT NULL,
            slug TEXT NOT NULL,
            is_custom INTEGER NOT NULL DEFAULT 0,
            UNIQUE (category, slug)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_media (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            title TEXT NOT NULL,
            original_title TEXT,
            content_type TEXT NOT NULL DEFAULT 'movie',
            overview TEXT NOT NULL DEFAULT '',
            poster_url TEXT,
            backdrop_url TEXT,
            release_date TEXT,
            release_year INTEGER,
            runtime_minutes INTEGER,
            original_language TEXT,
            content_rating TEXT,
            director TEXT,
            production_companies_json TEXT NOT NULL DEFAULT '[]',
            cast_json TEXT NOT NULL DEFAULT '[]',
            crew_json TEXT NOT NULL DEFAULT '[]',
            manually_edited_fields_json TEXT NOT NULL DEFAULT '[]',
            metadata_provider TEXT NOT NULL DEFAULT 'manual',
            metadata_synced_at TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_ent_media_user_type ON entertainment_media(user_id, content_type);",
        "CREATE INDEX IF NOT EXISTS idx_ent_media_user_year ON entertainment_media(user_id, release_year);",
        "CREATE INDEX IF NOT EXISTS idx_ent_media_user_title ON entertainment_media(user_id, title);",
        """
        CREATE TABLE IF NOT EXISTS entertainment_media_external_ids (
            id TEXT PRIMARY KEY,
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            provider TEXT NOT NULL,
            external_id TEXT NOT NULL,
            external_rating REAL,
            external_vote_count INTEGER,
            external_url TEXT,
            updated_at TEXT NOT NULL,
            UNIQUE (provider, external_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_media_genres (
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            taxonomy_id TEXT NOT NULL REFERENCES entertainment_taxonomies(id) ON DELETE CASCADE,
            PRIMARY KEY (media_id, taxonomy_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_media_industries (
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            taxonomy_id TEXT NOT NULL REFERENCES entertainment_taxonomies(id) ON DELETE CASCADE,
            PRIMARY KEY (media_id, taxonomy_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_media_languages (
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            taxonomy_id TEXT NOT NULL REFERENCES entertainment_taxonomies(id) ON DELETE CASCADE,
            PRIMARY KEY (media_id, taxonomy_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_media_countries (
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            taxonomy_id TEXT NOT NULL REFERENCES entertainment_taxonomies(id) ON DELETE CASCADE,
            PRIMARY KEY (media_id, taxonomy_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_universes (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            cover_url TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, name)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_franchises (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            universe_id TEXT REFERENCES entertainment_universes(id) ON DELETE SET NULL,
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            cover_url TEXT,
            notes TEXT NOT NULL DEFAULT '',
            default_order_mode TEXT NOT NULL DEFAULT 'release',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, name)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_franchise_members (
            franchise_id TEXT NOT NULL REFERENCES entertainment_franchises(id) ON DELETE CASCADE,
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            role_label TEXT NOT NULL DEFAULT '',
            manual_order INTEGER NOT NULL DEFAULT 0,
            chronological_order INTEGER,
            added_at TEXT NOT NULL,
            PRIMARY KEY (franchise_id, media_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_media_relationships (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            source_media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            target_media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            relationship_type TEXT NOT NULL,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            UNIQUE (source_media_id, target_media_id, relationship_type)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_seasons (
            id TEXT PRIMARY KEY,
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            season_number INTEGER NOT NULL,
            name TEXT NOT NULL,
            overview TEXT NOT NULL DEFAULT '',
            poster_url TEXT,
            release_date TEXT,
            episode_count INTEGER,
            status TEXT NOT NULL DEFAULT 'unknown',
            manual_order INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            UNIQUE (media_id, season_number)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_season_parts (
            id TEXT PRIMARY KEY,
            season_id TEXT NOT NULL REFERENCES entertainment_seasons(id) ON DELETE CASCADE,
            part_number INTEGER NOT NULL,
            name TEXT NOT NULL,
            overview TEXT NOT NULL DEFAULT '',
            release_date TEXT,
            episode_count INTEGER,
            manual_order INTEGER NOT NULL DEFAULT 0,
            UNIQUE (season_id, part_number)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_episodes (
            id TEXT PRIMARY KEY,
            season_id TEXT NOT NULL REFERENCES entertainment_seasons(id) ON DELETE CASCADE,
            part_id TEXT REFERENCES entertainment_season_parts(id) ON DELETE SET NULL,
            episode_number INTEGER NOT NULL,
            name TEXT NOT NULL,
            overview TEXT NOT NULL DEFAULT '',
            air_date TEXT,
            runtime_minutes INTEGER,
            still_url TEXT,
            watched INTEGER NOT NULL DEFAULT 0,
            watched_at TEXT,
            rewatch_count INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT '',
            UNIQUE (season_id, episode_number)
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_ent_ep_season ON entertainment_episodes(season_id, watched);",
        """
        CREATE TABLE IF NOT EXISTS entertainment_watchlist (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            status TEXT NOT NULL DEFAULT 'want_to_watch',
            priority TEXT NOT NULL DEFAULT 'medium',
            notes TEXT NOT NULL DEFAULT '',
            started_at TEXT,
            completed_at TEXT,
            rewatch_count INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, media_id)
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_ent_watchlist_user_status ON entertainment_watchlist(user_id, status);",
        """
        CREATE TABLE IF NOT EXISTS entertainment_watch_history (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            episode_id TEXT REFERENCES entertainment_episodes(id) ON DELETE SET NULL,
            watched_at TEXT NOT NULL,
            completion_status TEXT NOT NULL DEFAULT 'completed',
            rewatch_number INTEGER NOT NULL DEFAULT 0,
            notes TEXT NOT NULL DEFAULT ''
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_ent_history_user_ts ON entertainment_watch_history(user_id, watched_at DESC);",
        """
        CREATE TABLE IF NOT EXISTS entertainment_watch_sessions (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            episode_id TEXT REFERENCES entertainment_episodes(id) ON DELETE SET NULL,
            session_date TEXT NOT NULL,
            started_at TEXT,
            ended_at TEXT,
            duration_minutes INTEGER,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_ratings (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10),
            review TEXT NOT NULL DEFAULT '',
            rated_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, media_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_favorites (
            user_id TEXT NOT NULL DEFAULT 'default',
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            created_at TEXT NOT NULL,
            PRIMARY KEY (user_id, media_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_notes (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            entity_type TEXT NOT NULL CHECK (entity_type IN ('media','franchise','collection','episode')),
            entity_id TEXT NOT NULL,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """,
        "CREATE INDEX IF NOT EXISTS idx_ent_notes_entity ON entertainment_notes(user_id, entity_type, entity_id);",
        """
        CREATE TABLE IF NOT EXISTS entertainment_collections (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            name TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            cover_url TEXT,
            is_private INTEGER NOT NULL DEFAULT 1,
            notes TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE (user_id, name)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_collection_items (
            collection_id TEXT NOT NULL REFERENCES entertainment_collections(id) ON DELETE CASCADE,
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            manual_order INTEGER NOT NULL DEFAULT 0,
            added_at TEXT NOT NULL,
            PRIMARY KEY (collection_id, media_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_custom_orders (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            name TEXT NOT NULL,
            scope_type TEXT NOT NULL DEFAULT 'global',
            scope_id TEXT,
            description TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_order_items (
            order_id TEXT NOT NULL REFERENCES entertainment_custom_orders(id) ON DELETE CASCADE,
            media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
            position INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (order_id, media_id)
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_reminders (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            media_id TEXT REFERENCES entertainment_media(id) ON DELETE SET NULL,
            title TEXT NOT NULL,
            remind_at TEXT NOT NULL,
            release_date TEXT,
            notes TEXT NOT NULL DEFAULT '',
            completed INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_tmdb_cache (
            cache_key TEXT PRIMARY KEY,
            payload_json TEXT NOT NULL,
            fetched_at TEXT NOT NULL,
            expires_at TEXT NOT NULL
        );
        """,
        """
        CREATE TABLE IF NOT EXISTS entertainment_watch_statuses (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL DEFAULT 'default',
            slug TEXT NOT NULL,
            label TEXT NOT NULL,
            color_hex TEXT NOT NULL DEFAULT '#62B8F5',
            sort_order INTEGER NOT NULL DEFAULT 0,
            is_default INTEGER NOT NULL DEFAULT 0,
            UNIQUE (user_id, slug)
        );
        """,
    ]


_TAXONOMY_JOIN_TABLE: Dict[TaxonomyCategory, str] = {
    TaxonomyCategory.GENRE: "entertainment_media_genres",
    TaxonomyCategory.INDUSTRY: "entertainment_media_industries",
    TaxonomyCategory.LANGUAGE: "entertainment_media_languages",
    TaxonomyCategory.COUNTRY: "entertainment_media_countries",
}


class SqliteEntertainmentRepository:
    def __init__(self, db_path: Optional[Path | str] = None) -> None:
        self.db_path = Path(db_path) if db_path else resolve_unified_db_path()
        self._lock = threading.RLock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = connect_sqlite_wal(self.db_path)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn

    def _init_schema(self) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            for stmt in _schema_statements():
                conn.execute(stmt)
            for cat, names in _DEFAULT_TAXONOMIES.items():
                for name in names:
                    slug = _slugify(name)
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO entertainment_taxonomies (id, category, name, slug, is_custom)
                        VALUES (?, ?, ?, ?, 0)
                        """,
                        (f"tax_{cat.value}_{slug}", cat.value, name, slug),
                    )
            for slug, label, color_hex, sort_order in _DEFAULT_WATCH_STATUSES:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO entertainment_watch_statuses
                        (id, user_id, slug, label, color_hex, sort_order, is_default)
                    VALUES (?, 'default', ?, ?, ?, ?, 1)
                    """,
                    (f"wst_default_{slug}", slug, label, color_hex, sort_order),
                )

    # ------------------------------------------------------------------
    # Customizable Watch Statuses
    # ------------------------------------------------------------------

    def list_watch_statuses(self, user_id: str = "default") -> List[CustomWatchStatus]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM entertainment_watch_statuses WHERE user_id = ? ORDER BY sort_order, label COLLATE NOCASE",
                (user_id,),
            ).fetchall()
            if not rows and user_id != "default":
                rows = conn.execute(
                    "SELECT * FROM entertainment_watch_statuses WHERE user_id = 'default' ORDER BY sort_order, label COLLATE NOCASE"
                ).fetchall()
        return [
            CustomWatchStatus(
                id=r["id"],
                slug=r["slug"],
                label=r["label"],
                color_hex=r["color_hex"],
                sort_order=int(r["sort_order"] or 0),
                is_default=bool(r["is_default"]),
            )
            for r in rows
        ]

    def create_watch_status(self, user_id: str, label: str, color_hex: str = "#62B8F5", sort_order: int = 100) -> CustomWatchStatus:
        clean = " ".join((label or "").split()).strip()
        slug = _slugify(clean).replace("-", "_")
        sid = f"wst_{uuid4().hex[:10]}"
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_watch_statuses (id, user_id, slug, label, color_hex, sort_order, is_default)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                """,
                (sid, user_id, slug, clean, color_hex or "#62B8F5", sort_order),
            )
        return CustomWatchStatus(id=sid, slug=slug, label=clean, color_hex=color_hex or "#62B8F5", sort_order=sort_order, is_default=False)

    def update_watch_status(self, status_id: str, user_id: str, updates: Dict[str, Any]) -> Optional[CustomWatchStatus]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM entertainment_watch_statuses WHERE id = ? AND user_id = ?",
                (status_id, user_id),
            ).fetchone()
            if not row:
                return None
            sets: List[str] = []
            params: List[Any] = []
            for k in ("label", "color_hex", "sort_order"):
                if k in updates and updates[k] is not None:
                    sets.append(f"{k} = ?")
                    params.append(updates[k])
            if sets:
                params.extend([status_id, user_id])
                conn.execute(f"UPDATE entertainment_watch_statuses SET {', '.join(sets)} WHERE id = ? AND user_id = ?", params)
            r = conn.execute("SELECT * FROM entertainment_watch_statuses WHERE id = ?", (status_id,)).fetchone()
        return CustomWatchStatus(
            id=r["id"],
            slug=r["slug"],
            label=r["label"],
            color_hex=r["color_hex"],
            sort_order=int(r["sort_order"] or 0),
            is_default=bool(r["is_default"]),
        )

    def delete_watch_status(self, status_id: str, user_id: str = "default") -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute(
                "DELETE FROM entertainment_watch_statuses WHERE id = ? AND user_id = ?",
                (status_id, user_id),
            ).rowcount > 0

    # ------------------------------------------------------------------
    # Taxonomies
    # ------------------------------------------------------------------

    def list_taxonomies(self, category: Optional[TaxonomyCategory] = None) -> List[TaxonomyItem]:
        with self._lock, closing(self._connect()) as conn:
            if category:
                rows = conn.execute(
                    "SELECT * FROM entertainment_taxonomies WHERE category = ? ORDER BY name COLLATE NOCASE",
                    (category.value,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM entertainment_taxonomies ORDER BY category, name COLLATE NOCASE"
                ).fetchall()
        return [
            TaxonomyItem(
                id=r["id"],
                category=TaxonomyCategory(r["category"]),
                name=r["name"],
                slug=r["slug"],
                is_custom=bool(r["is_custom"]),
            )
            for r in rows
        ]

    def ensure_taxonomy(self, category: TaxonomyCategory, name: str, *, conn: Optional[sqlite3.Connection] = None) -> str:
        clean = " ".join((name or "").split()).strip()
        slug = _slugify(clean)
        tid = f"tax_{category.value}_{slug}"
        if conn is not None:
            row = conn.execute(
                "SELECT id FROM entertainment_taxonomies WHERE category = ? AND slug = ?",
                (category.value, slug),
            ).fetchone()
            if row:
                return row["id"]
            conn.execute(
                "INSERT INTO entertainment_taxonomies (id, category, name, slug, is_custom) VALUES (?, ?, ?, ?, 1)",
                (tid, category.value, clean, slug),
            )
            return tid
        with self._lock, closing(self._connect()) as c, c:
            return self.ensure_taxonomy(category, clean, conn=c)

    def _set_media_taxonomies(self, conn: sqlite3.Connection, media_id: str, category: TaxonomyCategory, values: Sequence[str]) -> None:
        table = _TAXONOMY_JOIN_TABLE[category]
        conn.execute(f"DELETE FROM {table} WHERE media_id = ?", (media_id,))
        seen: set[str] = set()
        for raw in values:
            clean = " ".join(str(raw or "").split()).strip()
            if not clean:
                continue
            tid = self.ensure_taxonomy(category, clean, conn=conn)
            if tid not in seen:
                seen.add(tid)
                conn.execute(
                    f"INSERT OR IGNORE INTO {table} (media_id, taxonomy_id) VALUES (?, ?)",
                    (media_id, tid),
                )

    def _get_media_taxonomies(self, conn: sqlite3.Connection, media_id: str, category: TaxonomyCategory) -> List[str]:
        table = _TAXONOMY_JOIN_TABLE[category]
        rows = conn.execute(
            f"""
            SELECT t.name FROM {table} j
            JOIN entertainment_taxonomies t ON t.id = j.taxonomy_id
            WHERE j.media_id = ?
            ORDER BY t.name COLLATE NOCASE
            """,
            (media_id,),
        ).fetchall()
        return [r["name"] for r in rows]

    # ------------------------------------------------------------------
    # Media & External IDs
    # ------------------------------------------------------------------

    def find_media_by_external_id(self, provider: str, external_id: str, user_id: str = "default") -> Optional[str]:
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT e.media_id FROM entertainment_media_external_ids e
                JOIN entertainment_media m ON m.id = e.media_id
                WHERE lower(e.provider) = lower(?) AND e.external_id = ? AND m.user_id = ?
                """,
                (provider, str(external_id), user_id),
            ).fetchone()
        return row["media_id"] if row else None

    def find_media_by_title(self, title: str, user_id: str = "default") -> Optional[sqlite3.Row]:
        norm = " ".join((title or "").split()).strip().lower()
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                """
                SELECT * FROM entertainment_media
                WHERE user_id = ? AND (lower(title) = ? OR lower(COALESCE(original_title, '')) = ?)
                LIMIT 1
                """,
                (user_id, norm, norm),
            ).fetchone()
        return row

    def create_media_record(
        self,
        *,
        user_id: str,
        fields: Dict[str, Any],
        genres: Sequence[str],
        industries: Sequence[str],
        languages: Sequence[str],
        countries: Sequence[str],
        external_ids: Sequence[ExternalIdInput],
    ) -> str:
        media_id = f"med_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        release_year = fields.get("release_year")
        if release_year is None and fields.get("release_date"):
            m = re.match(r"^(\d{4})", str(fields["release_date"]))
            if m:
                release_year = int(m.group(1))
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """
                INSERT INTO entertainment_media (
                    id, user_id, title, original_title, content_type, overview,
                    poster_url, backdrop_url, release_date, release_year, runtime_minutes,
                    original_language, content_rating, director,
                    production_companies_json, cast_json, crew_json,
                    manually_edited_fields_json, metadata_provider, metadata_synced_at,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    media_id,
                    user_id,
                    fields["title"],
                    fields.get("original_title"),
                    fields["content_type"].value if isinstance(fields["content_type"], ContentType) else str(fields["content_type"]),
                    fields.get("overview") or "",
                    fields.get("poster_url"),
                    fields.get("backdrop_url"),
                    fields.get("release_date"),
                    release_year,
                    fields.get("runtime_minutes"),
                    fields.get("original_language"),
                    fields.get("content_rating"),
                    fields.get("director"),
                    json.dumps(fields.get("production_companies") or []),
                    json.dumps(fields.get("cast") or []),
                    json.dumps(fields.get("crew") or []),
                    json.dumps(fields.get("manually_edited_fields") or []),
                    fields.get("metadata_provider") or "manual",
                    _iso(fields.get("metadata_synced_at")),
                    now,
                    now,
                ),
            )
            self._set_media_taxonomies(conn, media_id, TaxonomyCategory.GENRE, genres)
            self._set_media_taxonomies(conn, media_id, TaxonomyCategory.INDUSTRY, industries)
            self._set_media_taxonomies(conn, media_id, TaxonomyCategory.LANGUAGE, languages)
            self._set_media_taxonomies(conn, media_id, TaxonomyCategory.COUNTRY, countries)
            self._upsert_external_ids(conn, media_id, external_ids)
        return media_id

    def _upsert_external_ids(self, conn: sqlite3.Connection, media_id: str, ext_ids: Sequence[ExternalIdInput]) -> None:
        now = _iso(_utc_now())
        for ext in ext_ids:
            provider = ext.provider.strip().lower()
            eid_val = ext.external_id.strip()
            if not provider or not eid_val:
                continue
            existing = conn.execute(
                "SELECT id, media_id FROM entertainment_media_external_ids WHERE provider = ? AND external_id = ?",
                (provider, eid_val),
            ).fetchone()
            if existing:
                if existing["media_id"] != media_id:
                    raise ValueError(f"External ID '{provider}:{eid_val}' already exists for another media record.")
                conn.execute(
                    """
                    UPDATE entertainment_media_external_ids
                    SET external_rating = ?, external_vote_count = ?, external_url = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (ext.external_rating, ext.external_vote_count, ext.external_url, now, existing["id"]),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO entertainment_media_external_ids
                        (id, media_id, provider, external_id, external_rating, external_vote_count, external_url, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        f"ext_{uuid4().hex[:12]}",
                        media_id,
                        provider,
                        eid_val,
                        ext.external_rating,
                        ext.external_vote_count,
                        ext.external_url,
                        now,
                    ),
                )

    def get_media_row(self, media_id: str, user_id: str = "default") -> Optional[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM entertainment_media WHERE id = ? AND user_id = ?",
                (media_id, user_id),
            ).fetchone()

    def list_media_rows(self, user_id: str = "default") -> List[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM entertainment_media WHERE user_id = ? ORDER BY created_at DESC",
                (user_id,),
            ).fetchall()

    def update_media_record(
        self,
        media_id: str,
        user_id: str,
        *,
        updates: Dict[str, Any],
        genres: Optional[Sequence[str]] = None,
        industries: Optional[Sequence[str]] = None,
        languages: Optional[Sequence[str]] = None,
        countries: Optional[Sequence[str]] = None,
        external_ids: Optional[Sequence[ExternalIdInput]] = None,
        mark_manual_fields: Sequence[str] = (),
    ) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT * FROM entertainment_media WHERE id = ? AND user_id = ?",
                (media_id, user_id),
            ).fetchone()
            if not row:
                return False
            manual = set(_loads_list(row["manually_edited_fields_json"]))
            manual.update(mark_manual_fields)
            cols = {
                "title": updates.get("title"),
                "original_title": updates.get("original_title"),
                "content_type": (
                    updates["content_type"].value
                    if isinstance(updates.get("content_type"), ContentType)
                    else updates.get("content_type")
                ),
                "overview": updates.get("overview"),
                "poster_url": updates.get("poster_url"),
                "backdrop_url": updates.get("backdrop_url"),
                "release_date": updates.get("release_date"),
                "release_year": updates.get("release_year"),
                "runtime_minutes": updates.get("runtime_minutes"),
                "original_language": updates.get("original_language"),
                "content_rating": updates.get("content_rating"),
                "director": updates.get("director"),
                "metadata_provider": updates.get("metadata_provider"),
                "metadata_synced_at": _iso(updates.get("metadata_synced_at")) if "metadata_synced_at" in updates else None,
            }
            sets = ["manually_edited_fields_json = ?", "updated_at = ?"]
            params: List[Any] = [json.dumps(sorted(manual)), _iso(_utc_now())]
            for key, val in cols.items():
                if key in updates:
                    sets.append(f"{key} = ?")
                    params.append(val)
            for json_col, key in (
                ("production_companies_json", "production_companies"),
                ("cast_json", "cast"),
                ("crew_json", "crew"),
            ):
                if key in updates:
                    sets.append(f"{json_col} = ?")
                    params.append(json.dumps(updates[key] or []))
            params.extend([media_id, user_id])
            conn.execute(
                f"UPDATE entertainment_media SET {', '.join(sets)} WHERE id = ? AND user_id = ?",
                params,
            )
            if genres is not None:
                self._set_media_taxonomies(conn, media_id, TaxonomyCategory.GENRE, genres)
            if industries is not None:
                self._set_media_taxonomies(conn, media_id, TaxonomyCategory.INDUSTRY, industries)
            if languages is not None:
                self._set_media_taxonomies(conn, media_id, TaxonomyCategory.LANGUAGE, languages)
            if countries is not None:
                self._set_media_taxonomies(conn, media_id, TaxonomyCategory.COUNTRY, countries)
            if external_ids is not None:
                self._upsert_external_ids(conn, media_id, external_ids)
        return True

    def delete_media_record(self, media_id: str, user_id: str = "default") -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "DELETE FROM entertainment_media WHERE id = ? AND user_id = ?",
                (media_id, user_id),
            )
            return cur.rowcount > 0

    def get_external_ids(self, media_id: str) -> List[MediaExternalId]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM entertainment_media_external_ids WHERE media_id = ? ORDER BY provider",
                (media_id,),
            ).fetchall()
        return [
            MediaExternalId(
                id=r["id"],
                media_id=r["media_id"],
                provider=r["provider"],
                external_id=r["external_id"],
                external_rating=r["external_rating"],
                external_vote_count=r["external_vote_count"],
                external_url=r["external_url"],
                updated_at=_parse_dt(r["updated_at"]) or _utc_now(),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Bulk hydration maps (avoids N+1 queries)
    # ------------------------------------------------------------------

    def load_hydration_maps(self, user_id: str = "default") -> Dict[str, Any]:
        with self._lock, closing(self._connect()) as conn:
            tax_maps: Dict[str, Dict[str, List[str]]] = {c.value: {} for c in TaxonomyCategory}
            for cat, table in _TAXONOMY_JOIN_TABLE.items():
                rows = conn.execute(
                    f"""
                    SELECT j.media_id, t.name FROM {table} j
                    JOIN entertainment_taxonomies t ON t.id = j.taxonomy_id
                    JOIN entertainment_media m ON m.id = j.media_id
                    WHERE m.user_id = ?
                    ORDER BY t.name COLLATE NOCASE
                    """,
                    (user_id,),
                ).fetchall()
                bucket = tax_maps[cat.value]
                for r in rows:
                    bucket.setdefault(r["media_id"], []).append(r["name"])

            watchlist: Dict[str, sqlite3.Row] = {
                r["media_id"]: r
                for r in conn.execute("SELECT * FROM entertainment_watchlist WHERE user_id = ?", (user_id,)).fetchall()
            }
            ratings: Dict[str, sqlite3.Row] = {
                r["media_id"]: r
                for r in conn.execute("SELECT * FROM entertainment_ratings WHERE user_id = ?", (user_id,)).fetchall()
            }
            favorites: set[str] = {
                r["media_id"]
                for r in conn.execute("SELECT media_id FROM entertainment_favorites WHERE user_id = ?", (user_id,)).fetchall()
            }
            ext_ratings: Dict[str, float] = {}
            for r in conn.execute(
                """
                SELECT e.media_id, e.provider, e.external_rating
                FROM entertainment_media_external_ids e
                JOIN entertainment_media m ON m.id = e.media_id
                WHERE m.user_id = ? AND e.external_rating IS NOT NULL
                """,
                (user_id,),
            ).fetchall():
                if r["media_id"] not in ext_ratings or r["provider"] == "tmdb":
                    ext_ratings[r["media_id"]] = float(r["external_rating"])

            ep_counts: Dict[str, Tuple[int, int]] = {}
            for r in conn.execute(
                """
                SELECT s.media_id,
                       SUM(CASE WHEN e.watched = 1 THEN 1 ELSE 0 END) AS watched_cnt,
                       COUNT(e.id) AS total_cnt
                FROM entertainment_seasons s
                JOIN entertainment_media m ON m.id = s.media_id
                LEFT JOIN entertainment_episodes e ON e.season_id = s.id
                WHERE m.user_id = ?
                GROUP BY s.media_id
                """,
                (user_id,),
            ).fetchall():
                ep_counts[r["media_id"]] = (int(r["watched_cnt"] or 0), int(r["total_cnt"] or 0))

            franchises: Dict[str, List[str]] = {}
            for r in conn.execute(
                """
                SELECT fm.media_id, f.name FROM entertainment_franchise_members fm
                JOIN entertainment_franchises f ON f.id = fm.franchise_id
                WHERE f.user_id = ?
                ORDER BY f.name COLLATE NOCASE
                """,
                (user_id,),
            ).fetchall():
                franchises.setdefault(r["media_id"], []).append(r["name"])

            last_watched: Dict[str, str] = {}
            for r in conn.execute(
                """
                SELECT media_id, MAX(watched_at) AS last_ts FROM entertainment_watch_history
                WHERE user_id = ?
                GROUP BY media_id
                """,
                (user_id,),
            ).fetchall():
                if r["last_ts"]:
                    last_watched[r["media_id"]] = str(r["last_ts"])

        return {
            "taxonomies": tax_maps,
            "watchlist": watchlist,
            "ratings": ratings,
            "favorites": favorites,
            "ext_ratings": ext_ratings,
            "ep_counts": ep_counts,
            "franchises": franchises,
            "last_watched": last_watched,
        }

    # ------------------------------------------------------------------
    # Watchlist, History, Sessions, Ratings, Favorites, Notes
    # ------------------------------------------------------------------

    def upsert_watchlist(
        self,
        user_id: str,
        media_id: str,
        *,
        status: WatchStatus,
        priority: PriorityLevel,
        notes: str,
        started_at: Optional[datetime],
        completed_at: Optional[datetime],
        rewatch_count: Optional[int],
    ) -> WatchlistRecord:
        now = _utc_now()
        status_val = status.value if isinstance(status, WatchStatus) else str(status)
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT * FROM entertainment_watchlist WHERE user_id = ? AND media_id = ?",
                (user_id, media_id),
            ).fetchone()
            if existing:
                old_status = existing["status"]
                new_rewatch = rewatch_count if rewatch_count is not None else int(existing["rewatch_count"] or 0)
                if status_val == WatchStatus.REWATCHING.value and old_status != WatchStatus.REWATCHING.value and rewatch_count is None:
                    new_rewatch += 1
                new_started = started_at or _parse_dt(existing["started_at"])
                if status_val in (WatchStatus.WATCHING.value, WatchStatus.REWATCHING.value) and not new_started:
                    new_started = now
                new_completed = completed_at or _parse_dt(existing["completed_at"])
                if status_val == WatchStatus.COMPLETED.value and not completed_at:
                    new_completed = now
                conn.execute(
                    """
                    UPDATE entertainment_watchlist
                    SET status = ?, priority = ?, notes = ?, started_at = ?, completed_at = ?,
                        rewatch_count = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        status_val,
                        priority.value,
                        notes,
                        _iso(new_started),
                        _iso(new_completed),
                        new_rewatch,
                        _iso(now),
                        existing["id"],
                    ),
                )
                row = conn.execute("SELECT * FROM entertainment_watchlist WHERE id = ?", (existing["id"],)).fetchone()
            else:
                wid = f"wl_{uuid4().hex[:12]}"
                new_started = started_at or (now if status_val in (WatchStatus.WATCHING.value, WatchStatus.REWATCHING.value) else None)
                new_completed = completed_at or (now if status_val == WatchStatus.COMPLETED.value else None)
                new_rewatch = rewatch_count if rewatch_count is not None else (1 if status_val == WatchStatus.REWATCHING.value else 0)
                conn.execute(
                    """
                    INSERT INTO entertainment_watchlist
                        (id, user_id, media_id, status, priority, notes, started_at, completed_at, rewatch_count, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        wid,
                        user_id,
                        media_id,
                        status_val,
                        priority.value,
                        notes,
                        _iso(new_started),
                        _iso(new_completed),
                        new_rewatch,
                        _iso(now),
                        _iso(now),
                    ),
                )
                row = conn.execute("SELECT * FROM entertainment_watchlist WHERE id = ?", (wid,)).fetchone()
        return self._row_to_watchlist(row)

    def delete_watchlist(self, user_id: str, media_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            cur = conn.execute(
                "DELETE FROM entertainment_watchlist WHERE user_id = ? AND media_id = ?",
                (user_id, media_id),
            )
            return cur.rowcount > 0

    def get_watchlist_status_map(self, user_id: str = "default") -> Dict[str, str]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT media_id, status FROM entertainment_watchlist WHERE user_id = ?",
                (user_id,),
            ).fetchall()
            return {str(r["media_id"]): str(r["status"]) for r in rows}

    @staticmethod
    def _row_to_watchlist(r: sqlite3.Row) -> WatchlistRecord:
        return WatchlistRecord(
            id=r["id"],
            user_id=r["user_id"],
            media_id=r["media_id"],
            status=str(r["status"]),
            priority=PriorityLevel(r["priority"]),
            notes=r["notes"] or "",
            started_at=_parse_dt(r["started_at"]),
            completed_at=_parse_dt(r["completed_at"]),
            rewatch_count=int(r["rewatch_count"] or 0),
            created_at=_parse_dt(r["created_at"]) or _utc_now(),
            updated_at=_parse_dt(r["updated_at"]) or _utc_now(),
        )

    def add_watch_history(
        self,
        user_id: str,
        media_id: str,
        *,
        episode_id: Optional[str] = None,
        watched_at: Optional[datetime] = None,
        completion_status: str = "completed",
        rewatch_number: int = 0,
        notes: str = "",
    ) -> WatchHistoryEntry:
        hid = f"wh_{uuid4().hex[:12]}"
        ts = _iso(watched_at or _utc_now())
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_watch_history
                    (id, user_id, media_id, episode_id, watched_at, completion_status, rewatch_number, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (hid, user_id, media_id, episode_id, ts, completion_status, rewatch_number, notes),
            )
            m_row = conn.execute("SELECT title, content_type FROM entertainment_media WHERE id = ?", (media_id,)).fetchone()
            ep_label = None
            if episode_id:
                er = conn.execute(
                    """
                    SELECT s.season_number, e.episode_number, e.name
                    FROM entertainment_episodes e JOIN entertainment_seasons s ON s.id = e.season_id
                    WHERE e.id = ?
                    """,
                    (episode_id,),
                ).fetchone()
                if er:
                    ep_label = f"S{er['season_number']:02d}E{er['episode_number']:02d} — {er['name']}"
        return WatchHistoryEntry(
            id=hid,
            user_id=user_id,
            media_id=media_id,
            media_title=m_row["title"] if m_row else "",
            media_type=ContentType(m_row["content_type"]) if m_row else None,
            episode_id=episode_id,
            episode_label=ep_label,
            watched_at=_parse_dt(ts) or _utc_now(),
            completion_status=completion_status,
            rewatch_number=rewatch_number,
            notes=notes,
        )

    def list_watch_history(self, user_id: str = "default", *, media_id: Optional[str] = None, limit: int = 100) -> List[WatchHistoryEntry]:
        with self._lock, closing(self._connect()) as conn:
            sql = """
                SELECT h.*, m.title AS media_title, m.content_type AS media_type,
                       s.season_number, e.episode_number, e.name AS ep_name
                FROM entertainment_watch_history h
                JOIN entertainment_media m ON m.id = h.media_id
                LEFT JOIN entertainment_episodes e ON e.id = h.episode_id
                LEFT JOIN entertainment_seasons s ON s.id = e.season_id
                WHERE h.user_id = ?
            """
            params: List[Any] = [user_id]
            if media_id:
                sql += " AND h.media_id = ?"
                params.append(media_id)
            sql += " ORDER BY h.watched_at DESC LIMIT ?"
            params.append(limit)
            rows = conn.execute(sql, params).fetchall()
        out: List[WatchHistoryEntry] = []
        for r in rows:
            ep_label = None
            if r["episode_id"] and r["season_number"] is not None:
                ep_label = f"S{int(r['season_number']):02d}E{int(r['episode_number']):02d} — {r['ep_name'] or ''}"
            out.append(
                WatchHistoryEntry(
                    id=r["id"],
                    user_id=r["user_id"],
                    media_id=r["media_id"],
                    media_title=r["media_title"],
                    media_type=ContentType(r["media_type"]),
                    episode_id=r["episode_id"],
                    episode_label=ep_label,
                    watched_at=_parse_dt(r["watched_at"]) or _utc_now(),
                    completion_status=r["completion_status"],
                    rewatch_number=int(r["rewatch_number"] or 0),
                    notes=r["notes"] or "",
                )
            )
        return out

    def create_watch_session(
        self,
        user_id: str,
        media_id: str,
        *,
        episode_id: Optional[str],
        session_date: str,
        started_at: Optional[datetime],
        ended_at: Optional[datetime],
        duration_minutes: Optional[int],
        notes: str,
    ) -> WatchSessionResponse:
        sid = f"ws_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        if duration_minutes is None and started_at and ended_at and ended_at > started_at:
            duration_minutes = int((ended_at - started_at).total_seconds() // 60)
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_watch_sessions
                    (id, user_id, media_id, episode_id, session_date, started_at, ended_at, duration_minutes, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (sid, user_id, media_id, episode_id, session_date, _iso(started_at), _iso(ended_at), duration_minutes, notes, now),
            )
            m_row = conn.execute("SELECT title FROM entertainment_media WHERE id = ?", (media_id,)).fetchone()
        return WatchSessionResponse(
            id=sid,
            user_id=user_id,
            media_id=media_id,
            media_title=m_row["title"] if m_row else "",
            episode_id=episode_id,
            session_date=session_date,
            started_at=started_at,
            ended_at=ended_at,
            duration_minutes=duration_minutes,
            notes=notes,
            created_at=_parse_dt(now) or _utc_now(),
        )

    def list_watch_sessions(self, user_id: str = "default", limit: int = 100) -> List[WatchSessionResponse]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT ws.*, m.title AS media_title
                FROM entertainment_watch_sessions ws
                JOIN entertainment_media m ON m.id = ws.media_id
                WHERE ws.user_id = ?
                ORDER BY ws.session_date DESC, ws.created_at DESC
                LIMIT ?
                """,
                (user_id, limit),
            ).fetchall()
        return [
            WatchSessionResponse(
                id=r["id"],
                user_id=r["user_id"],
                media_id=r["media_id"],
                media_title=r["media_title"],
                episode_id=r["episode_id"],
                session_date=r["session_date"],
                started_at=_parse_dt(r["started_at"]),
                ended_at=_parse_dt(r["ended_at"]),
                duration_minutes=r["duration_minutes"],
                notes=r["notes"] or "",
                created_at=_parse_dt(r["created_at"]) or _utc_now(),
            )
            for r in rows
        ]

    def upsert_rating(self, user_id: str, media_id: str, score: int, review: str) -> RatingResponse:
        now = _iso(_utc_now())
        with self._lock, closing(self._connect()) as conn, conn:
            existing = conn.execute(
                "SELECT id, rated_at FROM entertainment_ratings WHERE user_id = ? AND media_id = ?",
                (user_id, media_id),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE entertainment_ratings SET score = ?, review = ?, updated_at = ? WHERE id = ?",
                    (score, review, now, existing["id"]),
                )
                rid, rated_at = existing["id"], existing["rated_at"]
            else:
                rid, rated_at = f"rt_{uuid4().hex[:12]}", now
                conn.execute(
                    """
                    INSERT INTO entertainment_ratings (id, user_id, media_id, score, review, rated_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (rid, user_id, media_id, score, review, rated_at, now),
                )
        return RatingResponse(
            id=rid,
            user_id=user_id,
            media_id=media_id,
            score=score,
            review=review,
            rated_at=_parse_dt(rated_at) or _utc_now(),
            updated_at=_parse_dt(now) or _utc_now(),
        )

    def toggle_favorite(self, user_id: str, media_id: str, *, force: Optional[bool] = None) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            exists = conn.execute(
                "SELECT 1 FROM entertainment_favorites WHERE user_id = ? AND media_id = ?",
                (user_id, media_id),
            ).fetchone() is not None
            target = (not exists) if force is None else force
            if target and not exists:
                conn.execute(
                    "INSERT INTO entertainment_favorites (user_id, media_id, created_at) VALUES (?, ?, ?)",
                    (user_id, media_id, _iso(_utc_now())),
                )
            elif not target and exists:
                conn.execute(
                    "DELETE FROM entertainment_favorites WHERE user_id = ? AND media_id = ?",
                    (user_id, media_id),
                )
            return target

    def add_note(self, user_id: str, entity_type: str, entity_id: str, content: str) -> EntertainmentNoteResponse:
        nid = f"en_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_notes (id, user_id, entity_type, entity_id, content, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (nid, user_id, entity_type, entity_id, content, now, now),
            )
        return EntertainmentNoteResponse(
            id=nid,
            user_id=user_id,
            entity_type=entity_type,
            entity_id=entity_id,
            content=content,
            created_at=_parse_dt(now) or _utc_now(),
            updated_at=_parse_dt(now) or _utc_now(),
        )

    def list_notes(self, user_id: str, entity_type: str, entity_id: str) -> List[EntertainmentNoteResponse]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT * FROM entertainment_notes
                WHERE user_id = ? AND entity_type = ? AND entity_id = ?
                ORDER BY created_at DESC
                """,
                (user_id, entity_type, entity_id),
            ).fetchall()
        return [
            EntertainmentNoteResponse(
                id=r["id"],
                user_id=r["user_id"],
                entity_type=r["entity_type"],
                entity_id=r["entity_id"],
                content=r["content"],
                created_at=_parse_dt(r["created_at"]) or _utc_now(),
                updated_at=_parse_dt(r["updated_at"]) or _utc_now(),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # TV Series (Seasons -> Optional Parts -> Episodes)
    # ------------------------------------------------------------------

    def create_season(self, media_id: str, **fields: Any) -> sqlite3.Row:
        sid = f"sea_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        status = fields.get("status", SeasonStatus.UNKNOWN)
        status_val = status.value if isinstance(status, SeasonStatus) else str(status)
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_seasons
                    (id, media_id, season_number, name, overview, poster_url, release_date, episode_count, status, manual_order, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    sid,
                    media_id,
                    fields["season_number"],
                    fields["name"],
                    fields.get("overview") or "",
                    fields.get("poster_url"),
                    fields.get("release_date"),
                    fields.get("episode_count"),
                    status_val,
                    int(fields.get("manual_order") or 0),
                    now,
                ),
            )
            return conn.execute("SELECT * FROM entertainment_seasons WHERE id = ?", (sid,)).fetchone()

    def update_season(self, season_id: str, updates: Dict[str, Any]) -> Optional[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM entertainment_seasons WHERE id = ?", (season_id,)).fetchone()
            if not row:
                return None
            sets: List[str] = []
            params: List[Any] = []
            for key in ("season_number", "name", "overview", "poster_url", "release_date", "episode_count", "manual_order"):
                if key in updates:
                    sets.append(f"{key} = ?")
                    params.append(updates[key])
            if "status" in updates and updates["status"] is not None:
                st = updates["status"]
                sets.append("status = ?")
                params.append(st.value if isinstance(st, SeasonStatus) else str(st))
            if sets:
                params.append(season_id)
                conn.execute(f"UPDATE entertainment_seasons SET {', '.join(sets)} WHERE id = ?", params)
            return conn.execute("SELECT * FROM entertainment_seasons WHERE id = ?", (season_id,)).fetchone()

    def create_season_part(self, season_id: str, **fields: Any) -> sqlite3.Row:
        pid = f"prt_{uuid4().hex[:12]}"
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_season_parts
                    (id, season_id, part_number, name, overview, release_date, episode_count, manual_order)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    pid,
                    season_id,
                    fields["part_number"],
                    fields["name"],
                    fields.get("overview") or "",
                    fields.get("release_date"),
                    fields.get("episode_count"),
                    int(fields.get("manual_order") or 0),
                ),
            )
            return conn.execute("SELECT * FROM entertainment_season_parts WHERE id = ?", (pid,)).fetchone()

    def create_episode(self, season_id: str, **fields: Any) -> sqlite3.Row:
        eid = f"ep_{uuid4().hex[:12]}"
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_episodes
                    (id, season_id, part_id, episode_number, name, overview, air_date, runtime_minutes, still_url, watched, notes)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (
                    eid,
                    season_id,
                    fields.get("part_id"),
                    fields["episode_number"],
                    fields["name"],
                    fields.get("overview") or "",
                    fields.get("air_date"),
                    fields.get("runtime_minutes"),
                    fields.get("still_url"),
                    fields.get("notes") or "",
                ),
            )
            return conn.execute("SELECT * FROM entertainment_episodes WHERE id = ?", (eid,)).fetchone()

    def update_episode(self, episode_id: str, updates: Dict[str, Any]) -> Optional[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM entertainment_episodes WHERE id = ?", (episode_id,)).fetchone()
            if not row:
                return None
            sets: List[str] = []
            params: List[Any] = []
            for key in ("episode_number", "name", "part_id", "overview", "air_date", "runtime_minutes", "still_url", "notes"):
                if key in updates:
                    sets.append(f"{key} = ?")
                    params.append(updates[key])
            if "watched" in updates:
                w = bool(updates["watched"])
                sets.append("watched = ?")
                params.append(1 if w else 0)
                if w:
                    w_at = _iso(updates.get("watched_at") or _utc_now())
                    sets.append("watched_at = ?")
                    params.append(w_at)
                    if bool(row["watched"]):
                        sets.append("rewatch_count = rewatch_count + 1")
                else:
                    sets.append("watched_at = NULL")
            elif "watched_at" in updates:
                sets.append("watched_at = ?")
                params.append(_iso(updates["watched_at"]))
            if sets:
                params.append(episode_id)
                conn.execute(f"UPDATE entertainment_episodes SET {', '.join(sets)} WHERE id = ?", params)
            return conn.execute("SELECT * FROM entertainment_episodes WHERE id = ?", (episode_id,)).fetchone()

    def bulk_update_episodes(self, episode_ids: Sequence[str], *, watched: bool, watched_at: Optional[datetime]) -> List[sqlite3.Row]:
        ts = _iso(watched_at or _utc_now()) if watched else None
        out: List[sqlite3.Row] = []
        with self._lock, closing(self._connect()) as conn, conn:
            for eid in episode_ids:
                row = conn.execute("SELECT * FROM entertainment_episodes WHERE id = ?", (eid,)).fetchone()
                if not row:
                    continue
                if watched:
                    inc = 1 if bool(row["watched"]) else 0
                    conn.execute(
                        "UPDATE entertainment_episodes SET watched = 1, watched_at = ?, rewatch_count = rewatch_count + ? WHERE id = ?",
                        (ts, inc, eid),
                    )
                else:
                    conn.execute("UPDATE entertainment_episodes SET watched = 0, watched_at = NULL WHERE id = ?", (eid,))
                out.append(conn.execute("SELECT * FROM entertainment_episodes WHERE id = ?", (eid,)).fetchone())
        return out

    def get_season_with_media(self, season_id: str) -> Optional[Tuple[sqlite3.Row, sqlite3.Row]]:
        with self._lock, closing(self._connect()) as conn:
            s = conn.execute("SELECT * FROM entertainment_seasons WHERE id = ?", (season_id,)).fetchone()
            if not s:
                return None
            m = conn.execute("SELECT * FROM entertainment_media WHERE id = ?", (s["media_id"],)).fetchone()
            return (s, m) if m else None

    def get_episode_context(self, episode_id: str) -> Optional[Tuple[sqlite3.Row, sqlite3.Row, sqlite3.Row]]:
        with self._lock, closing(self._connect()) as conn:
            e = conn.execute("SELECT * FROM entertainment_episodes WHERE id = ?", (episode_id,)).fetchone()
            if not e:
                return None
            s = conn.execute("SELECT * FROM entertainment_seasons WHERE id = ?", (e["season_id"],)).fetchone()
            m = conn.execute("SELECT * FROM entertainment_media WHERE id = ?", (s["media_id"],)).fetchone() if s else None
            return (e, s, m) if (s and m) else None

    def list_seasons_tree(self, media_id: str) -> List[SeasonResponse]:
        with self._lock, closing(self._connect()) as conn:
            seasons = conn.execute(
                "SELECT * FROM entertainment_seasons WHERE media_id = ? ORDER BY manual_order, season_number",
                (media_id,),
            ).fetchall()
            result: List[SeasonResponse] = []
            for s in seasons:
                parts_rows = conn.execute(
                    "SELECT * FROM entertainment_season_parts WHERE season_id = ? ORDER BY manual_order, part_number",
                    (s["id"],),
                ).fetchall()
                ep_rows = conn.execute(
                    "SELECT * FROM entertainment_episodes WHERE season_id = ? ORDER BY episode_number",
                    (s["id"],),
                ).fetchall()
                eps = [self._row_to_episode(e) for e in ep_rows]
                part_map: Dict[str, List[EpisodeResponse]] = {p["id"]: [] for p in parts_rows}
                loose_eps: List[EpisodeResponse] = []
                for ep in eps:
                    if ep.part_id and ep.part_id in part_map:
                        part_map[ep.part_id].append(ep)
                    else:
                        loose_eps.append(ep)
                parts: List[SeasonPartResponse] = []
                for p in parts_rows:
                    peps = part_map[p["id"]]
                    p_watched = sum(1 for x in peps if x.watched)
                    p_total = len(peps) if peps else int(p["episode_count"] or 0)
                    p_pct = round(p_watched * 100.0 / p_total, 1) if p_total > 0 else None
                    parts.append(
                        SeasonPartResponse(
                            id=p["id"],
                            season_id=p["season_id"],
                            part_number=int(p["part_number"]),
                            name=p["name"],
                            overview=p["overview"] or "",
                            release_date=p["release_date"],
                            episode_count=p["episode_count"],
                            manual_order=int(p["manual_order"] or 0),
                            episodes=peps,
                            watched_episodes=p_watched,
                            total_trackable_episodes=p_total,
                            completion_pct=p_pct,
                        )
                    )
                s_watched = sum(1 for x in eps if x.watched)
                s_total = len(eps) if eps else int(s["episode_count"] or 0)
                s_pct = round(s_watched * 100.0 / s_total, 1) if s_total > 0 else None
                result.append(
                    SeasonResponse(
                        id=s["id"],
                        media_id=s["media_id"],
                        season_number=int(s["season_number"]),
                        name=s["name"],
                        overview=s["overview"] or "",
                        poster_url=s["poster_url"],
                        release_date=s["release_date"],
                        episode_count=s["episode_count"],
                        status=SeasonStatus(s["status"]),
                        manual_order=int(s["manual_order"] or 0),
                        parts=parts,
                        episodes=loose_eps if parts else eps,
                        watched_episodes=s_watched,
                        total_trackable_episodes=s_total,
                        completion_pct=s_pct,
                    )
                )
        return result

    @staticmethod
    def _row_to_episode(r: sqlite3.Row) -> EpisodeResponse:
        return EpisodeResponse(
            id=r["id"],
            season_id=r["season_id"],
            part_id=r["part_id"],
            episode_number=int(r["episode_number"]),
            name=r["name"],
            overview=r["overview"] or "",
            air_date=r["air_date"],
            runtime_minutes=r["runtime_minutes"],
            still_url=r["still_url"],
            watched=bool(r["watched"]),
            watched_at=_parse_dt(r["watched_at"]),
            rewatch_count=int(r["rewatch_count"] or 0),
            notes=r["notes"] or "",
        )

    # ------------------------------------------------------------------
    # Universes, Franchises & Relationships
    # ------------------------------------------------------------------

    def create_universe(self, user_id: str, name: str, description: str, cover_url: Optional[str]) -> sqlite3.Row:
        uid = f"uni_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_universes (id, user_id, name, description, cover_url, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (uid, user_id, name, description, cover_url, now, now),
            )
            return conn.execute("SELECT * FROM entertainment_universes WHERE id = ?", (uid,)).fetchone()

    def list_universes(self, user_id: str = "default") -> List[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                """
                SELECT u.*, COUNT(f.id) AS franchise_count
                FROM entertainment_universes u
                LEFT JOIN entertainment_franchises f ON f.universe_id = u.id
                WHERE u.user_id = ?
                GROUP BY u.id
                ORDER BY u.name COLLATE NOCASE
                """,
                (user_id,),
            ).fetchall()

    def create_franchise(self, user_id: str, **fields: Any) -> sqlite3.Row:
        fid = f"fr_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        mode = fields.get("default_order_mode", WatchOrderMode.RELEASE)
        mode_val = mode.value if isinstance(mode, WatchOrderMode) else str(mode)
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_franchises
                    (id, user_id, universe_id, name, description, cover_url, notes, default_order_mode, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (fid, user_id, fields.get("universe_id"), fields["name"], fields.get("description") or "", fields.get("cover_url"), fields.get("notes") or "", mode_val, now, now),
            )
            return conn.execute("SELECT * FROM entertainment_franchises WHERE id = ?", (fid,)).fetchone()

    def update_franchise(self, franchise_id: str, user_id: str, updates: Dict[str, Any]) -> Optional[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM entertainment_franchises WHERE id = ? AND user_id = ?",
                (franchise_id, user_id),
            ).fetchone()
            if not row:
                return None
            sets = ["updated_at = ?"]
            params: List[Any] = [_iso(_utc_now())]
            for key in ("name", "universe_id", "description", "cover_url", "notes"):
                if key in updates:
                    sets.append(f"{key} = ?")
                    params.append(updates[key])
            if "default_order_mode" in updates and updates["default_order_mode"] is not None:
                m = updates["default_order_mode"]
                sets.append("default_order_mode = ?")
                params.append(m.value if isinstance(m, WatchOrderMode) else str(m))
            params.extend([franchise_id, user_id])
            conn.execute(f"UPDATE entertainment_franchises SET {', '.join(sets)} WHERE id = ? AND user_id = ?", params)
            return conn.execute("SELECT * FROM entertainment_franchises WHERE id = ?", (franchise_id,)).fetchone()

    def delete_franchise(self, franchise_id: str, user_id: str = "default") -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM entertainment_franchises WHERE id = ? AND user_id = ?", (franchise_id, user_id)).rowcount > 0

    def list_franchises(self, user_id: str = "default") -> List[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                """
                SELECT f.*, u.name AS universe_name
                FROM entertainment_franchises f
                LEFT JOIN entertainment_universes u ON u.id = f.universe_id
                WHERE f.user_id = ?
                ORDER BY f.updated_at DESC
                """,
                (user_id,),
            ).fetchall()

    def get_franchise(self, franchise_id: str, user_id: str = "default") -> Optional[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                """
                SELECT f.*, u.name AS universe_name
                FROM entertainment_franchises f
                LEFT JOIN entertainment_universes u ON u.id = f.universe_id
                WHERE f.id = ? AND f.user_id = ?
                """,
                (franchise_id, user_id),
            ).fetchone()

    def add_franchise_member(
        self,
        franchise_id: str,
        media_id: str,
        *,
        role_label: str = "",
        manual_order: Optional[int] = None,
        chronological_order: Optional[int] = None,
    ) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            if manual_order is None:
                mx = conn.execute(
                    "SELECT COALESCE(MAX(manual_order), -1) FROM entertainment_franchise_members WHERE franchise_id = ?",
                    (franchise_id,),
                ).fetchone()[0]
                manual_order = int(mx) + 1
            conn.execute(
                """
                INSERT INTO entertainment_franchise_members (franchise_id, media_id, role_label, manual_order, chronological_order, added_at)
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(franchise_id, media_id) DO UPDATE SET
                    role_label = excluded.role_label,
                    manual_order = excluded.manual_order,
                    chronological_order = excluded.chronological_order
                """,
                (franchise_id, media_id, role_label, manual_order, chronological_order, _iso(_utc_now())),
            )
            conn.execute("UPDATE entertainment_franchises SET updated_at = ? WHERE id = ?", (_iso(_utc_now()), franchise_id))

    def remove_franchise_member(self, franchise_id: str, media_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            rc = conn.execute(
                "DELETE FROM entertainment_franchise_members WHERE franchise_id = ? AND media_id = ?",
                (franchise_id, media_id),
            ).rowcount
            if rc:
                conn.execute("UPDATE entertainment_franchises SET updated_at = ? WHERE id = ?", (_iso(_utc_now()), franchise_id))
            return rc > 0

    def list_franchise_members(self, franchise_id: str) -> List[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                """
                SELECT fm.*, m.release_date, m.release_year, m.title
                FROM entertainment_franchise_members fm
                JOIN entertainment_media m ON m.id = fm.media_id
                WHERE fm.franchise_id = ?
                """,
                (franchise_id,),
            ).fetchall()

    def update_franchise_order(self, franchise_id: str, order_mode: WatchOrderMode, items: Sequence[Tuple[str, int]]) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute("BEGIN IMMEDIATE")
            if order_mode == WatchOrderMode.MANUAL:
                for media_id, idx in items:
                    conn.execute(
                        "UPDATE entertainment_franchise_members SET manual_order = ? WHERE franchise_id = ? AND media_id = ?",
                        (idx, franchise_id, media_id),
                    )
            elif order_mode == WatchOrderMode.CHRONOLOGICAL:
                for media_id, idx in items:
                    conn.execute(
                        "UPDATE entertainment_franchise_members SET chronological_order = ? WHERE franchise_id = ? AND media_id = ?",
                        (idx, franchise_id, media_id),
                    )
            conn.execute(
                "UPDATE entertainment_franchises SET default_order_mode = ?, updated_at = ? WHERE id = ?",
                (order_mode.value, _iso(_utc_now()), franchise_id),
            )

    def create_relationship(
        self,
        user_id: str,
        source_media_id: str,
        target_media_id: str,
        rel_type: MediaRelationshipType,
        notes: str = "",
    ) -> MediaRelationshipResponse:
        rid = f"rel_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_media_relationships
                    (id, user_id, source_media_id, target_media_id, relationship_type, notes, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (rid, user_id, source_media_id, target_media_id, rel_type.value, notes, now),
            )
            st = conn.execute("SELECT title FROM entertainment_media WHERE id = ?", (source_media_id,)).fetchone()
            tt = conn.execute("SELECT title FROM entertainment_media WHERE id = ?", (target_media_id,)).fetchone()
        return MediaRelationshipResponse(
            id=rid,
            source_media_id=source_media_id,
            source_title=st["title"] if st else "",
            target_media_id=target_media_id,
            target_title=tt["title"] if tt else "",
            relationship_type=rel_type,
            notes=notes,
            created_at=_parse_dt(now) or _utc_now(),
        )

    def list_relationships_for_media(self, user_id: str, media_id: str) -> List[MediaRelationshipResponse]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT r.*, s.title AS source_title, t.title AS target_title
                FROM entertainment_media_relationships r
                JOIN entertainment_media s ON s.id = r.source_media_id
                JOIN entertainment_media t ON t.id = r.target_media_id
                WHERE r.user_id = ? AND (r.source_media_id = ? OR r.target_media_id = ?)
                ORDER BY r.created_at DESC
                """,
                (user_id, media_id, media_id),
            ).fetchall()
        return [
            MediaRelationshipResponse(
                id=r["id"],
                source_media_id=r["source_media_id"],
                source_title=r["source_title"],
                target_media_id=r["target_media_id"],
                target_title=r["target_title"],
                relationship_type=MediaRelationshipType(r["relationship_type"]),
                notes=r["notes"] or "",
                created_at=_parse_dt(r["created_at"]) or _utc_now(),
            )
            for r in rows
        ]

    def list_relationships_for_franchise(self, user_id: str, franchise_id: str) -> List[MediaRelationshipResponse]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT r.*, s.title AS source_title, t.title AS target_title
                FROM entertainment_media_relationships r
                JOIN entertainment_media s ON s.id = r.source_media_id
                JOIN entertainment_media t ON t.id = r.target_media_id
                WHERE r.user_id = ?
                  AND r.source_media_id IN (SELECT media_id FROM entertainment_franchise_members WHERE franchise_id = ?)
                  AND r.target_media_id IN (SELECT media_id FROM entertainment_franchise_members WHERE franchise_id = ?)
                ORDER BY r.created_at DESC
                """,
                (user_id, franchise_id, franchise_id),
            ).fetchall()
        return [
            MediaRelationshipResponse(
                id=r["id"],
                source_media_id=r["source_media_id"],
                source_title=r["source_title"],
                target_media_id=r["target_media_id"],
                target_title=r["target_title"],
                relationship_type=MediaRelationshipType(r["relationship_type"]),
                notes=r["notes"] or "",
                created_at=_parse_dt(r["created_at"]) or _utc_now(),
            )
            for r in rows
        ]

    def delete_relationship(self, rel_id: str, user_id: str = "default") -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM entertainment_media_relationships WHERE id = ? AND user_id = ?", (rel_id, user_id)).rowcount > 0

    def list_franchises_for_media(self, user_id: str, media_id: str) -> List[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                """
                SELECT f.*, u.name AS universe_name
                FROM entertainment_franchise_members fm
                JOIN entertainment_franchises f ON f.id = fm.franchise_id
                LEFT JOIN entertainment_universes u ON u.id = f.universe_id
                WHERE fm.media_id = ? AND f.user_id = ?
                ORDER BY f.name COLLATE NOCASE
                """,
                (media_id, user_id),
            ).fetchall()

    # ------------------------------------------------------------------
    # Collections & Custom Orders
    # ------------------------------------------------------------------

    def create_collection(self, user_id: str, **fields: Any) -> sqlite3.Row:
        cid = f"col_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_collections (id, user_id, name, description, cover_url, is_private, notes, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (cid, user_id, fields["name"], fields.get("description") or "", fields.get("cover_url"), 1 if fields.get("is_private", True) else 0, fields.get("notes") or "", now, now),
            )
            return conn.execute("SELECT * FROM entertainment_collections WHERE id = ?", (cid,)).fetchone()

    def ensure_collection(self, user_id: str, name: str) -> sqlite3.Row:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute(
                "SELECT * FROM entertainment_collections WHERE user_id = ? AND lower(name) = lower(?)",
                (user_id, name),
            ).fetchone()
            if row:
                return row
        return self.create_collection(user_id, name=name, description="Created during watchlist import.")

    def update_collection(self, collection_id: str, user_id: str, updates: Dict[str, Any]) -> Optional[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM entertainment_collections WHERE id = ? AND user_id = ?", (collection_id, user_id)).fetchone()
            if not row:
                return None
            sets = ["updated_at = ?"]
            params: List[Any] = [_iso(_utc_now())]
            for key in ("name", "description", "cover_url", "notes"):
                if key in updates:
                    sets.append(f"{key} = ?")
                    params.append(updates[key])
            if "is_private" in updates:
                sets.append("is_private = ?")
                params.append(1 if updates["is_private"] else 0)
            params.extend([collection_id, user_id])
            conn.execute(f"UPDATE entertainment_collections SET {', '.join(sets)} WHERE id = ? AND user_id = ?", params)
            return conn.execute("SELECT * FROM entertainment_collections WHERE id = ?", (collection_id,)).fetchone()

    def delete_collection(self, collection_id: str, user_id: str = "default") -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM entertainment_collections WHERE id = ? AND user_id = ?", (collection_id, user_id)).rowcount > 0

    def list_collections(self, user_id: str = "default") -> List[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM entertainment_collections WHERE user_id = ? ORDER BY updated_at DESC",
                (user_id,),
            ).fetchall()

    def get_collection(self, collection_id: str, user_id: str = "default") -> Optional[sqlite3.Row]:
        with self._lock, closing(self._connect()) as conn:
            return conn.execute(
                "SELECT * FROM entertainment_collections WHERE id = ? AND user_id = ?",
                (collection_id, user_id),
            ).fetchone()

    def add_collection_item(self, collection_id: str, media_id: str, manual_order: Optional[int] = None) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            if manual_order is None:
                mx = conn.execute(
                    "SELECT COALESCE(MAX(manual_order), -1) FROM entertainment_collection_items WHERE collection_id = ?",
                    (collection_id,),
                ).fetchone()[0]
                manual_order = int(mx) + 1
            conn.execute(
                """
                INSERT INTO entertainment_collection_items (collection_id, media_id, manual_order, added_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(collection_id, media_id) DO UPDATE SET manual_order = excluded.manual_order
                """,
                (collection_id, media_id, manual_order, _iso(_utc_now())),
            )
            conn.execute("UPDATE entertainment_collections SET updated_at = ? WHERE id = ?", (_iso(_utc_now()), collection_id))

    def remove_collection_item(self, collection_id: str, media_id: str) -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute(
                "DELETE FROM entertainment_collection_items WHERE collection_id = ? AND media_id = ?",
                (collection_id, media_id),
            ).rowcount > 0

    def list_collection_media_ids(self, collection_id: str) -> List[str]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT media_id FROM entertainment_collection_items WHERE collection_id = ? ORDER BY manual_order, added_at",
                (collection_id,),
            ).fetchall()
        return [r["media_id"] for r in rows]

    def reorder_collection_items(self, collection_id: str, items: Sequence[Tuple[str, int]]) -> None:
        with self._lock, closing(self._connect()) as conn, conn:
            for media_id, idx in items:
                conn.execute(
                    "UPDATE entertainment_collection_items SET manual_order = ? WHERE collection_id = ? AND media_id = ?",
                    (idx, collection_id, media_id),
                )
            conn.execute("UPDATE entertainment_collections SET updated_at = ? WHERE id = ?", (_iso(_utc_now()), collection_id))

    def list_collection_names_for_media(self, user_id: str, media_id: str) -> List[str]:
        with self._lock, closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT c.name FROM entertainment_collection_items ci
                JOIN entertainment_collections c ON c.id = ci.collection_id
                WHERE ci.media_id = ? AND c.user_id = ?
                ORDER BY c.name COLLATE NOCASE
                """,
                (media_id, user_id),
            ).fetchall()
        return [r["name"] for r in rows]

    # ------------------------------------------------------------------
    # Reminders
    # ------------------------------------------------------------------

    def create_reminder(
        self,
        user_id: str,
        *,
        media_id: Optional[str],
        title: str,
        remind_at: str,
        release_date: Optional[str],
        notes: str,
    ) -> EntertainmentReminderResponse:
        rid = f"erem_{uuid4().hex[:12]}"
        now = _iso(_utc_now())
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_reminders (id, user_id, media_id, title, remind_at, release_date, notes, completed, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?)
                """,
                (rid, user_id, media_id, title, remind_at, release_date, notes, now),
            )
            mt = conn.execute("SELECT title FROM entertainment_media WHERE id = ?", (media_id,)).fetchone() if media_id else None
        return EntertainmentReminderResponse(
            id=rid,
            user_id=user_id,
            media_id=media_id,
            media_title=mt["title"] if mt else None,
            title=title,
            remind_at=remind_at,
            release_date=release_date,
            notes=notes,
            completed=False,
            created_at=_parse_dt(now) or _utc_now(),
        )

    def update_reminder(self, reminder_id: str, user_id: str, updates: Dict[str, Any]) -> Optional[EntertainmentReminderResponse]:
        with self._lock, closing(self._connect()) as conn, conn:
            row = conn.execute("SELECT * FROM entertainment_reminders WHERE id = ? AND user_id = ?", (reminder_id, user_id)).fetchone()
            if not row:
                return None
            sets: List[str] = []
            params: List[Any] = []
            for k in ("title", "remind_at", "release_date", "notes"):
                if k in updates:
                    sets.append(f"{k} = ?")
                    params.append(updates[k])
            if "completed" in updates:
                sets.append("completed = ?")
                params.append(1 if updates["completed"] else 0)
            if sets:
                params.extend([reminder_id, user_id])
                conn.execute(f"UPDATE entertainment_reminders SET {', '.join(sets)} WHERE id = ? AND user_id = ?", params)
            r = conn.execute(
                """
                SELECT r.*, m.title AS media_title
                FROM entertainment_reminders r
                LEFT JOIN entertainment_media m ON m.id = r.media_id
                WHERE r.id = ?
                """,
                (reminder_id,),
            ).fetchone()
        return EntertainmentReminderResponse(
            id=r["id"],
            user_id=r["user_id"],
            media_id=r["media_id"],
            media_title=r["media_title"],
            title=r["title"],
            remind_at=r["remind_at"],
            release_date=r["release_date"],
            notes=r["notes"] or "",
            completed=bool(r["completed"]),
            created_at=_parse_dt(r["created_at"]) or _utc_now(),
        )

    def delete_reminder(self, reminder_id: str, user_id: str = "default") -> bool:
        with self._lock, closing(self._connect()) as conn, conn:
            return conn.execute("DELETE FROM entertainment_reminders WHERE id = ? AND user_id = ?", (reminder_id, user_id)).rowcount > 0

    def list_reminders(self, user_id: str = "default", *, include_completed: bool = False) -> List[EntertainmentReminderResponse]:
        with self._lock, closing(self._connect()) as conn:
            where = "r.user_id = ?" + ("" if include_completed else " AND r.completed = 0")
            rows = conn.execute(
                f"""
                SELECT r.*, m.title AS media_title
                FROM entertainment_reminders r
                LEFT JOIN entertainment_media m ON m.id = r.media_id
                WHERE {where}
                ORDER BY r.remind_at ASC
                """,
                (user_id,),
            ).fetchall()
        return [
            EntertainmentReminderResponse(
                id=r["id"],
                user_id=r["user_id"],
                media_id=r["media_id"],
                media_title=r["media_title"],
                title=r["title"],
                remind_at=r["remind_at"],
                release_date=r["release_date"],
                notes=r["notes"] or "",
                completed=bool(r["completed"]),
                created_at=_parse_dt(r["created_at"]) or _utc_now(),
            )
            for r in rows
        ]

    # ------------------------------------------------------------------
    # TMDb Response Cache
    # ------------------------------------------------------------------

    def get_cache(self, key: str) -> Optional[Dict[str, Any]]:
        now = _iso(_utc_now())
        with self._lock, closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT payload_json, expires_at FROM entertainment_tmdb_cache WHERE cache_key = ?",
                (key,),
            ).fetchone()
            if not row or str(row["expires_at"]) <= now:
                return None
            try:
                return json.loads(row["payload_json"])
            except (ValueError, TypeError):
                return None

    def set_cache(self, key: str, payload: Dict[str, Any], ttl_seconds: int = 86400) -> None:
        now_dt = _utc_now()
        exp_dt = datetime.fromtimestamp(now_dt.timestamp() + max(60, ttl_seconds), tz=timezone.utc)
        with self._lock, closing(self._connect()) as conn, conn:
            conn.execute(
                """
                INSERT INTO entertainment_tmdb_cache (cache_key, payload_json, fetched_at, expires_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    payload_json = excluded.payload_json,
                    fetched_at = excluded.fetched_at,
                    expires_at = excluded.expires_at
                """,
                (key, json.dumps(payload), _iso(now_dt), _iso(exp_dt)),
            )

    def count_cache(self) -> int:
        with self._lock, closing(self._connect()) as conn:
            return int(conn.execute("SELECT COUNT(*) FROM entertainment_tmdb_cache").fetchone()[0])


sqlite_entertainment = SqliteEntertainmentRepository()
