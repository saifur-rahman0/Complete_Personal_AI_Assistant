from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
import json
import logging
from pathlib import Path
import re
import time
from typing import Any, Callable, Dict, List, Optional, Tuple
import unicodedata
from urllib.parse import unquote
from uuid import uuid4
import httpx
from core_security.http_tls import shared_ssl_context

from contracts.files import FileHybridMatch, FileHybridSearchRequest, FileHybridSearchResponse
from core_security.taint import detect_prompt_injection, wrap_untrusted_content
from contracts.tasks.models import (
    AgentRole,
    TaskCreateRequest,
    TaskPriority,
    TaskResponse,
    TaskStatus,
    TaskTargetDevice,
)
from decision_router.agents.orchestrator import agent_orchestrator
from decision_router.agents.search_keywords import extract_search_keywords
from decision_router.classifiers.llm_extractor import format_local_datetime_context, llm_extractor
from decision_router.config import settings
from decision_router.jobs import STOPPED_MESSAGE, JobStopped, check_stopped, current_job_id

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
    """Unicode-normalizes user queries without hardcoded movie/word replacement lists."""
    return unicodedata.normalize("NFC", text or "").strip()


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


# The Windows agent stops after this many entries.
_MOST_LISTED, _MOST_FOUND = 300, 150
# A picture that was not read before is looked at by the model first.
_READ_WAIT_S = 60.0
_READ_CHARS = 6000
_CUT_NOTE = "The file goes on after this. If the answer is not in this part, say so; do not guess it."
_FULL_PATH = re.compile(r"^(?:file:/+)?([A-Za-z]:[\\/].+)$")


def _counts(files: List[Dict[str, Any]], limit: int) -> Dict[str, Any]:
    """Exact numbers, because the model only sees the first entries and counts badly."""
    kinds = Counter("folders" if f.get("is_directory") else (Path(str(f.get("name") or "")).suffix.lower() or "no extension") for f in files)
    return {"total": len(files), "counts_by_type": dict(kinds.most_common()), "counts_complete": len(files) < limit}


def _short_date(iso_str: Optional[str]) -> str:
    if not iso_str:
        return ""
    try:
        dt = datetime.fromisoformat(str(iso_str).replace("Z", "+00:00")).astimezone()
        return dt.strftime("%Y-%m-%d")
    except Exception:
        return str(iso_str)[:10]


_FILE_BRAIN_TOOLS: List[Dict[str, Any]] = [
    {
        "functionDeclarations": [
            {
                "name": "search_file_index",
                "description": (
                    "Search the cold file index database (SQLite FTS5 + vectors + metadata + date range) "
                    "across all indexed drives (C, D, E, F). Start here for fast lookup by topic, content, date, or episode."
                ),
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "query": {"type": "STRING", "description": "Search topic, filename, keywords, or normalized episode code like 'S01E09'."},
                        "folder_hint": {"type": "STRING"},
                        "drive_letter": {"type": "STRING"},
                        "file_type": {"type": "STRING"},
                        "media_kind": {"type": "STRING"},
                        "date_hint": {"type": "STRING"},
                        "limit": {"type": "INTEGER"},
                    },
                    "required": ["query"],
                },
            },
            {
                "name": "get_index_stats",
                "description": "Check what drives, file counts, pending cloud embeddings, and pause status are currently in the cold file index DB.",
                "parameters": {"type": "OBJECT", "properties": {}},
            },
            {
                "name": "list_directory",
                "description": "List immediate files and folders inside a Windows directory or non-OS drive root (e.g. 'D:\\', 'E:\\', 'D:\\Media'). Supports fuzzy folder matching.",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "directory_path": {"type": "STRING", "description": "Clean Windows directory path (NEVER a shell command like dir)."},
                    },
                    "required": ["directory_path"],
                },
            },
            {
                "name": "search_files",
                "description": "Search files recursively on live disk inside a specific directory using a simple glob pattern (e.g. '*', '*.pdf', '*.mkv').",
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "directory_path": {"type": "STRING"},
                        "pattern": {"type": "STRING"},
                        "recursive": {"type": "BOOLEAN"},
                    },
                    "required": ["directory_path"],
                },
            },
            {
                "name": "read_file_content",
                "description": (
                    "Read one specific file: text, PDF, Office, and also pictures, screenshots and scans "
                    "(returns the words in them in any language and what they show)."
                ),
                "parameters": {
                    "type": "OBJECT",
                    "properties": {
                        "file_path": {"type": "STRING"},
                    },
                    "required": ["file_path"],
                },
            },
        ]
    }
]

