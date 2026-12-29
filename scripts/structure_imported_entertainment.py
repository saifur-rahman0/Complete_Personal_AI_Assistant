"""Convert imported Microsoft To Do 'Parts/Steps:' notes and 'Series:' placeholders
into real normalized franchises, franchise members, seasons, optional parts, and episodes.

Safe & idempotent: only touches notes starting with 'Parts/Steps:' and preserves all other notes,
ratings, favorites, and manual edits.
"""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Dict, List, Optional, Tuple
from uuid import uuid4

from contracts.db import connect_sqlite_wal

_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_LIST_TO_INDUSTRY = {
    "Bangla Movies": "Bangla",
    "Bollywood Movies": "Bollywood",
    "Hollywood Movies": "Hollywood",
    "South Indian Movies": "South Indian",
    "Foreign Movie": "Other",
    "TV SERIES: Bangla": "Bangla",
    "TV SERIES: Indian": "Bollywood",
    "TV SERIES: English": "Hollywood",
    "TV SERIES: Foreign": "Other",
    "TV Series: MCU": "Hollywood",
}

_STEP_RE = re.compile(r"^\[([ xX])\]\s*(.+)$")


def _iso_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _extract_date_and_year(text: str) -> Tuple[Optional[str], Optional[int], str]:
    """Extracts release_date (YYYY-MM-DD / YYYY-MM) and release_year from messy step text."""
    rel_date: Optional[str] = None
    rel_year: Optional[int] = None
    cleaned = text

    # Full date like "(24 March 2026)" or "(5 June 2025)"
    m_full = re.search(r"\((\d{1,2})\s+([A-Za-z]+)\s+(\d{4})\)", cleaned)
    if m_full and m_full.group(2).lower() in _MONTHS:
        day, mon, yr = int(m_full.group(1)), _MONTHS[m_full.group(2).lower()], int(m_full.group(3))
        rel_date = f"{yr:04d}-{mon:02d}-{day:02d}"
        rel_year = yr
        cleaned = cleaned[:m_full.start()] + cleaned[m_full.end():]
    else:
        # Month + year like "(march 2027)"
        m_my = re.search(r"\(([A-Za-z]+)\s+(\d{4})\)", cleaned)
        if m_my and m_my.group(1).lower() in _MONTHS:
            mon, yr = _MONTHS[m_my.group(1).lower()], int(m_my.group(2))
            rel_date = f"{yr:04d}-{mon:02d}"
            rel_year = yr
            cleaned = cleaned[:m_my.start()] + cleaned[m_my.end():]
        else:
            # Year in parentheses like "(2027)" or bare trailing year like "2025"
            m_py = re.search(r"\((\d{4})\)", cleaned)
            if m_py and 1900 <= int(m_py.group(1)) <= 2035:
                rel_year = int(m_py.group(1))
                cleaned = cleaned[:m_py.start()] + cleaned[m_py.end():]
            else:
                m_yr = re.search(r"\b(19\d{2}|20[0-3]\d)\b", cleaned)
                if m_yr:
                    rel_year = int(m_yr.group(1))
                    # Only strip trailing bare year
                    if m_yr.end() == len(cleaned.strip()):
                        cleaned = cleaned[:m_yr.start()]

    cleaned = re.sub(r"\(\s*_+\s*\)", "", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -–:|,")
    return rel_date, rel_year, cleaned


def _parse_steps(note_content: str) -> List[Tuple[bool, str]]:
    raw = note_content.strip()
    if raw.startswith("Parts/Steps:"):
        raw = raw[len("Parts/Steps:"):].strip()
    parts = [p.strip() for p in raw.split("|") if p.strip()]
    out: List[Tuple[bool, str]] = []
    for p in parts:
        m = _STEP_RE.match(p)
        if m:
            out.append((m.group(1).lower() == "x", m.group(2).strip()))
    return out


def _ensure_taxonomy(conn, category: str, name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.strip().lower()).strip("-")
    row = conn.execute(
        "SELECT id FROM entertainment_taxonomies WHERE category = ? AND slug = ?",
        (category, slug),
    ).fetchone()
    if row:
        return row[0]
    tid = f"tax_{category}_{slug}"
    conn.execute(
        "INSERT OR IGNORE INTO entertainment_taxonomies (id, category, name, slug, is_custom) VALUES (?, ?, ?, ?, 1)",
        (tid, category, name, slug),
    )
    return tid


def _ensure_season(conn, media_id: str, season_num: int, name: str, rel_date: Optional[str], ep_count: Optional[int], status: str) -> str:
    row = conn.execute(
        "SELECT id FROM entertainment_seasons WHERE media_id = ? AND season_number = ?",
        (media_id, season_num),
    ).fetchone()
    if row:
        conn.execute(
            "UPDATE entertainment_seasons SET name = COALESCE(?, name), release_date = COALESCE(release_date, ?), "
            "episode_count = COALESCE(?, episode_count), status = ? WHERE id = ?",
            (name, rel_date, ep_count, status, row[0]),
        )
        return row[0]
    sid = f"sea_{uuid4().hex[:12]}"
    conn.execute(
        "INSERT INTO entertainment_seasons (id, media_id, season_number, name, overview, release_date, episode_count, status, manual_order, created_at) "
        "VALUES (?, ?, ?, ?, '', ?, ?, ?, ?, ?)",
        (sid, media_id, season_num, name, rel_date, ep_count, status, season_num, _iso_now()),
    )
    return sid


def _ensure_part(conn, season_id: str, part_num: int, name: str, rel_date: Optional[str], ep_count: Optional[int]) -> str:
    row = conn.execute(
        "SELECT id FROM entertainment_season_parts WHERE season_id = ? AND part_number = ?",
        (season_id, part_num),
    ).fetchone()
    if row:
        return row[0]
    pid = f"prt_{uuid4().hex[:12]}"
    conn.execute(
        "INSERT INTO entertainment_season_parts (id, season_id, part_number, name, overview, release_date, episode_count, manual_order) "
        "VALUES (?, ?, ?, ?, '', ?, ?, ?)",
        (pid, season_id, part_num, name, rel_date, ep_count, part_num),
    )
    return pid


def _ensure_episode(conn, season_id: str, ep_num: int, name: str, watched: bool, part_id: Optional[str] = None) -> bool:
    row = conn.execute(
        "SELECT id FROM entertainment_episodes WHERE season_id = ? AND episode_number = ?",
        (season_id, ep_num),
    ).fetchone()
    if row:
        return False
    eid = f"ep_{uuid4().hex[:12]}"
    now = _iso_now() if watched else None
    conn.execute(
        "INSERT INTO entertainment_episodes (id, season_id, part_id, episode_number, name, overview, watched, watched_at, rewatch_count, notes) "
        "VALUES (?, ?, ?, ?, ?, '', ?, ?, 0, '')",
        (eid, season_id, part_id, ep_num, name, 1 if watched else 0, now),
    )
    return True


def migrate_all() -> Dict[str, int]:
    conn = connect_sqlite_wal()
    conn.execute("PRAGMA foreign_keys = ON;")
    stats = {
        "franchises_created": 0,
        "franchise_members_added": 0,
        "movie_entries_created": 0,
        "placeholders_removed": 0,
        "seasons_created": 0,
        "parts_created": 0,
        "episodes_created": 0,
        "notes_migrated": 0,
        "industries_tagged": 0,
    }

    now = _iso_now()
    with conn:
        # 1. Tag industries from imported collection names cleanly
        col_rows = conn.execute(
            "SELECT ci.media_id, c.name FROM entertainment_collection_items ci "
            "JOIN entertainment_collections c ON c.id = ci.collection_id"
        ).fetchall()
        media_cols: Dict[str, List[str]] = {}
        for mid, cname in col_rows:
            media_cols.setdefault(mid, []).append(cname)
            ind = _LIST_TO_INDUSTRY.get(cname)
            if ind:
                tid = _ensure_taxonomy(conn, "industry", ind)
                cur = conn.execute(
                    "INSERT OR IGNORE INTO entertainment_media_industries (media_id, taxonomy_id) VALUES (?, ?)",
                    (mid, tid),
                )
                stats["industries_tagged"] += cur.rowcount

        # Fetch all notes with Parts/Steps
        note_rows = conn.execute(
            "SELECT n.id, n.entity_id, n.content, m.user_id, m.title, m.content_type "
            "FROM entertainment_notes n "
            "JOIN entertainment_media m ON m.id = n.entity_id "
            "WHERE n.entity_type = 'media' AND n.content LIKE 'Parts/Steps:%'"
        ).fetchall()

        # Also handle any 'Series:' items even without Parts/Steps note
        existing_note_mids = {r[1] for r in note_rows}
        extra_series = conn.execute(
            "SELECT NULL, m.id, '', m.user_id, m.title, m.content_type "
            "FROM entertainment_media m "
            "WHERE (lower(m.title) LIKE 'series:%' OR lower(m.title) LIKE 'series::%')"
        ).fetchall()
        all_rows = list(note_rows) + [r for r in extra_series if r[1] not in existing_note_mids]

        # Build quick lookup of media titles
        existing_media: Dict[Tuple[str, str], str] = {}
        for mid, uid, t in conn.execute("SELECT id, user_id, title FROM entertainment_media").fetchall():
            existing_media[(uid, " ".join(t.split()).strip().lower())] = mid

        for note_id, media_id, content, user_id, title, content_type in all_rows:
            cols = media_cols.get(media_id, [])
            is_movie_list = any(c in ("Bangla Movies", "Bollywood Movies", "Foreign Movie", "Hollywood Movies", "South Indian Movies") for c in cols)
            is_series_prefix = bool(re.match(r"^series:+", title.strip(), re.IGNORECASE))
            steps = _parse_steps(content) if content else []

            # Case A: Movie Franchise ('Series: ...' or movie list item with multiple movie sub-steps)
            has_season_word = any(re.search(r"\b(season|series|episode|ep)\b", s[1], re.IGNORECASE) for s in steps)
            if is_series_prefix or (is_movie_list and steps and not has_season_word):
                fr_name = re.sub(r"^series:+\s*", "", title.strip(), flags=re.IGNORECASE).strip()
                if not fr_name:
                    continue
                fr_row = conn.execute(
                    "SELECT id FROM entertainment_franchises WHERE user_id = ? AND lower(name) = lower(?)",
                    (user_id, fr_name),
                ).fetchone()
                if fr_row:
                    fr_id = fr_row[0]
                else:
                    fr_id = f"fr_{uuid4().hex[:12]}"
                    conn.execute(
                        "INSERT INTO entertainment_franchises (id, user_id, name, description, notes, default_order_mode, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, '', 'release', ?, ?)",
                        (fr_id, user_id, fr_name, f"Imported franchise from {', '.join(cols) or 'Watchlist'}.", now, now),
                    )
                    stats["franchises_created"] += 1

                col_ids = [
                    r[0] for r in conn.execute(
                        "SELECT collection_id FROM entertainment_collection_items WHERE media_id = ?",
                        (media_id,),
                    ).fetchall()
                ]
                ind_names = [_LIST_TO_INDUSTRY[c] for c in cols if c in _LIST_TO_INDUSTRY]

                if not steps:
                    # Keep the media item itself as a franchise member if it had no sub-steps
                    conn.execute(
                        "INSERT OR IGNORE INTO entertainment_franchise_members (franchise_id, media_id, role_label, manual_order, added_at) "
                        "VALUES (?, ?, '', 0, ?)",
                        (fr_id, media_id, now),
                    )
                    stats["franchise_members_added"] += 1
                    continue

                for idx, (done, raw_step) in enumerate(steps):
                    rel_date, rel_year, step_title = _extract_date_and_year(raw_step)
                    if not step_title:
                        step_title = raw_step
                    norm = " ".join(step_title.split()).strip().lower()
                    member_id = existing_media.get((user_id, norm))
                    if not member_id:
                        member_id = f"med_{uuid4().hex[:12]}"
                        conn.execute(
                            "INSERT INTO entertainment_media (id, user_id, title, content_type, overview, release_date, release_year, "
                            "manually_edited_fields_json, metadata_provider, created_at, updated_at) "
                            "VALUES (?, ?, ?, 'movie', '', ?, ?, '[]', 'manual', ?, ?)",
                            (member_id, user_id, step_title, rel_date, rel_year, now, now),
                        )
                        existing_media[(user_id, norm)] = member_id
                        stats["movie_entries_created"] += 1
                        wl_status = "completed" if done else "want_to_watch"
                        conn.execute(
                            "INSERT OR IGNORE INTO entertainment_watchlist (id, user_id, media_id, status, priority, notes, completed_at, rewatch_count, created_at, updated_at) "
                            "VALUES (?, ?, ?, ?, 'medium', '', ?, 0, ?, ?)",
                            (f"wl_{uuid4().hex[:12]}", user_id, member_id, wl_status, now if done else None, now, now),
                        )
                    else:
                        if rel_date:
                            conn.execute("UPDATE entertainment_media SET release_date = COALESCE(release_date, ?) WHERE id = ?", (rel_date, member_id))
                        if rel_year:
                            conn.execute("UPDATE entertainment_media SET release_year = COALESCE(release_year, ?) WHERE id = ?", (rel_year, member_id))

                    for cid in col_ids:
                        conn.execute(
                            "INSERT OR IGNORE INTO entertainment_collection_items (collection_id, media_id, manual_order, added_at) "
                            "VALUES (?, ?, ?, ?)",
                            (cid, member_id, idx, now),
                        )
                    for ind in ind_names:
                        tid = _ensure_taxonomy(conn, "industry", ind)
                        conn.execute("INSERT OR IGNORE INTO entertainment_media_industries (media_id, taxonomy_id) VALUES (?, ?)", (member_id, tid))

                    cur = conn.execute(
                        "INSERT OR IGNORE INTO entertainment_franchise_members (franchise_id, media_id, role_label, manual_order, added_at) "
                        "VALUES (?, ?, '', ?, ?)",
                        (fr_id, member_id, idx, now),
                    )
                    stats["franchise_members_added"] += cur.rowcount

                # Remove the migrated Parts/Steps note and the 'Series:' placeholder media row
                if note_id:
                    conn.execute("DELETE FROM entertainment_notes WHERE id = ?", (note_id,))
                    stats["notes_migrated"] += 1
                if is_series_prefix or (is_movie_list and len(steps) >= 2):
                    conn.execute("DELETE FROM entertainment_media WHERE id = ?", (media_id,))
                    stats["placeholders_removed"] += 1
                continue

            # Case B: TV / Web / Anime / MCU Series with Season / Part / Episode steps
            if not steps:
                continue

            # Make sure series items in TV lists aren't typed as movie
            if any(c.startswith("TV ") for c in cols) and content_type == "movie":
                conn.execute("UPDATE entertainment_media SET content_type = 'tv_series' WHERE id = ?", (media_id,))

            parsed_any = False
            flat_ep_idx = 0
            for done, raw_step in steps:
                rel_date, rel_year, cleaned = _extract_date_and_year(raw_step)
                date_str = rel_date or (str(rel_year) if rel_year else None)

                m_sp = re.search(r"\b(?:season|series)\s*(\d+)\b(?:.*?\bpart\s*(\d+)\b)?(?:.*?\bepisodes?\s*(\d+))?", cleaned, re.IGNORECASE)
                m_only_ep = re.match(r"^(?:episode|ep)\s*(\d+)\b(.*)$", cleaned, re.IGNORECASE)
                m_total_eps = re.match(r"^episodes?\s*(\d+)$", cleaned, re.IGNORECASE)

                if m_sp:
                    s_num = int(m_sp.group(1))
                    p_num = int(m_sp.group(2)) if m_sp.group(2) else None
                    ep_cnt = int(m_sp.group(3)) if m_sp.group(3) else None
                    status = "completed" if done else ("upcoming" if (rel_year and rel_year >= 2026) else "unknown")
                    s_id = _ensure_season(conn, media_id, s_num, f"Season {s_num}", date_str, ep_cnt, status)
                    stats["seasons_created"] += 1
                    p_id = None
                    if p_num is not None:
                        p_id = _ensure_part(conn, s_id, p_num, f"Part {p_num}", date_str, ep_cnt)
                        stats["parts_created"] += 1
                    if ep_cnt and 0 < ep_cnt <= 200:
                        existing_ep_max = conn.execute(
                            "SELECT COALESCE(MAX(episode_number), 0) FROM entertainment_episodes WHERE season_id = ?",
                            (s_id,),
                        ).fetchone()[0]
                        start_num = (existing_ep_max + 1) if p_num is not None else 1
                        for k in range(ep_cnt):
                            ep_no = start_num + k
                            if _ensure_episode(conn, s_id, ep_no, f"Episode {ep_no}", done, part_id=p_id):
                                stats["episodes_created"] += 1
                    parsed_any = True
                elif m_only_ep:
                    ep_no = int(m_only_ep.group(1))
                    # Distinguish "Episode 8" (single count like Indubala Bhaater Hotel 2023) vs "Episode 1 | Episode 2 | ..."
                    if len(steps) == 1 and ep_no > 1 and not m_only_ep.group(2).strip():
                        s_id = _ensure_season(conn, media_id, 1, "Season 1", date_str, ep_no, "completed" if done else "unknown")
                        stats["seasons_created"] += 1
                        for k in range(1, ep_no + 1):
                            if _ensure_episode(conn, s_id, k, f"Episode {k}", done):
                                stats["episodes_created"] += 1
                    else:
                        flat_ep_idx += 1
                        s_id = _ensure_season(conn, media_id, 1, "Season 1", date_str, None, "completed" if done else "unknown")
                        ep_title = m_only_ep.group(2).strip(" -:") or f"Episode {ep_no}"
                        if _ensure_episode(conn, s_id, ep_no, ep_title, done):
                            stats["episodes_created"] += 1
                    parsed_any = True
                elif m_total_eps:
                    ep_cnt = int(m_total_eps.group(1))
                    if 0 < ep_cnt <= 300:
                        s_id = _ensure_season(conn, media_id, 1, "Season 1", date_str, ep_cnt, "completed" if done else "unknown")
                        stats["seasons_created"] += 1
                        for k in range(1, ep_cnt + 1):
                            if _ensure_episode(conn, s_id, k, f"Episode {k}", done):
                                stats["episodes_created"] += 1
                        parsed_any = True

            if parsed_any and note_id:
                conn.execute("DELETE FROM entertainment_notes WHERE id = ?", (note_id,))
                stats["notes_migrated"] += 1

    conn.commit()
    return stats


if __name__ == "__main__":
    res = migrate_all()
    for k, v in res.items():
        print(f"  {k}: {v}")
