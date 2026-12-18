from datetime import datetime, timedelta, timezone
import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from contracts.router.models import IntentType, RouteDecision, RouteRequest
from decision_router.classifiers.base import BaseClassifier

# Standard user folders
USER_HOME = Path.home()
KNOWN_FOLDERS = {
    "downloads": str(USER_HOME / "Downloads"),
    "download": str(USER_HOME / "Downloads"),
    "documents": str(USER_HOME / "Documents"),
    "document": str(USER_HOME / "Documents"),
    "desktop": str(USER_HOME / "Desktop"),
}


KNOWN_EXTENSIONS: Dict[str, str] = {
    "pdf": "*.pdf",
    "doc": "*.doc", "docx": "*.docx", "word": "*.doc*",
    "xls": "*.xls", "xlsx": "*.xlsx", "excel": "*.xls*", "csv": "*.csv",
    "ppt": "*.ppt", "pptx": "*.pptx", "presentation": "*.ppt*", "powerpoint": "*.ppt*",
    "txt": "*.txt", "text": "*.txt",
    "png": "*.png", "jpg": "*.jpg", "jpeg": "*.jpeg", "gif": "*.gif", "webp": "*.webp",
    "image": "*.png,*.jpg,*.jpeg,*.webp", "images": "*.png,*.jpg,*.jpeg,*.webp",
    "photo": "*.png,*.jpg,*.jpeg", "photos": "*.png,*.jpg,*.jpeg",
    "picture": "*.png,*.jpg,*.jpeg", "pictures": "*.png,*.jpg,*.jpeg",
    "video": "*.mp4,*.mkv,*.mov", "videos": "*.mp4,*.mkv,*.mov",
    "audio": "*.mp3,*.wav,*.flac", "music": "*.mp3,*.wav,*.flac", "song": "*.mp3,*.wav,*.flac", "songs": "*.mp3,*.wav,*.flac",
    "zip": "*.zip", "rar": "*.rar", "7z": "*.7z", "archive": "*.zip,*.rar,*.7z",
    "py": "*.py", "python": "*.py", "js": "*.js", "json": "*.json",
}