_FILE_BRAIN_SYSTEM_PROMPT = """You are the autonomous File & Workspace Agent brain inside the user's Windows PC.
YOU decide which tool to call step-by-step until you verify the exact answer from real data:
1. Prefer `search_file_index` first (fast DB search across metadata, content chunks, dates, and fuzzy episode names).
2. If the index misses or a drive/folder might not be scanned yet, inspect `get_index_stats`, `list_directory` (supports `D:\\`, `E:\\`, `F:\\`), or `search_files` inside the right subfolder.
3. Use `read_file_content` when the user asks about a file's internal details and snippets aren't enough. It also reads pictures, so NEVER say you cannot see an image. `metadata` holds when and where a photo was taken, its camera, the length of a video, the author and pages of a document.
4. NEVER fabricate paths, dates, or file sizes; never output CMD/PowerShell commands; and never claim a file is deleted/moved/copied (this brain is read & investigation only; destructive actions go through approval workflow). Only quote dates that appear verbatim in `modified_at` or `mtime_utc`.
5. For "today" / "recent" / "what did I download" questions, do NOT search literally for the word `"download"` as a filename! Use `search_files` with `pattern='*'` inside the requested folder (or `search_file_index` with `query='*'` and `date_hint='today'`) and inspect each item's `modified_at` timestamp.
6. When presenting found files or folders, ALWAYS format each match as a clickable markdown link:
   `• [exact_file_name](file:///D:/path/to/file) — size • YYYY-MM-DD` (use `📁 ` prefix for folders).
   Include a `  > Snippet: ...` line when quoting document contents.
7. For "how many files" list the folder once and answer from `counts_by_type`; when `counts_complete` is false, say "at least".
8. Reply in the user's language (warm Bangla/Banglish if asked in Bangla/Banglish, clear English if English)."""


