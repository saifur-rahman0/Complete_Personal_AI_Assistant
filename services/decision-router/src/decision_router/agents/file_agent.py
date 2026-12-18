from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import httpx

from contracts.files import FileHybridMatch, FileHybridSearchRequest, FileHybridSearchResponse
from contracts.tasks.models import (
    AgentRole,
    TaskCreateRequest,
    TaskPriority,
    TaskResponse,
    TaskStatus,
    TaskTargetDevice,
)
from decision_router.config import settings

logger = logging.getLogger("decision_router.file_agent")

_DRIVE_WORD_MAP: Dict[str, str] = {
    "c": "C",
    "সি": "C",
    "d": "D",
    "ডি": "D",
    "e": "E",
    "ই": "E",
    "f": "F",
    "এফ": "F",
    "g": "G",
    "জি": "G",
    "h": "H",
    "এইচ": "H",
}

_BANGLA_PHONETIC_REPLACEMENTS: Tuple[Tuple[str, str], ...] = (
    ("ওয়ান পাঞ্চ ম্যান", "one punch man"),
    ("ওয়ান পাঞ্চ ম্যান", "one punch man"),
    ("ওয়ান পাঞ্চ", "one punch"),
    ("ওয়ান পাঞ্চ", "one punch"),
    ("সিজন ওয়ান", "season 1 s01"),
    ("সিজন ওয়ান", "season 1 s01"),
    ("সিজন টু", "season 2 s02"),
    ("সিজন থ্রি", "season 3 s03"),
    ("সিজন ১", "season 1 s01"),
    ("সিজন ২", "season 2 s02"),
    ("সিজন ৩", "season 3 s03"),
    ("এপিসোড ওয়ান", "episode 1 e01"),
    ("এপিসোড ওয়ান", "episode 1 e01"),
    ("এপিসোড টু", "episode 2 e02"),
    ("এপিসোড থ্রি", "episode 3 e03"),
    ("এপিসোড ফোর", "episode 4 e04"),
    ("এপিসোড ফাইভ", "episode 5 e05"),
    ("এপিসোড সিক্স", "episode 6 e06"),
    ("এপিসোড সেভেন", "episode 7 e07"),
    ("এপিসোড এইট", "episode 8 e08"),
    ("এপিসোড নাইন", "episode 9 e09"),
    ("এপিসোড টেন", "episode 10 e10"),
    ("এপিসোড ৯", "episode 9 e09"),
    ("এপিসোড ১", "episode 1 e01"),
    ("মুভি", "movie movies"),
    ("মুভিজ", "movies"),
    ("ভিডিও", "video"),
    ("মিডিয়া", "media"),
    ("মিডিয়া", "media"),
    ("ফোল্ডার", "folder"),
    ("বাজেট", "budget"),
    ("রিপোর্ট", "report"),
    ("প্রজেক্ট", "project"),
    ("সিভি", "cv resume"),
    ("রেজুমি", "resume"),
)

_NUMBER_WORDS: Dict[str, int] = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "ওয়ান": 1, "ওয়ান": 1, "টু": 2, "থ্রি": 3, "ফোর": 4, "ফাইভ": 5,
    "সিক্স": 6, "সেভেন": 7, "এইট": 8, "নাইন": 9, "টেন": 10,
}

_MONTH_MAP: Dict[str, int] = {
    "jan": 1, "january": 1,
    "feb": 2, "february": 2,
    "mar": 3, "march": 3,
    "apr": 4, "april": 4,
    "may": 5,
    "jun": 6, "june": 6,
    "jul": 7, "july": 7,
    "aug": 8, "august": 8,
    "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10,
    "nov": 11, "november": 11,
    "dec": 12, "december": 12,
}


def normalize_drive_letter(text: str) -> Optional[str]:
    """Extracts a Windows drive letter (e.g. 'D') from English or Bangla phrasing."""
    if not text:
        return None
    m = re.search(r"\b([C-Zc-z]):(?:\\|/)?", text)
    if m:
        return m.group(1).upper()
    m_word = re.search(r"\b([C-Zc-z])\s+(?:drive|ড্রাইভ)\b", text, re.IGNORECASE)
    if m_word:
        return m_word.group(1).upper()
    m_bn = re.search(r"(সি|ডি|ই|এফ|জি|এইচ)\s*(?:ড্রাইভ|drive)", text, re.IGNORECASE)
    if m_bn:
        return _DRIVE_WORD_MAP.get(m_bn.group(1))
    return None