class SystemOneClassifier(BaseClassifier):
    """
    Sub-millisecond System One non-autoregressive decision model.
    Classifies intent and extracts high-confidence parameters without LLM overhead.
    """

    FILE_ORGANIZE_PATTERNS = [
        re.compile(r"\b(organize|sort|clean|cleanup|group)\b", re.IGNORECASE),
    ]
    FILE_SEARCH_PATTERNS = [
        re.compile(r"\b(search|find|locate|look for|where is|is there|do we have|do i have|check for|show me|show|get|display|view|see)\b", re.IGNORECASE),
        re.compile(r"\b(all|any)\s+(pdf|doc|docx|image|photo|video|sheet|document|file|txt|csv|resume|invoice)s?\b", re.IGNORECASE),
        re.compile(r"\b(present\s+any|any\s+\w+\s+(file|pdf|doc|document|image|photo|resume|sheet|receipt|invoice))\b", re.IGNORECASE),
        re.compile(r"\b(is\s+there\s+present)\b", re.IGNORECASE),
    ]
    FILE_MOVE_PATTERNS = [
        re.compile(r"\b(move|transfer|relocate|shift)\b", re.IGNORECASE),
    ]
    FILE_LIST_PATTERNS = [
        re.compile(r"\b(list|show files|view files|what is inside)\b", re.IGNORECASE),
    ]
    REMINDER_PATTERNS = [
        re.compile(
            r"\b(remind me|schedule(?:\s+a)?\s+reminder|set(?:\s+a)?\s+reminder|create(?:\s+a)?\s+reminder|add(?:\s+a)?\s+reminder|new reminder|reminder to|alert me|notify me at)\b",
            re.IGNORECASE,
        ),
    ]
    WEB_PATTERNS = [
        re.compile(
            r"\b(search the web|web research|research\s+(?:about|on|for)|search online|check online|google|scrape|look up online|look up\s+\w+|find on the internet)\b",
            re.IGNORECASE,
        ),
        re.compile(r"^research\s+", re.IGNORECASE),
    ]

    def classify(self, request: RouteRequest) -> RouteDecision:
        start_time = time.perf_counter()
        text = request.prompt.strip()

        # 0. Fast-path conversational greetings, identity, and pleasantries (<0.01ms, 0 tokens)
        prompt_lower = text.lower()
        if (
            re.match(r"^(hi|hello|hey|greetings|howdy|good\s+(morning|afternoon|evening))[!.,? ]*$", prompt_lower)
            or any(q == prompt_lower.rstrip("?!., ") for q in ["who are you", "what can you do", "help", "capabilities", "what are you", "how are you", "thank you", "thanks", "thanks a lot", "great job", "awesome"])
        ):
            latency = (time.perf_counter() - start_time) * 1000
            return RouteDecision(
                intent=IntentType.GENERAL_QUERY,
                confidence=1.0,
                target_service="llm-chat",
                requires_deep_reasoning=False,
                structured_action="chat_completion",
                structured_payload={"prompt": text},
                latency_ms=round(latency, 2),
            )

        # 1. Check Reminder intent
        if self._matches(text, self.REMINDER_PATTERNS):
            latency = (time.perf_counter() - start_time) * 1000
            payload = self._extract_reminder_payload(text)
            return RouteDecision(
                intent=IntentType.REMINDER,
                confidence=0.92,
                target_service="automation-service",
                requires_deep_reasoning=False,
                structured_action="create_reminder",
                structured_payload=payload,
                latency_ms=round(latency, 2),
            )

        # 2. Check Web Research intent
        if self._matches(text, self.WEB_PATTERNS):
            latency = (time.perf_counter() - start_time) * 1000
            return RouteDecision(
                intent=IntentType.WEB_RESEARCH,
                confidence=0.88,
                target_service="web-research",
                requires_deep_reasoning=True,
                structured_action="search_web",
                structured_payload={"query": text},
                latency_ms=round(latency, 2),
            )

        # 3. Check File Management intents
        file_decision = self._classify_file_action(text, history=request.history)
        if file_decision:
            action, payload, confidence = file_decision
            latency = (time.perf_counter() - start_time) * 1000
            return RouteDecision(
                intent=IntentType.FILE_MANAGEMENT,
                confidence=confidence,
                target_service="windows-agent",
                requires_deep_reasoning=False,
                structured_action=action,
                structured_payload=payload,
                latency_ms=round(latency, 2),
            )

        # 4. Check Desktop Automation intents
        desktop_decision = self._classify_desktop_action(text)
        if desktop_decision:
            action, payload, confidence = desktop_decision
            latency = (time.perf_counter() - start_time) * 1000
            return RouteDecision(
                intent=IntentType.DESKTOP_AUTOMATION,
                confidence=confidence,
                target_service="windows-agent",
                requires_deep_reasoning=False,
                structured_action=action,
                structured_payload=payload,
                latency_ms=round(latency, 2),
            )

        # 5. Default: General query requiring LLM conversation
        latency = (time.perf_counter() - start_time) * 1000
        return RouteDecision(
            intent=IntentType.GENERAL_QUERY,
            confidence=0.70,
            target_service="llm-chat",
            requires_deep_reasoning=True,
            structured_action="chat_completion",
            structured_payload={"prompt": text},
            latency_ms=round(latency, 2),
        )

    def _matches(self, text: str, patterns: list) -> bool:
        return any(p.search(text) for p in patterns)

    def _extract_folder_from_history(self, history: Optional[List[Dict[str, Any]]]) -> Optional[str]:
        if not history:
            return None
        for turn in reversed(history[-4:]):
            t = turn.get("text", "")
            m = re.search(r'\b([a-zA-Z]:[\\/][a-zA-Z0-9_\-\. \\/]+)', t)
            if m:
                cand = m.group(1).strip().rstrip(":*?").strip()
                p = Path(cand)
                if p.is_dir():
                    return str(p.resolve())
                if p.parent.is_dir():
                    return str(p.parent.resolve())
            for name, path in KNOWN_FOLDERS.items():
                if re.search(rf"\b{name}\b", t, re.IGNORECASE):
                    return path
        return None

    def _classify_file_action(self, text: str, history: Optional[List[Dict[str, Any]]] = None) -> Optional[Tuple[str, Dict[str, Any], float]]:
        # Detect target folder
        detected_folder = None

        # Check for explicit paths in quotes or standard path formats
        path_match = re.search(r'["\']([a-zA-Z]:[\\/][^"\']+)["\']', text) or re.search(r'["\'](/[^"\']+)["\']', text)
        if not path_match:
            path_match = re.search(r'\b([a-zA-Z]:[\\/][^\s"\']+)', text)

        if path_match:
            detected_folder = path_match.group(1).strip()
        else:
            for name, path in KNOWN_FOLDERS.items():
                if re.search(rf"\b{name}\b", text, re.IGNORECASE):
                    detected_folder = path
                    break

        # Check contextual reference: "this folder", "current folder", "here"
        if not detected_folder and re.search(r"\b(this|current|here)\b", text, re.IGNORECASE) and history:
            detected_folder = self._extract_folder_from_history(history)

        # Fallback to Downloads if folder isn't explicitly mentioned but "folder" is
        if not detected_folder and "folder" in text.lower():
            detected_folder = KNOWN_FOLDERS["downloads"]

        # Organize folder
        if self._matches(text, self.FILE_ORGANIZE_PATTERNS):
            target = detected_folder or KNOWN_FOLDERS["downloads"]
            dry_run = "preview" in text.lower() or "dry run" in text.lower() or "what would" in text.lower()
            return (
                "organize_folder",
                {
                    "directory_path": target,
                    "strategy": "by_extension",
                    "dry_run": dry_run,
                },
                0.95,
            )

        # Move file
        if self._matches(text, self.FILE_MOVE_PATTERNS):
            return (
                "move_file",
                {"raw_instruction": text},
                0.85,
            )

        # Check for explicit file extension or category
        pattern_ext = None
        for ext_key, glob_pat in KNOWN_EXTENSIONS.items():
            if re.search(rf"\b{ext_key}s?\b", text, re.IGNORECASE):
                pattern_ext = glob_pat
                break

        if not pattern_ext:
            ext_match = re.search(r"\b(\.?[a-zA-Z0-9]+)\s+files?\b", text, re.IGNORECASE)
            pattern_ext = f"*.{ext_match.group(1).lstrip('.').lower()}" if ext_match else None

        # Search files
        if self._matches(text, self.FILE_SEARCH_PATTERNS) or pattern_ext:
            clean_text = text
            if pattern_ext:
                for ext_key in KNOWN_EXTENSIONS.keys():
                    clean_text = re.sub(rf"\b{ext_key}s?\b", "", clean_text, flags=re.IGNORECASE)

            # Extract specific subject keywords (e.g. "resume", "invoice", "taxes", "report")
            clean_subject = re.sub(
                r"\b(is|are|there|present|any|do|we|i|you|have|search|find|locate|look|for|where|check|show|me|get|list|give|tell|what|display|view|see|all|the|in|inside|from|on|of|this|that|these|current|here|folder|directory|files?|download|downloads|documents?|desktop|pictures?|images?)\b",
                "",
                clean_text,
                flags=re.IGNORECASE,
            ).strip()
            clean_subject = re.sub(r"[?!.,;:]", "", clean_subject).strip()

            if clean_subject and pattern_ext:
                raw_ext = pattern_ext.lstrip("*").lstrip(".").lower()
                if clean_subject.lower() in raw_ext or raw_ext in clean_subject.lower():
                    pattern = pattern_ext
                else:
                    pattern = f"*{clean_subject}*{pattern_ext.replace('*', '')}"
            elif clean_subject:
                pattern = f"*{clean_subject}*"
            elif pattern_ext:
                pattern = pattern_ext
            else:
                pattern = "*"

            target = detected_folder or KNOWN_FOLDERS["downloads"]
            return (
                "search_files",
                {
                    "directory_path": target,
                    "pattern": pattern,
                    "recursive": True,
                },
                0.92,
            )

        # List directory
        if self._matches(text, self.FILE_LIST_PATTERNS) or (detected_folder and "what" in text.lower()):
            target = detected_folder or KNOWN_FOLDERS["downloads"]
            return (
                "list_directory",
                {
                    "directory_path": target,
                    "recursive": False,
                },
                0.88,
            )

        return None

    def _extract_reminder_payload(self, text: str) -> Dict[str, Any]:
        clean_text = text
        for prefix in [
            "remind me to",
            "remind me",
            "schedule a reminder to",
            "schedule a reminder",
            "schedule reminder to",
            "schedule reminder",
            "set a reminder to",
            "set a reminder",
            "set reminder to",
            "set reminder",
            "create a reminder to",
            "create reminder to",
            "add a reminder to",
            "add reminder to",
            "alert me to",
            "alert me",
            "notify me to",
            "notify me at",
        ]:
            if clean_text.lower().startswith(prefix):
                clean_text = clean_text[len(prefix):].strip()
                break

        # Check relative time: "in 10 minutes", "in 1 hour", "in 30s"
        rel_match = re.search(
            r"\bin\s+(\d+)\s*(s|sec|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?)\b",
            text,
            re.IGNORECASE,
        )
        delta_seconds = 3600  # Default 1 hour if not specified
        if rel_match:
            val = int(rel_match.group(1))
            unit = rel_match.group(2).lower()
            if unit.startswith("s"):
                delta_seconds = val
            elif unit.startswith("m"):
                delta_seconds = val * 60
            elif unit.startswith("h"):
                delta_seconds = val * 3600
            elif unit.startswith("d"):
                delta_seconds = val * 86400

            # Strip the relative duration part from clean title
            clean_text = re.sub(
                r"\bin\s+\d+\s*(s|sec|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?)\b",
                "",
                clean_text,
                flags=re.IGNORECASE,
            ).strip()

        if clean_text.lower().startswith("to "):
            clean_text = clean_text[3:].strip()

        title = clean_text.capitalize() if clean_text else "Reminder"
        trigger_at = datetime.now(timezone.utc) + timedelta(seconds=delta_seconds)

        return {
            "title": title,
            "trigger_at": trigger_at.isoformat(),
            "original_prompt": text,
        }

    _APP_ALIAS_MAP = {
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
        "browser": "edge",
        "terminal": "terminal",
        "windows terminal": "terminal",
        "powershell": "terminal",
        "cmd": "terminal",
        "command prompt": "terminal",
    }

    def _classify_desktop_action(self, text: str) -> Optional[Tuple[str, Dict[str, Any], float]]:
        app_pattern = r"(?:vs code|vscode|file explorer|explorer|task manager|taskmgr|windows terminal|command prompt|powershell|terminal|notepad|calculator|calc|code|edge|browser|cmd)"
        # 1. App launch check (before telemetry so "open windows terminal" matches terminal, not "open windows")
        m_launch = re.search(rf"\b(?:open|launch|start)\s+(?:the\s+)?({app_pattern})\b", text, re.IGNORECASE)
        if m_launch:
            app_raw = self._APP_ALIAS_MAP.get(m_launch.group(1).lower(), m_launch.group(1).lower())
            return "app_launch", {"action": "app_launch", "app_name": app_raw}, 0.96

        # 2. App close check
        m_close = re.search(rf"\b(?:close|terminate|kill)\s+(?:the\s+)?({app_pattern})\b", text, re.IGNORECASE)
        if m_close:
            app_raw = self._APP_ALIAS_MAP.get(m_close.group(1).lower(), m_close.group(1).lower())
            return "app_close", {"action": "app_close", "target": app_raw, "force": False, "require_approval": True}, 0.96

        # 3. Telemetry check
        if re.search(
            r"\b(system status|system health|system info|telemetry|workstation status|battery|cpu|cpu usage|ram|ram usage|how much memory|what windows are open|open windows)\b",
            text,
            re.IGNORECASE,
        ):
            return "system_telemetry", {"action": "system_telemetry"}, 0.95

        return None


system_one_classifier = SystemOneClassifier()