class AutonomousFileAgent:
    """
    LLM-driven autonomous File Agent (`max_steps = 5`):
      - Primary brain: bounded Gemini ReAct tool-calling loop where the MODEL itself picks
        every next step (index DB search, index stats, drive listing, fuzzy folder walk, content read).
      - Safety: read-only investigation tools only; never runs shell commands.
      - Live dashboard visibility: reports `brain_file_*` active state to `agent_orchestrator`.
      - Offline fallback: deterministic 4-step resolver if Gemini is unavailable.
    """

    MAX_STEPS = 4
    MAX_BRAIN_STEPS = 5

    def __init__(
        self,
        automation_url: Optional[str] = None,
        task_url: Optional[str] = None,
        embed_fn: Optional[Callable[[str], Optional[List[float]]]] = None,
        search_fn: Optional[Callable[[FileHybridSearchRequest], Optional[FileHybridSearchResponse]]] = None,
        task_runner: Optional[Callable[[str, Dict[str, Any], float], Optional[TaskResponse]]] = None,
        tool_step_fn: Optional[Callable[..., Optional[Dict[str, Any]]]] = None,
    ) -> None:
        self._automation_url = (automation_url or settings.AUTOMATION_SERVICE_URL).rstrip("/")
        self._task_url = (task_url or settings.TASK_SERVICE_URL).rstrip("/")
        self._embed_fn = embed_fn
        self._search_fn = search_fn
        self._task_runner = task_runner
        self._tool_step_fn = tool_step_fn

    def embed_query_768d(self, query: str) -> Optional[List[float]]:
        if self._embed_fn is not None:
            return self._embed_fn(query)
        api_key = (settings.GEMINI_API_KEY or "").strip()
        if not api_key or settings.ONLINE_LLM_PROVIDER == "none":
            return None
        headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
        for embed_model in ("gemini-embedding-2", "gemini-embedding-001"):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{embed_model}:embedContent"
            payload = {
                "model": f"models/{embed_model}",
                "content": {"parts": [{"text": query[:1500]}]},
                "taskType": "RETRIEVAL_QUERY",
                "outputDimensionality": 768,
            }
            try:
                with httpx.Client(verify=shared_ssl_context(), timeout=2.5, headers=headers) as client:
                    resp = client.post(url, json=payload)
                    if resp.status_code == 404:
                        continue
                    if resp.status_code != 200:
                        return None
                    vals = ((resp.json().get("embedding") or {}).get("values")) or []
                    return [float(v) for v in vals] if vals else None
            except Exception as e:
                logger.debug("Query embedding skipped (%s); continuing with Stage 1 FTS5 + 256d.", e)
                return None
        return None

    def search_indexed_files(self, req: FileHybridSearchRequest) -> Optional[FileHybridSearchResponse]:
        if self._search_fn is not None:
            return self._search_fn(req)
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=self._automation_url, timeout=4.0) as client:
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
            parent_job_id=current_job_id(),
        )
        check_stopped()
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=self._task_url, timeout=5.0) as client:
                resp = client.post("/api/v1/tasks", json=task_create.model_dump(mode="json"))
                resp.raise_for_status()
                created = TaskResponse(**resp.json())
                deadline = time.time() + timeout_seconds
                while time.time() < deadline:
                    time.sleep(0.15)
                    check_stopped()
                    r = client.get(f"/api/v1/tasks/{created.id}")
                    if r.status_code == 200:
                        t = TaskResponse(**r.json())
                        if t.status in (
                            TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.AWAITING_APPROVAL, TaskStatus.CANCELLED
                        ):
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
            is_dir = bool(f.get("is_directory"))
            size_fmt = "Folder" if is_dir else str(f.get("size_formatted") or "")
            prefix = "📁 " if is_dir else "• "
            suffix = f" — {size_fmt}" if size_fmt else ""
            lines.append(f"{prefix}[{name}]({_format_file_url(path)}){suffix}")
        return "\n".join(lines)

    def _get_index_stats(self) -> Dict[str, Any]:
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=self._automation_url, timeout=3.0) as client:
                r = client.get("/api/v1/files/index/stats")
                if r.status_code == 200:
                    return r.json()
        except Exception as e:
            return {"error": str(e)}
        return {"error": "unavailable"}

    def _run_brain_tool(
        self,
        name: str,
        args: Dict[str, Any],
    ) -> Tuple[Dict[str, Any], Optional[TaskResponse]]:
        if name == "get_index_stats":
            return self._get_index_stats(), None

        if name == "search_file_index":
            q = translate_bangla_file_terms(str(args.get("query") or "")).strip()
            ep = extract_episode_code(q)
            d_from, d_to = parse_date_hint(str(args.get("date_hint") or q))
            use_emb = not ep and len(q.split()) >= 2
            q_vec = self.embed_query_768d(q) if use_emb else None
            req = FileHybridSearchRequest(
                query=q or "*",
                query_embedding=q_vec,
                folder_hint=args.get("folder_hint"),
                drive_letter=(str(args.get("drive_letter")).upper()[:1] if args.get("drive_letter") else None),
                file_type=args.get("file_type"),
                media_kind=args.get("media_kind"),
                date_from=d_from,
                date_to=d_to,
                limit=max(1, min(int(args.get("limit") or 12), 25)),
            )
            resp = self.search_indexed_files(req)
            if not resp:
                return {"results": [], "total_indexed_files": 0}, None
            return {
                "total_indexed_files": resp.total_indexed_files,
                "results": [
                    {
                        "file_name": m.file.file_name,
                        "file_path": m.file.file_path,
                        "file_url": _format_file_url(m.file.file_path),
                        "size_bytes": m.file.size_bytes,
                        "mtime_utc": _short_date(m.file.mtime_utc.isoformat() if isinstance(m.file.mtime_utc, datetime) else str(m.file.mtime_utc or "")),
                        "score": round(float(m.score), 3),
                        "matched_chunk": (m.matched_chunk or "")[:360],
                        "metadata": m.file.metadata,
                        "match_reasons": m.match_reasons,
                    }
                    for m in resp.results[:15]
                ],
            }, None

        if name == "list_directory":
            dir_p = str(args.get("directory_path") or "").strip()
            t = self._run_windows_file_task("list_directory", {"directory_path": dir_p}, timeout_seconds=10.0)
            if not t:
                return {"error": f"Could not reach windows-agent for list_directory({dir_p})"}, None
            if t.status != TaskStatus.COMPLETED:
                return {"status": t.status.value, "error": t.error_message or "failed"}, t
            files = (t.result_data or {}).get("files", [])
            dirs = [f for f in files if f.get("is_directory")]
            non_dirs = sorted(
                [f for f in files if not f.get("is_directory")],
                key=lambda f: str(f.get("modified_at") or ""),
                reverse=True,
            )
            ordered = non_dirs + dirs
            return {
                "folder": (t.result_data or {}).get("folder") or dir_p,
                "total_count": len(files),
                "items": [
                    {
                        "name": f.get("name"),
                        "path": f.get("path"),
                        "file_url": _format_file_url(str(f.get("path") or "")),
                        "is_dir": bool(f.get("is_directory")),
                        "size_formatted": f.get("size_formatted", ""),
                        "modified_at": _short_date(str(f.get("modified_at") or "")),
                    }
                    for f in ordered[:60]
                ],
                **_counts(files, _MOST_LISTED),
            }, t

        if name == "search_files":
            dir_p = str(args.get("directory_path") or "").strip()
            pat = str(args.get("pattern") or "*").strip()
            rec = bool(args.get("recursive", True))
            t = self._run_windows_file_task(
                "search_files",
                {"directory_path": dir_p, "pattern": pat, "recursive": rec},
                timeout_seconds=12.0,
            )
            if not t:
                return {"error": f"Could not reach windows-agent for search_files({dir_p})"}, None
            if t.status != TaskStatus.COMPLETED:
                return {"status": t.status.value, "error": t.error_message or "failed"}, t
            files = (t.result_data or {}).get("files", [])
            dirs = [f for f in files if f.get("is_directory")]
            non_dirs = sorted(
                [f for f in files if not f.get("is_directory")],
                key=lambda f: str(f.get("modified_at") or ""),
                reverse=True,
            )
            ordered = non_dirs + dirs
            return {
                "folder": (t.result_data or {}).get("folder") or dir_p,
                "total_count": len(files),
                "items": [
                    {
                        "name": f.get("name"),
                        "path": f.get("path"),
                        "file_url": _format_file_url(str(f.get("path") or "")),
                        "is_dir": bool(f.get("is_directory")),
                        "size_formatted": f.get("size_formatted", ""),
                        "modified_at": _short_date(str(f.get("modified_at") or "")),
                    }
                    for f in ordered[:60]
                ],
                **_counts(files, _MOST_FOUND),
            }, t

        if name == "read_file_content":
            fp = str(args.get("file_path") or "").strip()
            t = self._run_windows_file_task("read_file", {"file_path": fp}, timeout_seconds=_READ_WAIT_S)
            if not t:
                return {"error": f"Could not read file {fp}"}, None
            if t.status != TaskStatus.COMPLETED:
                return {"status": t.status.value, "error": t.error_message or "failed"}, t
            whole = str((t.result_data or {}).get("content") or "")
            raw_content = whole[:_READ_CHARS]
            is_cut = len(whole) > _READ_CHARS or bool((t.result_data or {}).get("truncated"))
            inj_warnings = detect_prompt_injection(raw_content)
            return {
                "file_path": fp,
                "taint_level": "untrusted",
                "injection_warnings": inj_warnings,
                "content": wrap_untrusted_content(raw_content, source=f"file:{fp}"),
                **({"only_the_beginning": _CUT_NOTE} if is_cut else {}),
            }, t

        return {"error": f"Unknown file agent tool: {name}"}, None

    def read_one(self, file: str, *, newest: bool = False, media_kind: Optional[str] = None) -> Dict[str, Any]:
        """Finds one file by path, name or topic and reads it. `newest` takes the latest file that fits."""
        full = _FULL_PATH.match(file.strip())
        others: List[str] = []
        if full:
            path = unquote(full.group(1)).replace("/", "\\") if file.strip().lower().startswith("file:") else full.group(1)
        else:
            found = self._newest_files(file, media_kind) if newest else []
            if not found:
                hits = self.search_indexed_files(FileHybridSearchRequest(
                    query=translate_bangla_file_terms(file).strip() or "*", query_embedding=self.embed_query_768d(file),
                    media_kind=media_kind, limit=5,
                ))
                found = [m.file.file_path for m in hits.results] if hits else []
            if not found:
                return {"ok": False, "error": f"No file matching '{file}' is in the file index."}
            path, others = found[0], found[1:5]
        out, _ = self._run_brain_tool("read_file_content", {"file_path": path})
        if "content" not in out:
            return {"ok": False, "file_path": path, "error": out.get("error") or "The file could not be read.", "other_matches": others}
        return {"ok": True, **out, "file_url": _format_file_url(path), "other_matches": others}

    def _newest_files(self, query: str, media_kind: Optional[str]) -> List[str]:
        try:
            with httpx.Client(verify=shared_ssl_context(), base_url=self._automation_url, timeout=5.0) as client:
                answer = client.get(
                    "/api/v1/files/index/browse", params={"query": query, "media_kind": media_kind or "all", "limit": 5}
                )
                return [str(f["file_path"]) for f in answer.json().get("items", [])] if answer.status_code == 200 else []
        except (httpx.HTTPError, ValueError, KeyError):
            return []

    def _run_llm_brain_loop(
        self,
        *,
        prompt: str,
        query: str,
        folder_hint: Optional[str],
        drive_letter: Optional[str],
        file_type: Optional[str],
        media_kind: Optional[str],
        date_hint: Optional[str],
        correlation_id: str,
    ) -> Optional[Dict[str, Any]]:
        if self._tool_step_fn is None and (not settings.GEMINI_API_KEY or settings.ONLINE_LLM_PROVIDER == "none"):
            return None

        hints = {
            "user_prompt": prompt,
            "query": query or prompt,
            "folder_hint": folder_hint,
            "drive_letter": drive_letter or normalize_drive_letter(f"{prompt} {query}"),
            "file_type": file_type,
            "media_kind": media_kind,
            "date_hint": date_hint,
            "normalized_episode": extract_episode_code(f"{prompt} {query}"),
        }
        sys_prompt = f"{_FILE_BRAIN_SYSTEM_PROMPT}\nCurrent Local Date & Time: {format_local_datetime_context()}."
        contents: List[Dict[str, Any]] = [
            {
                "role": "user",
                "parts": [
                    {
                        "text": (
                            f"Find and verify what the user needs:\n{json.dumps(hints, ensure_ascii=False)}\n"
                            "Decide your tool calls step by step. Before calling tools, briefly state what you're checking."
                        )
                    }
                ],
            }
        ]

        last_task: Optional[TaskResponse] = None
        steps = 0
        while steps < self.MAX_BRAIN_STEPS:
            check_stopped()
            steps += 1
            if self._tool_step_fn is not None:
                step_res = self._tool_step_fn(system_prompt=sys_prompt, contents=contents, tools=_FILE_BRAIN_TOOLS)
            else:
                step_res = llm_extractor.run_tool_step(
                    system_prompt=sys_prompt,
                    contents=contents,
                    tools=_FILE_BRAIN_TOOLS,
                    temperature=0.15,
                    max_output_tokens=750,
                    timeout=12.0,
                )
            if not step_res:
                return None

            calls = step_res.get("tool_calls") or []
            step_txt = str(step_res.get("text") or "").strip()
            if step_res.get("content"):
                contents.append(step_res["content"])
            if not calls:
                if step_txt:
                    agent_orchestrator.log_trace(
                        AgentRole.FILE_AGENT.value,
                        "thought",
                        f"Step {steps}: Final answer ready",
                        step_txt[:300],
                        correlation_id=correlation_id,
                    )
                    return {
                        "message": step_txt,
                        "task": last_task,
                        "steps_used": steps,
                        "source": "file_agent_brain",
                    }
                break

            agent_orchestrator.log_trace(
                AgentRole.FILE_AGENT.value,
                "thought",
                f"Step {steps}: Planning {len(calls)} tool call(s)",
                step_txt or f"Checking via: {', '.join(str(c.get('name')) for c in calls)}",
                correlation_id=correlation_id,
            )

            fn_parts: List[Dict[str, Any]] = []
            for call in calls[:5]:
                check_stopped()
                cname = str(call.get("name") or "")
                cargs = call.get("args") or {}
                agent_orchestrator.mark_worker_started(
                    AgentRole.FILE_AGENT.value,
                    task_id=correlation_id,
                    task_title=f"Brain: {cname}",
                )
                agent_orchestrator.log_trace(
                    AgentRole.FILE_AGENT.value,
                    "tool_call",
                    f"Calling {cname}",
                    json.dumps(cargs, ensure_ascii=False, default=str)[:280],
                    correlation_id=correlation_id,
                )
                out, maybe_task = self._run_brain_tool(cname, cargs)
                if maybe_task is not None:
                    last_task = maybe_task
                agent_orchestrator.log_trace(
                    AgentRole.FILE_AGENT.value,
                    "tool_result",
                    f"Result from {cname}",
                    json.dumps(out, ensure_ascii=False, default=str)[:320],
                    correlation_id=correlation_id,
                )
                fn_parts.append({
                    "functionResponse": {
                        "name": cname,
                        "response": {"result": json.loads(json.dumps(out, default=str))},
                    }
                })
            contents.append({"role": "user", "parts": fn_parts})
        return None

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
        caller_role: Optional[str] = None,
        correlation_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Primary entry point for File Agent reasoning:
          1. Marks FILE_AGENT working under a `brain_file_*` task id so the UI shows live progress & thoughts.
          2. Runs the Gemini ReAct brain loop (the model decides every tool call).
          3. Falls back cleanly to deterministic multi-step resolution if Gemini is offline/unavailable.
          4. Sends a structured report back to `caller_role` (e.g. `supervisor`) on the inter-agent bus.
        """
        job_id = correlation_id or f"brain_file_{uuid4().hex[:8]}"
        if not job_id.startswith("brain_"):
            job_id = f"brain_{job_id}"
        agent_orchestrator.mark_worker_started(
            AgentRole.FILE_AGENT.value,
            task_id=job_id,
            task_title=f"Thinking: {(query or prompt)[:48]}",
        )
        agent_orchestrator.log_trace(
            AgentRole.FILE_AGENT.value,
            "thought",
            "Analyzing file request",
            prompt[:300],
            correlation_id=job_id,
        )
        try:
            brain_out = self._run_llm_brain_loop(
                prompt=prompt,
                query=query,
                folder_hint=folder_hint,
                drive_letter=drive_letter,
                file_type=file_type,
                media_kind=media_kind,
                date_hint=date_hint,
                correlation_id=job_id,
            )
            final_res = brain_out if brain_out is not None else self._deterministic_resolve_file_query(
                prompt=prompt,
                query=query,
                folder_hint=folder_hint,
                drive_letter=drive_letter,
                file_type=file_type,
                media_kind=media_kind,
                date_hint=date_hint,
                limit=limit,
            )
            summary_txt = str(final_res.get("message") or "")[:300]
            agent_orchestrator.mark_worker_finished(
                AgentRole.FILE_AGENT.value,
                summary=summary_txt[:160],
            )
            if caller_role:
                agent_orchestrator.send_agent_message(
                    AgentRole.FILE_AGENT.value,
                    caller_role,
                    summary_txt,
                    kind="report",
                    correlation_id=correlation_id or job_id,
                )
            return final_res
        except JobStopped:
            agent_orchestrator.mark_worker_finished(AgentRole.FILE_AGENT.value, summary=STOPPED_MESSAGE, failed=True)
            raise
        except Exception as e:
            agent_orchestrator.mark_worker_finished(
                AgentRole.FILE_AGENT.value,
                summary=str(e),
                failed=True,
            )
            if caller_role:
                agent_orchestrator.send_agent_message(
                    AgentRole.FILE_AGENT.value,
                    caller_role,
                    f"Failed: {e}",
                    kind="report",
                    correlation_id=correlation_id or job_id,
                )
            raise

    def _deterministic_resolve_file_query(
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
        Offline fallback executor (`max_steps = 4`):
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
            from pathlib import Path

            recency_query = any(
                tok in (f"{prompt} {query}").lower()
                for tok in ("yesterday", "গতকাল", "today", "আজকে", "recent", "latest", "last", "newest", "নতুন", "সাম্প্রতিক")
            )
            user_home = Path.home()
            fallback_roots = [
                str(user_home / "Downloads"),
                str(user_home / "Desktop"),
                str(user_home / "Documents"),
                r"D:\Media",
                r"D:\\",
                r"E:\\",
                r"F:\\",
            ]
            # Normalize double slashes on drive roots
            fallback_roots = [r.replace("\\\\", "\\") for r in fallback_roots]
            ext_pat = f"*.{file_type.lstrip('.')}" if file_type else (
                "*.mp4,*.mkv,*.mov,*.avi" if media_kind == "video" else (
                    "*.pdf,*.docx,*.xlsx,*.txt" if media_kind == "document" else "*"
                )
            )
            collected_files: List[Dict[str, Any]] = []
            last_live_task = None
            for root_dir in fallback_roots:
                if steps_used >= self.MAX_STEPS + 2:
                    break
                steps_used += 1
                live_action = "search_files" if (ext_pat != "*" or q_tokens) else "list_directory"
                live_payload: Dict[str, Any] = {"directory_path": root_dir}
                if live_action == "search_files":
                    live_payload["pattern"] = ext_pat
                    live_payload["recursive"] = True
                t_res = self._run_windows_file_task(
                    live_action,
                    live_payload,
                    timeout_seconds=7.0,
                )
                if not t_res or t_res.status != TaskStatus.COMPLETED:
                    continue
                last_live_task = t_res
                root_files = (t_res.result_data or {}).get("files", []) or []
                for f in root_files:
                    fname_low = str(f.get("name") or f.get("path") or "").lower()
                    if q_tokens and ext_pat == "*" and not any(tok in fname_low for tok in q_tokens):
                        continue
                    collected_files.append(f)
                if collected_files and (not recency_query or len(collected_files) >= 12):
                    break

            if collected_files:
                if recency_query:
                    def _mtime_key(item: Dict[str, Any]) -> str:
                        return str(item.get("modified_at") or item.get("mtime") or item.get("mtime_utc") or "")
                    collected_files.sort(key=_mtime_key, reverse=True)
                return {
                    "message": self.format_live_files(
                        collected_files[:20],
                        folder="Downloads / Desktop / Documents / Drives",
                        query_tokens=q_tokens,
                        episode_code=episode_code,
                    ),
                    "task": last_live_task,
                    "steps_used": steps_used,
                    "source": "live_disk_fallback",
                }

            return {
                "message": (
                    f"I checked both the cold index ({idx_resp.total_indexed_files if idx_resp else 0} files indexed) "
                    f"and live folders (Downloads, Desktop, Documents, D:\\Media, D:\\, E:\\, F:\\) "
                    f"for \"{query or prompt}\", but didn't find a matching file."
                ),
                "task": last_live_task,
                "steps_used": steps_used,
                "source": "live_disk_not_found",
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


class FileAgent(
    __import__("decision_router.agents.base_agent", fromlist=["BaseSpecialistAgent"]).BaseSpecialistAgent
):
    """Independent MCP-scoped specialist agent targeting `/mcp/filesystem`."""

    role = AgentRole.FILE_AGENT.value
    label = "File & Workspace Agent"
    allowed_namespaces = {"filesystem"}
    system_prompt = (
        "You are FileAgent. You search indexed & live files across C/D/E/F drives, list directories, "
        "read previews (marked untrusted), open files, copy/move files, create folders, organize "
        "directories, and undo actions strictly via `/mcp/filesystem`. Search with a few English keywords, never a whole "
        "sentence. To check whether documents contain something, call `find_info_in_files`. Never claim files are copied "
        "or found unless the MCP tool returned ok=True."
    )

    def _fallback_plan(
        self,
        goal: str,
        tools: List[Any],
        *,
        correlation_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        low = goal.lower()
        if "undo" in low:
            return {
                "thought": "Reverting last reversible file action via MCP filesystem",
                "action": "call_tool",
                "namespace": "filesystem",
                "tool": "undo_last",
                "arguments": {},
            }
        keywords = extract_search_keywords(goal)
        if not keywords:
            return {
                "thought": "The request does not name anything to search for",
                "action": "final",
                "answer": "Which file should I look for? Please give me a name or a topic.",
            }
        return {
            "thought": f"Searching indexed files via MCP filesystem for '{' '.join(keywords)}'",
            "action": "call_tool",
            "namespace": "filesystem",
            "tool": "search_indexed_files",
            "arguments": {"query": " ".join(keywords), "limit": 12},
        }