def translate_bangla_file_terms(text: str) -> str:
    """Translates common Bangla phonetic folder/episode/file terms into searchable ASCII tokens."""
    out = text or ""
    for src, dst in _BANGLA_PHONETIC_REPLACEMENTS:
        out = out.replace(src, f" {dst} ")
    return out


def extract_episode_code(text: str) -> Optional[str]:
    """Normalizes natural phrasing like 'Season 1 Episode 9' or 'সিজন ওয়ানের এপিসোড নাইন' -> 'S01E09'."""
    translated = translate_bangla_file_terms(text).lower()
    m = re.search(r"\bs(\d{1,2})\s*e(\d{1,3})\b", translated, re.IGNORECASE)
    if m:
        return f"S{int(m.group(1)):02d}E{int(m.group(2)):02d}"

    s_num: Optional[int] = None
    e_num: Optional[int] = None
    m_s = re.search(r"\bseason\s+([a-z0-9]+)\b", translated)
    if m_s:
        tok = m_s.group(1)
        s_num = int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok)
    m_e = re.search(r"\b(?:episode|ep)\s+([a-z0-9]+)\b", translated)
    if m_e:
        tok = m_e.group(1)
        e_num = int(tok) if tok.isdigit() else _NUMBER_WORDS.get(tok)
    if s_num is not None and e_num is not None:
        return f"S{s_num:02d}E{e_num:02d}"
    if e_num is not None:
        return f"E{e_num:02d}"
    return None


