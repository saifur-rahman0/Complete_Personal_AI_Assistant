from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import time
from typing import Any, Dict, Optional, Tuple
import unicodedata

from contracts.router.models import IntentType, RouteDecision, RouteRequest
from decision_router.classifiers.base import BaseClassifier

USER_HOME = Path.home()
KNOWN_FOLDERS: Dict[str, str] = {
    "downloads": str(USER_HOME / "Downloads"),
    "download": str(USER_HOME / "Downloads"),
    "documents": str(USER_HOME / "Documents"),
    "document": str(USER_HOME / "Documents"),
    "desktop": str(USER_HOME / "Desktop"),
}

KNOWN_EXTENSIONS: Dict[str, str] = {
    "pdf": "*.pdf",
    "doc": "*.doc",
    "docx": "*.docx",
    "txt": "*.txt",
    "csv": "*.csv",
    "xlsx": "*.xlsx",
    "png": "*.png",
    "jpg": "*.jpg",
    "jpeg": "*.jpeg",
    "zip": "*.zip",
    "video": "*.mp4,*.mkv,*.mov",
    "videos": "*.mp4,*.mkv,*.mov",
    "image": "*.png,*.jpg,*.jpeg,*.webp",
    "images": "*.png,*.jpg,*.jpeg,*.webp",
}

_APP_ALIAS_MAP: Dict[str, str] = {
    "notepad": "notepad",
    "calculator": "calculator",
    "calc": "calc",
    "code": "code",
    "vscode": "vscode",
    "vs code": "vscode",
    "explorer": "explorer",
    "file explorer": "explorer",
    "taskmgr": "taskmgr",
    "task manager": "taskmgr",
    "edge": "edge",
    "chrome": "chrome",
    "google chrome": "chrome",
    "browser": "chrome",
    "terminal": "terminal",
    "windows terminal": "terminal",
    "powershell": "terminal",
    "cmd": "command prompt",
    "command prompt": "command prompt",
}


def _extract_target_folder(text: str) -> Tuple[Optional[str], str]:
    """
    Returns the folder the user named (explicit path first, then a known folder such as Downloads)
    and the command text without the path, so words inside a path are not read as instructions.
    """
    m_path = re.search(r"[\"'“]([A-Za-z]:[\\/][^\"'”]*)[\"'”]", text)
    if m_path is None:
        # Unquoted paths may contain spaces, so take the rest of the sentence rather than cut the name short
        m_path = re.search(r"\b([A-Za-z]:[\\/].*?)(?:\s+(?:folder|please))*[\s.?!]*$", text, re.IGNORECASE)
    if m_path:
        return m_path.group(1).strip(), text[: m_path.start()] + text[m_path.end():]
    for name, path in KNOWN_FOLDERS.items():
        if re.search(rf"\b{name}\b", text, re.IGNORECASE):
            return path, text
    return None, text


_DAY = r"(?:today|tonight|tomorrow)"
_CLOCK_WORDS = re.compile(
    rf"\b(?:{_DAY}\s*,?\s*)?(?:(?:at|around|by|for)\s+)?\d{{1,2}}(?::\d{{2}})?\s*(?:am|pm)\b(?:\s*,?\s*{_DAY}\b)?|\b{_DAY}\b", re.IGNORECASE
)
_OTHER_DAY = re.compile(
    r"\b(?:(?:mon|tues|wednes|thurs|fri|satur|sun)day|day after|next|(?:in|after) \d+ (?:days?|weeks?)|\d{1,2}(?:st|nd|rd|th)"
    r"|(?:january|february|march|april|may|june|july|august|september|october|november|december)\s+\d|\d{1,2}\s+(?:january|february|march|april|may|june|july|august|september|october|november|december))\b",
    re.IGNORECASE,
)