def parse_date_hint(hint: str, now: Optional[datetime] = None) -> Tuple[Optional[str], Optional[str]]:
    """
    Converts natural English or Bangla date hints ('last month', 'গত মাসে', 'today', '2026-11')
    into UTC ISO-8601 (date_from, date_to) bounds.
    """
    text = (hint or "").strip().lower()
    if not text:
        return (None, None)

    ref = now or datetime.now().astimezone()
    local_tz = ref.tzinfo or timezone.utc
    start_today = ref.replace(hour=0, minute=0, second=0, microsecond=0)

    def _to_iso_pair(start_dt: datetime, end_dt: datetime) -> Tuple[str, str]:
        return (
            start_dt.astimezone(timezone.utc).isoformat(),
            end_dt.astimezone(timezone.utc).isoformat(),
        )

    if any(k in text for k in ("today", "আজকে", "আজ")):
        return _to_iso_pair(start_today, start_today + timedelta(days=1))

    if any(k in text for k in ("yesterday", "গতকাল")):
        y = start_today - timedelta(days=1)
        return _to_iso_pair(y, start_today)

    if any(k in text for k in ("this week", "এই সপ্তাহ")):
        monday = start_today - timedelta(days=start_today.weekday())
        return _to_iso_pair(monday, monday + timedelta(days=7))

    if any(k in text for k in ("last week", "গত সপ্তাহ")):
        this_mon = start_today - timedelta(days=start_today.weekday())
        last_mon = this_mon - timedelta(days=7)
        return _to_iso_pair(last_mon, this_mon)

    if any(k in text for k in ("this month", "এই মাস")):
        m_start = start_today.replace(day=1)
        next_m = (m_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return _to_iso_pair(m_start, next_m)

    if any(k in text for k in ("last month", "গত মাস", "গত মাসে")):
        this_m = start_today.replace(day=1)
        last_m_end = this_m
        last_m_start = (this_m - timedelta(days=1)).replace(day=1)
        return _to_iso_pair(last_m_start, last_m_end)

    m_ym = re.search(r"\b(20\d{2})-(\d{2})(?:-(\d{2}))?\b", text)
    if m_ym:
        year = int(m_ym.group(1))
        month = max(1, min(12, int(m_ym.group(2))))
        if m_ym.group(3):
            day = max(1, min(31, int(m_ym.group(3))))
            d_start = datetime(year, month, day, tzinfo=local_tz)
            return _to_iso_pair(d_start, d_start + timedelta(days=1))
        d_start = datetime(year, month, 1, tzinfo=local_tz)
        next_m = (d_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return _to_iso_pair(d_start, next_m)

    m_month_name = re.search(
        r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\s*(20\d{2})?\b",
        text,
    )
    if m_month_name:
        month = _MONTH_MAP.get(m_month_name.group(1), ref.month)
        year = int(m_month_name.group(2)) if m_month_name.group(2) else ref.year
        if not m_month_name.group(2) and month > ref.month:
            year -= 1
        d_start = datetime(year, month, 1, tzinfo=local_tz)
        next_m = (d_start.replace(day=28) + timedelta(days=4)).replace(day=1)
        return _to_iso_pair(d_start, next_m)

    return (None, None)


def _fuzzy_tokens(text: str) -> List[str]:
    translated = translate_bangla_file_terms(text).lower()
    raw_tokens = re.findall(r"[a-z0-9]{2,}", translated)
    out: List[str] = []
    for tok in raw_tokens:
        out.append(tok)
        if tok == "men":
            out.append("man")
        elif tok == "man":
            out.append("men")
        elif tok.endswith("s") and len(tok) > 3:
            out.append(tok[:-1])
    return list(dict.fromkeys(out))


def _score_candidate_name(name: str, query_tokens: List[str], episode_code: Optional[str] = None) -> float:
    low = name.lower()
    score = 0.0
    for tok in query_tokens:
        if tok in low:
            score += 1.0
    if episode_code:
        if episode_code.lower() in low:
            score += 4.0
        elif episode_code.startswith("S") and episode_code[3:].lower() in low:
            score += 1.5
    return score


def _format_file_url(path: str) -> str:
    norm_path = path.replace("\\", "/")
    if not norm_path.startswith("/"):
        norm_path = "/" + norm_path
    return f"file://{norm_path}"


def _short_date(iso_str: Optional[str]) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).astimezone()
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return str(iso_str)[:10]


class AutonomousFileAgent:
    """
    Bounded multi-step autonomous File Agent (`max_steps = 4`):
      1. Hybrid indexed search (SQLite metadata/date + FTS5 + 768d/256d vectors + fuzzy episode normalization)
      2. Drive / root folder discovery fallback via windows-agent if index misses
      3. Fuzzy folder drill-down (`One Punch Man` -> `D:\\Media\\Movies\\One Punch Men`)
      4. Grounded clickable markdown formatting with excerpts & modified dates
    """

    MAX_STEPS = 4

    def __init__(
        self,
        automation_url: Optional[str] = None,
        task_url: Optional[str] = None,
        embed_fn: Optional[Callable[[str], Optional[List[float]]]] = None,
        search_fn: Optional[Callable[[FileHybridSearchRequest], Optional[FileHybridSearchResponse]]] = None,
        task_runner: Optional[Callable[[str, Dict[str, Any], float], Optional[TaskResponse]]] = None,
    ) -> None:
        self._automation_url = (automation_url or settings.AUTOMATION_SERVICE_URL).rstrip("/")
        self._task_url = (task_url or settings.TASK_SERVICE_URL).rstrip("/")
        self._embed_fn = embed_fn
        self._search_fn = search_fn
        self._task_runner = task_runner

    def embed_query_768d(self, query: str) -> Optional[List[float]]:
        if self._embed_fn is not None:
            return self._embed_fn(query)
        api_key = (settings.GEMINI_API_KEY or "").strip()
        if not api_key or settings.ONLINE_LLM_PROVIDER == "none":
            return None
        embed_model = "gemini-embedding-001"
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{embed_model}:embedContent?key={api_key}"
        )
        payload = {
            "model": f"models/{embed_model}",
            "content": {"parts": [{"text": query[:1500]}]},
            "taskType": "RETRIEVAL_QUERY",
            "outputDimensionality": 768,
        }
        try:
            with httpx.Client(timeout=2.5) as client:
                resp = client.post(url, json=payload)
                if resp.status_code != 200:
                    return None
                vals = ((resp.json().get("embedding") or {}).get("values")) or []
                return [float(v) for v in vals] if vals else None
        except Exception as e:
            logger.debug("Query embedding skipped (%s); continuing with Stage 1 FTS5 + 256d.", e)
            return None

    def search_indexed_files(self, req: FileHybridSearchRequest) -> Optional[FileHybridSearchResponse]:
        if self._search_fn is not None:
            return self._search_fn(req)
        try:
            with httpx.Client(base_url=self._automation_url, timeout=4.0) as client:
                resp = client.post("/api/v1/files/search", json=req.model_dump(mode="json"))
                if resp.status_code == 200:
                    return FileHybridSearchResponse(**resp.json())
        except Exception as e:
            logger.debug("Indexed file search failed (%s).", e)
        return None

    def _run_windows_file_task(
        self,
        action: str,
        payload: Dict[str, Any],
        timeout_seconds: float = 10.0,
    ) -> Optional[TaskResponse]:
        if self._task_runner is not None:
            return self._task_runner(action, payload, timeout_seconds)
        task_create = TaskCreateRequest(
            title=f"File Agent: {action.replace('_', ' ').title()}",
            description=f"Autonomous file lookup ({action})",
            target_device=TaskTargetDevice.WINDOWS,
            priority=TaskPriority.HIGH,
            agent_role=AgentRole.FILE_AGENT,
            payload={"action": action, **payload},
        )
        try:
            with httpx.Client(base_url=self._task_url, timeout=5.0) as client:
                resp = client.post("/api/v1/tasks", json=task_create.model_dump(mode="json"))
                resp.raise_for_status()
                created = TaskResponse(**resp.json())
                deadline = time.time() + timeout_seconds
                while time.time() < deadline:
                    time.sleep(0.15)
                    r = client.get(f"/api/v1/tasks/{created.id}")
                    if r.status_code == 200:
                        t = TaskResponse(**r.json())
                        if t.status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.AWAITING_APPROVAL):
                            return t
        except Exception as e:
            logger.debug("Windows file task %s failed: %s", action, e)
        return None

    def format_index_matches(
        self,
        matches: List[FileHybridMatch],
        *,
        heading: str,
        episode_code: Optional[str] = None,
    ) -> str:
        if not matches:
            return ""
        lines = [heading]
        seen_paths = set()
        for m in matches[:20]:
            f = m.file
            if f.file_path in seen_paths:
                continue
            seen_paths.add(f.file_path)
            size_label = f"{f.size_bytes / (1024 * 1024):.1f} MB" if f.size_bytes >= 1024 * 1024 else f"{max(1, f.size_bytes // 1024)} KB"
            date_str = _short_date(f.mtime_utc.isoformat() if isinstance(f.mtime_utc, datetime) else str(f.mtime_utc or ""))
            meta_parts = [p for p in [size_label, date_str] if p]
            meta = f" — {' • '.join(meta_parts)}" if meta_parts else ""
            lines.append(f"• [{f.file_name}]({_format_file_url(f.file_path)}){meta}")
            if m.matched_chunk:
                snippet = " ".join(m.matched_chunk.strip().split())
                if len(snippet) > 180:
                    snippet = snippet[:177] + "..."
                lines.append(f"  > Snippet: {snippet}")
        if episode_code and len(matches) == 1:
            lines.append(f"\nMatched `{episode_code}` at `{matches[0].file.file_path}`.")
        return "\n".join(lines)

    def format_live_files(
        self,
        files: List[Dict[str, Any]],
        *,
        folder: str,
        query_tokens: List[str],
        episode_code: Optional[str] = None,
    ) -> str:
        if not files:
            return f"No matching files found in **{folder}**."
        scored: List[Tuple[float, Dict[str, Any]]] = []
        for item in files:
            name = str(item.get("name") or "")
            sc = _score_candidate_name(name, query_tokens, episode_code=episode_code)
            scored.append((sc, item))
        if query_tokens or episode_code:
            scored.sort(key=lambda pair: pair[0], reverse=True)
            positive = [pair for pair in scored if pair[0] > 0]
            if episode_code and positive and positive[0][0] >= 3.0:
                chosen = [pair[1] for pair in positive[:5]]
            elif positive:
                chosen = [pair[1] for pair in positive[:20]]
            else:
                chosen = [pair[1] for pair in scored[:20]]
        else:
            chosen = files[:25]

        lines = [f"Found **{len(chosen)}** item{'s' if len(chosen) != 1 else ''} in **{folder}**:"]
        for f in chosen:
            name = str(f.get("name") or "item")
            path = str(f.get("path") or "")
            is_dir = bool(f.get("is_dir"))
            size_fmt = "Folder" if is_dir else str(f.get("size_formatted") or "")
            prefix = "📁 " if is_dir else "• "
            suffix = f" — {size_fmt}" if size_fmt else ""
            lines.append(f"{prefix}[{name}]({_format_file_url(path)}){suffix}")
        return "\n".join(lines)

    def resolve_file_query(
        self,
        *,
        prompt: str,
        query: str = "",
        folder_hint: Optional[str] = None,
        drive_letter: Optional[str] = None,
        file_type: Optional[str] = None,
        media_kind: Optional[str] = None,
        date_hint: Optional[str] = None,
        limit: int = 12,
    ) -> Dict[str, Any]:
        """
        Executes up to MAX_STEPS (4) steps to answer a file lookup / content / media question:
          Step 1: Search indexed files & chunks in automation-service.
          Step 2: If index misses & a drive/folder hint is given, list root drive or fuzzy folder on disk.
          Step 3: Pick highest-scoring subdirectory (e.g. Media -> Movies -> One Punch Men) & drill down.
          Step 4: Search/list target folder and score exact episode/file match.
        """
        combined_text = " ".join(p for p in [prompt, query, folder_hint or "", date_hint or ""] if p).strip()
        resolved_drive = (drive_letter or normalize_drive_letter(combined_text) or "").upper() or None
        translated_query = translate_bangla_file_terms(query or prompt).strip()
        translated_folder = translate_bangla_file_terms(folder_hint or "").strip() or None
        episode_code = extract_episode_code(combined_text)
        if episode_code and episode_code.lower() not in translated_query.lower():
            translated_query = f"{translated_query} {episode_code}".strip()

        date_from, date_to = parse_date_hint(date_hint or prompt)
        q_tokens = _fuzzy_tokens(translated_query + " " + (translated_folder or ""))
        steps_used = 0
        last_task: Optional[TaskResponse] = None

        # Step 1: Query Cold File Index first (only embed when content/semantic lookup is useful)
        steps_used += 1
        use_embed = not episode_code and len(translated_query.split()) >= 2
        q_vec = self.embed_query_768d(translated_query) if use_embed else None
        idx_req = FileHybridSearchRequest(
            query=translated_query or (translated_folder or "*"),
            query_embedding=q_vec,
            folder_hint=translated_folder,
            drive_letter=resolved_drive,
            file_type=file_type,
            media_kind=media_kind,
            date_from=date_from,
            date_to=date_to,
            limit=limit,
        )
        idx_resp = self.search_indexed_files(idx_req)
        if idx_resp and idx_resp.results:
            top_score = idx_resp.results[0].score
            episode_satisfied = True
            if episode_code:
                episode_satisfied = any(
                    episode_code.lower() in m.file.file_name.lower()
                    for m in idx_resp.results
                )
            if episode_satisfied and (top_score >= 0.25 or file_type or media_kind or date_from):
                heading = (
                    f"Found **{len(idx_resp.results)}** indexed match{'es' if len(idx_resp.results) != 1 else ''}"
                    + (f" on `{resolved_drive}:\\`" if resolved_drive else "")
                    + ":"
                )
                return {
                    "message": self.format_index_matches(
                        idx_resp.results,
                        heading=heading,
                        episode_code=episode_code,
                    ),
                    "task": None,
                    "steps_used": steps_used,
                    "source": "cold_index",
                }

        # Step 2: Live workstation discovery when index missed or folder not yet scanned
        candidate_dir = f"{resolved_drive}:\\" if resolved_drive else None
        if not candidate_dir and not translated_folder:
            return {
                "message": (
                    f"I searched the indexed files for \"{query or prompt}\" "
                    f"({idx_resp.total_indexed_files if idx_resp else 0} files indexed so far) "
                    "but didn't find a matching file yet. You can tell me which drive or folder to inspect, "
                    "or wait for the background indexer to finish scanning your drives."
                ),
                "task": None,
                "steps_used": steps_used,
                "source": "cold_index_empty",
            }

        # Direct drive/folder listing or fuzzy folder resolution
        steps_used += 1
        target_for_direct = (
            f"{resolved_drive}:\\{translated_folder}"
            if resolved_drive and translated_folder
            else (candidate_dir or translated_folder or "")
        )
        direct_action = "list_directory"
        direct_task = self._run_windows_file_task(
            direct_action,
            {"directory_path": target_for_direct},
            timeout_seconds=10.0,
        )
        last_task = direct_task

        if direct_task and direct_task.status == TaskStatus.COMPLETED:
            files = (direct_task.result_data or {}).get("files", [])
            actual_folder = str((direct_task.result_data or {}).get("folder") or target_for_direct)
            # Check if we got files matching the query/episode directly
            if files and (not translated_folder or actual_folder.rstrip("\\/").lower() != (candidate_dir or "").rstrip("\\/").lower()):
                return {
                    "message": self.format_live_files(
                        files,
                        folder=actual_folder,
                        query_tokens=q_tokens,
                        episode_code=episode_code,
                    ),
                    "task": direct_task,
                    "steps_used": steps_used,
                    "source": "live_disk",
                }

        # Step 3: List drive root if `D:\Folder` didn't resolve at top level, then inspect subfolders / recursive search
        if resolved_drive and steps_used < self.MAX_STEPS:
            steps_used += 1
            root_path = f"{resolved_drive}:\\"
            root_task = direct_task if (
                direct_task
                and target_for_direct.rstrip("\\/").lower() == root_path.rstrip("\\/").lower()
            ) else self._run_windows_file_task("list_directory", {"directory_path": root_path}, timeout_seconds=10.0)
            last_task = root_task or last_task

            if root_task and root_task.status == TaskStatus.COMPLETED:
                root_entries = (root_task.result_data or {}).get("files", [])
                dirs = [e for e in root_entries if e.get("is_dir")]

                # Pure "list D:\ folders" request with no deep folder/episode hint
                if not translated_folder and not episode_code and not file_type and not media_kind:
                    return {
                        "message": self.format_live_files(root_entries, folder=root_path, query_tokens=[]),
                        "task": root_task,
                        "steps_used": steps_used,
                        "source": "live_disk_root",
                    }

                # Choose top container / fuzzy-matching subdirectory on D:\
                folder_tokens = _fuzzy_tokens(translated_folder or translated_query)
                ranked_dirs = sorted(
                    dirs,
                    key=lambda d: (
                        _score_candidate_name(str(d.get("name") or ""), folder_tokens)
                        + (0.5 if str(d.get("name") or "").lower() in {"media", "movies", "videos", "series", "anime", "documents", "work", "projects"} else 0.0)
                    ),
                    reverse=True,
                )
                search_root = str(ranked_dirs[0].get("path") or root_path) if ranked_dirs else root_path

                # Step 4: Bounded recursive search inside best matching subtree
                if steps_used < self.MAX_STEPS:
                    steps_used += 1
                    pat = f"*.{file_type.lstrip('.')}" if file_type else "*"
                    sub_task = self._run_windows_file_task(
                        "search_files",
                        {"directory_path": search_root, "pattern": pat, "recursive": True},
                        timeout_seconds=12.0,
                    )
                    if sub_task and sub_task.status == TaskStatus.COMPLETED:
                        last_task = sub_task
                        sub_files = (sub_task.result_data or {}).get("files", [])
                        if sub_files:
                            return {
                                "message": self.format_live_files(
                                    sub_files,
                                    folder=str((sub_task.result_data or {}).get("folder") or search_root),
                                    query_tokens=q_tokens,
                                    episode_code=episode_code,
                                ),
                                "task": sub_task,
                                "steps_used": steps_used,
                                "source": "live_disk_recursive",
                            }

        err_hint = last_task.error_message if (last_task and last_task.error_message) else "No matching files found."
        return {
            "message": f"I checked your indexed files and `{candidate_dir or translated_folder}`, but could not find matching files ({err_hint}).",
            "task": last_task,
            "steps_used": steps_used,
            "source": "not_found",
        }


autonomous_file_agent = AutonomousFileAgent()