class SystemOneClassifier(BaseClassifier):
    """
    Minimal zero-token fast-path for instant UI quick-tools, greetings, local clock,
    and simple English deterministic commands. Everything natural (Bangla, Banglish,
    complex English, multi-step) routes to Gemini Native Tool Calling.
    """

    _GREETING_RE = re.compile(r"^(hi|hello|hey|greetings|howdy|good\s+(morning|afternoon|evening))[!.,? ]*$", re.IGNORECASE)
    _EXACT_CHAT_PHRASES = {
        "who are you", "what can you do", "help", "capabilities",
        "what are you", "how are you", "thank you", "thanks",
        "thanks a lot", "great job", "awesome",
    }
    _TIME_QUERY_RE = re.compile(
        r"\b(what time is it|current time|time now|what day is today|today'?s date|koyta baje|ekhon koyta baje)\b"
        r"|(এখন\s*ক(?:য়|য়)টা\s*বাজে|ক(?:য়|য়)টা\s*বাজে|সম(?:য়|য়)\s*কত|আজকে\s*কত\s*তারিখ|আজ\s*কি\s*বার)",
        re.IGNORECASE,
    )
    _WEB_RE = re.compile(
        r"^(?:search\s+the\s+web|web\s+research|research\s+(?:about|on|for)?|search\s+online|google)\b",
        re.IGNORECASE,
    )
    _SIMPLE_REMINDER_RE = re.compile(
        r"^(?:remind me|schedule(?:\s+a)?\s+reminder|set(?:\s+a)?\s+reminder|create(?:\s+a)?\s+reminder)\b",
        re.IGNORECASE,
    )

    def classify(self, request: RouteRequest) -> RouteDecision:
        start_time = time.perf_counter()
        text = unicodedata.normalize("NFC", request.prompt.strip())
        low = text.lower()

        def _done(
            intent: IntentType,
            confidence: float,
            target_service: str,
            action: Optional[str],
            payload: Optional[Dict[str, Any]] = None,
            deep: bool = False,
        ) -> RouteDecision:
            return RouteDecision(
                intent=intent,
                confidence=confidence,
                target_service=target_service,
                requires_deep_reasoning=deep,
                structured_action=action,
                structured_payload=payload or {},
                latency_ms=round((time.perf_counter() - start_time) * 1000, 2),
            )

        # 1. Exact greetings & identity (<0.05 ms, 0 tokens)
        if self._GREETING_RE.match(low) or low.rstrip("?!., ") in self._EXACT_CHAT_PHRASES:
            return _done(IntentType.GENERAL_QUERY, 1.0, "llm-chat", "chat_completion", {"prompt": text})

        # 2. Exact local clock query (<0.05 ms, 0 tokens)
        if self._TIME_QUERY_RE.search(text) and not self._SIMPLE_REMINDER_RE.search(text):
            return _done(IntentType.GENERAL_QUERY, 1.0, "llm-chat", "local_time_query", {"prompt": text})

        # 3. Quick-tool & simple deterministic English reminders
        if self._SIMPLE_REMINDER_RE.search(text):
            return _done(IntentType.REMINDER, 0.92, "automation-service", "create_reminder", self._extract_reminder_payload(text))

        # 4. Explicit web research prefix
        if self._WEB_RE.search(text):
            return _done(IntentType.WEB_RESEARCH, 0.88, "web-research", "search_web", {"query": text}, deep=True)

        # 5. Quick-tool desktop telemetry & app launch/close
        desktop_hit = self._match_quick_desktop(text)
        if desktop_hit:
            action, payload, conf = desktop_hit
            return _done(IntentType.DESKTOP_AUTOMATION, conf, "windows-agent", action, payload)

        # 6. Quick-tool file commands (Organize Downloads, Find PDFs, explicit move)
        file_hit = self._match_quick_file(text)
        if file_hit:
            action, payload, conf = file_hit
            return _done(IntentType.FILE_MANAGEMENT, conf, "windows-agent", action, payload)

        # 7. Everything else: delegate to Gemini Native Tool Calling
        return _done(IntentType.GENERAL_QUERY, 0.55, "llm-chat", "chat_completion", {"prompt": text}, deep=True)

    def _match_quick_desktop(self, text: str) -> Optional[Tuple[str, Dict[str, Any], float]]:
        app_pat = r"(?:vs code|vscode|file explorer|explorer|task manager|taskmgr|windows terminal|command prompt|powershell|terminal|notepad|calculator|calc|google chrome|chrome|code|edge|browser|cmd)"
        m_launch = re.search(rf"\b(?:open|launch|start)\s+(?:the\s+)?({app_pat})\b", text, re.IGNORECASE)
        if m_launch:
            app_raw = _APP_ALIAS_MAP.get(m_launch.group(1).lower(), m_launch.group(1).lower())
            return "app_launch", {"action": "app_launch", "app_name": app_raw}, 0.96

        m_close = re.search(rf"\b(?:close|terminate|kill)\s+(?:the\s+)?({app_pat})\b", text, re.IGNORECASE)
        if m_close:
            app_raw = _APP_ALIAS_MAP.get(m_close.group(1).lower(), m_close.group(1).lower())
            return "app_close", {"action": "app_close", "target": app_raw, "force": False, "require_approval": True}, 0.96

        if re.search(r"\b(system telemetry|system status|system health|battery level|cpu and ram|cpu usage|ram usage)\b", text, re.IGNORECASE):
            return "system_telemetry", {"action": "system_telemetry"}, 0.95
        return None

    def _match_quick_file(self, text: str) -> Optional[Tuple[str, Dict[str, Any], float]]:
        # Only fast-path unambiguous English quick-tool / single-clause commands;
        # compound or Bangla/Banglish commands flow to Gemini Tool Calling.
        if re.search(r"\b(and also|and then|copy|কপি|ফোল্ডার|ড্রাইভ)\b", text, re.IGNORECASE):
            return None

        folder, command = _extract_target_folder(text)
        if re.search(r"\b(organize|preview organizing|preview folder clean)\b", command, re.IGNORECASE):
            if folder is None:
                if not re.match(r"\s*preview\b", command, re.IGNORECASE):
                    return None  # Never guess which folder to reorganize
                folder = KNOWN_FOLDERS["downloads"]  # Quick-tool button; a preview moves nothing
            dry_run = any(k in command.lower() for k in ("preview", "dry run", "clean"))
            return ("organize_folder", {"directory_path": folder, "strategy": "by_extension", "dry_run": dry_run}, 0.95)

        if re.search(r"^move\s+.+\s+to\s+", text, re.IGNORECASE):
            return ("move_file", {"raw_instruction": text}, 0.85)

        m_find = re.search(
            r"^(?:find|search|show|list)\s+(?:all\s+)?(pdf|docx?|txt|csv|xlsx|png|jpg|zip|videos?|images?)s?\s*(?:files?)?(?:\s+in\s+(downloads?|documents?|desktop))?$",
            text.strip(),
            re.IGNORECASE,
        )
        if m_find:
            ext_key = m_find.group(1).lower()
            dir_key = (m_find.group(2) or "downloads").lower()
            pattern = KNOWN_EXTENSIONS.get(ext_key, f"*.{ext_key}")
            target = KNOWN_FOLDERS.get(dir_key, KNOWN_FOLDERS["downloads"])
            return ("search_files", {"directory_path": target, "pattern": pattern, "recursive": True}, 0.94)
        return None

    def _extract_reminder_payload(self, text: str) -> Dict[str, Any]:
        now_local = datetime.now().astimezone()
        clean_text = re.sub(
            r"^(?:remind me to|remind me|schedule a reminder to|schedule reminder to|schedule a reminder|schedule reminder|set a reminder to|set reminder to|set a reminder|create a reminder to|create reminder to)\b\s*",
            "",
            text,
            flags=re.IGNORECASE,
        ).strip()
        # What is said about the time is no part of the title, wherever it stands.
        clean_text = _CLOCK_WORDS.sub(" ", clean_text)
        clean_text = re.sub(r"^(?:for|at|around)\s+\d{1,2}(?::\d{2})?\s*(?=to\b)", "", clean_text.strip(), flags=re.IGNORECASE)
        clean_text = " ".join(re.sub(r"^(?:to|that)\s+", "", clean_text.strip(), flags=re.IGNORECASE).split()).strip(" ,.")

        trigger_local: Optional[datetime] = None
        parsed_explicit = False

        rel = re.search(r"\bin\s+(\d+)\s*(s|sec|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?)\b", text, re.IGNORECASE)
        if rel:
            val, unit = int(rel.group(1)), rel.group(2).lower()
            secs = val * (1 if unit.startswith("s") else 60 if unit.startswith("m") else 3600 if unit.startswith("h") else 86400)
            trigger_local = now_local + timedelta(seconds=secs)
            parsed_explicit = True
            clean_text = re.sub(r"\bin\s+\d+\s*\w+\b", "", clean_text, flags=re.IGNORECASE).strip()
            clean_text = re.sub(r"^(?:to|that)\s+", "", clean_text, flags=re.IGNORECASE)
        else:
            clk = re.search(r"\b(?:at\s+)?(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text, re.IGNORECASE)
            if clk:
                hr = int(clk.group(1))
                mn = int(clk.group(2) or 0)
                mer = clk.group(3).lower()
                if 1 <= hr <= 12 and 0 <= mn <= 59:
                    h24 = 0 if (mer == "am" and hr == 12) else (hr + 12 if (mer == "pm" and hr != 12) else hr)
                    cand = now_local.replace(hour=h24, minute=mn, second=0, microsecond=0)
                    is_tomorrow = re.search(r"\btomorrow\b", text, re.IGNORECASE) is not None
                    if is_tomorrow or cand <= now_local - timedelta(seconds=30):
                        cand += timedelta(days=1)
                    trigger_local = cand
                    parsed_explicit = _OTHER_DAY.search(text) is None  # "on Friday at 6 pm" is left to the model

        if trigger_local is None:
            trigger_local = now_local + timedelta(hours=1)

        title = clean_text.capitalize() if clean_text else "Reminder"
        return {
            "title": title,
            "trigger_at": trigger_local.astimezone(timezone.utc).isoformat(),
            "trigger_at_local": trigger_local.isoformat(),
            "parsed_time_explicit": parsed_explicit,
            "original_prompt": text,
        }


system_one_classifier = SystemOneClassifier()
