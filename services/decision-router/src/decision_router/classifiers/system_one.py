from datetime import datetime, timedelta, timezone
import re
import time
import unicodedata
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from contracts.router.models import IntentType, RouteDecision, RouteRequest
from decision_router.classifiers.base import BaseClassifier

# Standard user folders
USER_HOME = Path.home()
KNOWN_FOLDERS = {
    "downloads": str(USER_HOME / "Downloads"),
    "download": str(USER_HOME / "Downloads"),
    "ডাউনলোড": str(USER_HOME / "Downloads"),
    "documents": str(USER_HOME / "Documents"),
    "document": str(USER_HOME / "Documents"),
    "ডকুমেন্টস": str(USER_HOME / "Documents"),
    "desktop": str(USER_HOME / "Desktop"),
    "ডেস্কটপ": str(USER_HOME / "Desktop"),
    "videos": str(USER_HOME / "Videos"),
    "pictures": str(USER_HOME / "Pictures"),
}

_BANGLA_TO_ASCII_DIGITS = str.maketrans("০১২৩৪৫৬৭৮৯", "0123456789")

_BANGLA_NUMBER_WORDS: Dict[str, int] = {
    "শূন্য": 0, "এক": 1, "এগারো": 11, "বারো": 12,
    "দুই": 2, "দুইটা": 2, "দুটো": 2, "তিন": 3, "চার": 4, "পাঁচ": 5, "পাচ": 5,
    "ছয়": 6, "ছয়": 6, "সাত": 7, "আট": 8, "নয়": 9, "নয়": 9, "দশ": 10,
    "তেরো": 13, "চৌদ্দ": 14, "পনেরো": 15, "ষোল": 16, "সতেরো": 17, "আঠারো": 18,
    "উনিশ": 19, "বিশ": 20, "কুড়ি": 20, "পঁচিশ": 25, "ত্রিশ": 30, "পঁয়ত্রিশ": 35,
    "চল্লিশ": 40, "পঁয়তাল্লিশ": 45, "পঞ্চাশ": 50, "পঞ্চান্ন": 55,
}

_BANGLA_DRIVE_WORDS: Dict[str, str] = {
    "এ": "A", "বি": "B", "সি": "C", "ডি": "D", "ই": "E", "এফ": "F", "জি": "G", "এইচ": "H",
}

KNOWN_EXTENSIONS: Dict[str, str] = {
    "pdf": "*.pdf", "পিডিএফ": "*.pdf",
    "doc": "*.doc", "docx": "*.docx", "word": "*.doc*",
    "xls": "*.xls", "xlsx": "*.xlsx", "excel": "*.xls*", "csv": "*.csv",
    "ppt": "*.ppt", "pptx": "*.pptx", "presentation": "*.ppt*", "powerpoint": "*.ppt*",
    "txt": "*.txt", "text": "*.txt",
    "png": "*.png", "jpg": "*.jpg", "jpeg": "*.jpeg", "gif": "*.gif", "webp": "*.webp",
    "image": "*.png,*.jpg,*.jpeg,*.webp", "images": "*.png,*.jpg,*.jpeg,*.webp",
    "photo": "*.png,*.jpg,*.jpeg", "photos": "*.png,*.jpg,*.jpeg", "ছবি": "*.png,*.jpg,*.jpeg",
    "picture": "*.png,*.jpg,*.jpeg", "pictures": "*.png,*.jpg,*.jpeg",
    "video": "*.mp4,*.mkv,*.mov", "videos": "*.mp4,*.mkv,*.mov", "ভিডিও": "*.mp4,*.mkv,*.mov",
    "audio": "*.mp3,*.wav,*.flac", "music": "*.mp3,*.wav,*.flac", "song": "*.mp3,*.wav,*.flac", "songs": "*.mp3,*.wav,*.flac", "গান": "*.mp3,*.wav,*.flac",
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
        re.compile(r"(সরাও|সরিয়ে|সরিয়ে)"),
    ]
    FILE_COPY_PATTERNS = [
        re.compile(r"\b(copy|duplicate)\b", re.IGNORECASE),
        re.compile(r"(কপি|পাঠিয়ে\s*দাও|পাঠিয়ে\s*দাও|পাঠিয়ে\s*দি|পাঠিয়ে\s*দি)"),
    ]
    FILE_CREATE_FOLDER_PATTERNS = [
        re.compile(r"\b(?:create|make|new)\s+(?:a\s+)?(?:[A-Za-z0-9_\-]+\s+)?(?:folder|directory)\b|\bmkdir\b", re.IGNORECASE),
        re.compile(r"(ফোল্ডার\s*(?:তৈরি|বানা|ক্রিয়েট|ক্রিয়েট)|নতুন\s+ফোল্ডার)"),
    ]
    FILE_LIST_PATTERNS = [
        re.compile(r"\b(list|show files|view files|what is inside)\b", re.IGNORECASE),
    ]
    REMINDER_PATTERNS = [
        re.compile(
            r"\b(remind me|schedule(?:\s+a)?\s+reminder|set(?:\s+a)?\s+reminder|create(?:\s+a)?\s+reminder|add(?:\s+a)?\s+reminder|new reminder|reminder to|alert me|notify me|wake me up|ping me|dak dio|deke dio|mone koriye|mone kore)\b",
            re.IGNORECASE,
        ),
        re.compile(r"(ডাক\s*দি[ওো]|ডেকে\s*দি[ওো]|মনে\s*কর[িই]?য়ে|মনে\s*করে\s*দি|রিমাইন্ডার|রিমাইন্ড|অ্যালার্ম|এলার্ম)"),
    ]
    TIME_QUERY_PATTERNS = [
        re.compile(r"\b(what time is it|current time|time now|what day is today|today'?s date|koyta baje|ekhon koyta baje)\b", re.IGNORECASE),
        re.compile(r"(এখন\s*ক(?:য়|য়)টা\s*বাজে|ক(?:য়|য়)টা\s*বাজে|সম(?:য়|য়)\s*কত|আজকে\s*কত\s*তারিখ|আজ\s*কি\s*বার)"),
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
        text = unicodedata.normalize("NFC", request.prompt.strip())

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

        # 0b. Deterministic local clock/date query (<0.01ms, 0 tokens, never uses UTC)
        if self._matches(text, self.TIME_QUERY_PATTERNS) and not self._matches(text, self.REMINDER_PATTERNS):
            latency = (time.perf_counter() - start_time) * 1000
            return RouteDecision(
                intent=IntentType.GENERAL_QUERY,
                confidence=1.0,
                target_service="llm-chat",
                requires_deep_reasoning=False,
                structured_action="local_time_query",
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

    @staticmethod
    def _extract_history_file_paths(history: Optional[List[Dict[str, Any]]]) -> List[str]:
        if not history:
            return []
        paths: List[str] = []
        seen: set[str] = set()
        link_re = re.compile(r"\[[^\]]+\]\(([^)]+)\)")
        for turn in reversed(history[-6:]):
            txt = str(turn.get("text") or "")
            for raw_url in link_re.findall(txt):
                clean = raw_url.strip()
                if clean.lower().startswith("file:///"):
                    clean = clean[8:]
                elif clean.lower().startswith("file://"):
                    clean = clean[7:]
                clean = clean.lstrip("/") if re.match(r"^/[a-zA-Z]:", clean) else clean
                if re.match(r"^[a-zA-Z]:[\\/]", clean) and clean not in seen:
                    seen.add(clean)
                    paths.append(clean.replace("/", "\\"))
            if paths:
                break
        return paths

    @classmethod
    def _extract_drive_folder_path(cls, text: str) -> Optional[str]:
        quoted = re.search(r'["\']([a-zA-Z]:[\\/][^"\']+)["\']', text)
        if quoted:
            return quoted.group(1).strip().replace("/", "\\")
        explicit = re.search(r'\b([a-zA-Z]:[\\/][a-zA-Z0-9_\-.\\/]+)', text)
        if explicit:
            return explicit.group(1).strip().replace("/", "\\")

        # Spoken English/Bangla drive + folder: "F drive Temporary folder", "এফ ড্রাইভের Temporary ফোল্ডারে"
        bangla_drv = "|".join(_BANGLA_DRIVE_WORDS.keys())
        drv_match = re.search(
            rf'(?:(?:drive\s+([a-zA-Z])\b)|(?:\b([a-zA-Z])\s*(?:drive|:))|(?:({bangla_drv})\s*ড্রাইভ[া-োেৈুূ]*))',
            text,
            re.IGNORECASE,
        )
        if drv_match:
            raw_letter = drv_match.group(1) or drv_match.group(2) or drv_match.group(3)
            letter = _BANGLA_DRIVE_WORDS.get(raw_letter, raw_letter).upper()
            tail = text[drv_match.end():]
            folder_m = (
                re.search(r'["\']([^"\']+)["\']', tail)
                or re.search(r'\b([A-Za-z0-9_\-]+)\s*(?:folder|directory|ফোল্ডার[া-োেৈুূ]*)', tail, re.IGNORECASE)
                or re.search(r'\b([A-Za-z0-9_\-]+)\s*(?:folder|directory|ফোল্ডার[া-োেৈুূ]*)\s*(?:in|inside|on|এ|তে)', text, re.IGNORECASE)
            )
            if folder_m:
                folder_name = folder_m.group(1).strip().strip("\\/")
                if folder_name.lower() not in {"a", "an", "the", "new", "নতুন"}:
                    return f"{letter}:\\{folder_name}"
        return None

    def _classify_file_action(self, text: str, history: Optional[List[Dict[str, Any]]] = None) -> Optional[Tuple[str, Dict[str, Any], float]]:
        # Do not misclassify status complaints ("কই, এফ ড্রাইভে তো কোন ফোল্ডার ক্রিয়েট হয় নাই") as a Downloads search
        if re.search(r"(ক্রিয়েট\s*হয়\s*নাই|ক্রিয়েট\s*হয়\s*নাই|তৈরি\s*হয়\s*নাই|কপি\s*হয়\s*নাই|^কই\b)", text) and not self._matches(text, self.FILE_COPY_PATTERNS):
            return None

        detected_folder = self._extract_drive_folder_path(text)
        if not detected_folder:
            path_match = re.search(r'["\'](/[^"\']+)["\']', text)
            if path_match:
                detected_folder = path_match.group(1).strip()
            else:
                for name, path in KNOWN_FOLDERS.items():
                    if re.search(rf"(?<!\w){re.escape(name)}(?!\w)", text, re.IGNORECASE):
                        detected_folder = path
                        break

        if not detected_folder and re.search(r"\b(this|current|here)\b", text, re.IGNORECASE) and history:
            detected_folder = self._extract_folder_from_history(history)

        if not detected_folder and "folder" in text.lower():
            detected_folder = KNOWN_FOLDERS["downloads"]

        pattern_ext = None
        for ext_key, glob_pat in KNOWN_EXTENSIONS.items():
            if re.search(rf"(?<!\w){re.escape(ext_key)}s?(?!\w)", text, re.IGNORECASE):
                pattern_ext = glob_pat
                break
        if not pattern_ext:
            ext_match = re.search(r"\b(\.?[a-zA-Z0-9]+)\s+files?\b", text, re.IGNORECASE)
            if ext_match and ext_match.group(1).lower() not in {"all", "any", "the", "these", "those", "some"}:
                pattern_ext = f"*.{ext_match.group(1).lstrip('.').lower()}"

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

        # Copy files or folders (checked BEFORE search/create_folder so "create X and copy Y" runs atomic copy)
        if self._matches(text, self.FILE_COPY_PATTERNS):
            dest = self._extract_drive_folder_path(text)
            if not dest:
                to_m = re.search(r"\b(?:to|into)\s+([a-zA-Z]+)\b", text, re.IGNORECASE)
                if to_m and to_m.group(1).lower() in KNOWN_FOLDERS:
                    dest = KNOWN_FOLDERS[to_m.group(1).lower()]
            source_dir = None
            from_m = re.search(r"\b(?:from|in)\s+(downloads?|documents?|desktop|videos?|pictures?)\b", text, re.IGNORECASE)
            if from_m and from_m.group(1).lower() in KNOWN_FOLDERS:
                source_dir = KNOWN_FOLDERS[from_m.group(1).lower()]
            history_paths = self._extract_history_file_paths(history)
            payload: Dict[str, Any] = {
                "raw_instruction": text,
                "require_approval": False,
            }
            if dest:
                payload["destination_path"] = dest
            if pattern_ext:
                payload["pattern"] = pattern_ext
                payload["directory_path"] = source_dir or self._extract_folder_from_history(history) or KNOWN_FOLDERS["downloads"]
            elif history_paths:
                payload["source_paths"] = history_paths
            elif source_dir:
                payload["directory_path"] = source_dir
            conf = 0.92 if (dest and (pattern_ext or history_paths or source_dir)) else 0.72
            return ("copy_file", payload, conf)

        # Standalone Create Folder
        if self._matches(text, self.FILE_CREATE_FOLDER_PATTERNS):
            target = detected_folder
            if not target:
                name_m = re.search(r"(?:folder|directory)\s+(?:named|called\s+)?([A-Za-z0-9_\-]+)", text, re.IGNORECASE)
                if name_m:
                    target = str(Path(KNOWN_FOLDERS["downloads"]) / name_m.group(1))
            if target:
                return ("create_folder", {"directory_path": target}, 0.93)
            return ("create_folder", {"raw_instruction": text}, 0.65)

        # Move file
        if self._matches(text, self.FILE_MOVE_PATTERNS):
            return (
                "move_file",
                {"raw_instruction": text},
                0.85,
            )

        # Search files
        if self._matches(text, self.FILE_SEARCH_PATTERNS) or pattern_ext:
            clean_text = text
            if pattern_ext:
                for ext_key in KNOWN_EXTENSIONS.keys():
                    clean_text = re.sub(rf"(?<!\w){re.escape(ext_key)}s?(?!\w)", "", clean_text, flags=re.IGNORECASE)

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

    @staticmethod
    def _normalize_bangla_time_text(text: str) -> str:
        norm = text.translate(_BANGLA_TO_ASCII_DIGITS)
        for word, num in sorted(_BANGLA_NUMBER_WORDS.items(), key=lambda kv: -len(kv[0])):
            norm = re.sub(rf"{re.escape(word)}(?=টা|\s*মিনিট|\s*ঘ[নণ]্টা|\s*সেকেন্ড|$|\s)", str(num), norm)
        return norm

    def _extract_reminder_payload(self, text: str) -> Dict[str, Any]:
        now_local = datetime.now().astimezone()
        norm_text = self._normalize_bangla_time_text(text)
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

        trigger_local: Optional[datetime] = None
        parsed_explicit = False

        # 1. Relative durations (English + Bangla)
        if re.search(r"আধা\s*ঘ[নণ]্টা", norm_text):
            trigger_local = now_local + timedelta(minutes=30)
            parsed_explicit = True
        else:
            rel_en = re.search(
                r"\bin\s+(\d+)\s*(s|sec|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?)\b",
                norm_text,
                re.IGNORECASE,
            )
            rel_bn = re.search(
                r"(\d+)\s*(সেকেন্ড|মিনিট|ঘ[নণ]্টা|দিন)\s*(?:পর|পরে|মধ্যে|এ|তে)?",
                norm_text,
            )
            if rel_en:
                val = int(rel_en.group(1))
                unit = rel_en.group(2).lower()
                secs = val * (1 if unit.startswith("s") else 60 if unit.startswith("m") else 3600 if unit.startswith("h") else 86400)
                trigger_local = now_local + timedelta(seconds=secs)
                parsed_explicit = True
                clean_text = re.sub(
                    r"\bin\s+\d+\s*(s|sec|seconds?|m|mins?|minutes?|h|hrs?|hours?|d|days?)\b",
                    "",
                    clean_text,
                    flags=re.IGNORECASE,
                ).strip()
            elif rel_bn and not re.search(r"\d+\s*টা", norm_text):
                val = int(rel_bn.group(1))
                unit = rel_bn.group(2)
                secs = val * (1 if "সেকেন্ড" in unit else 60 if "মিনিট" in unit else 3600 if "ঘ" in unit else 86400)
                trigger_local = now_local + timedelta(seconds=secs)
                parsed_explicit = True

        # 2. Absolute clock time ("8:06 pm", "at 8:06", "আটটা ছয় মিনিটে", "সকাল ৮টা ৩০")
        if trigger_local is None:
            half_m = re.search(r"সা[ড়র]ে\s*(\d{1,2})\s*টা", norm_text)
            clk_en = re.search(r"\b(\d{1,2})[:.](\d{2})(?:\s*(am|pm))?\b", norm_text, re.IGNORECASE)
            clk_hr_only = re.search(r"\b(?:at\s+)(\d{1,2})\s*(am|pm)\b", norm_text, re.IGNORECASE)
            clk_bn = re.search(r"(\d{1,2})\s*টা(?:\s*(\d{1,2})\s*(?:মিনিট[ো]?)?)?", norm_text)

            hour: Optional[int] = None
            minute = 0
            meridiem: Optional[str] = None
            if re.search(r"(সকাল|ভোর)", norm_text):
                meridiem = "am"
            elif re.search(r"(দুপুর|বিকেল|বিকাল|সন্ধ্যা|রাত)", norm_text):
                meridiem = "pm"

            if half_m:
                hour = int(half_m.group(1))
                minute = 30
            elif clk_en:
                hour = int(clk_en.group(1))
                minute = int(clk_en.group(2))
                if clk_en.group(3):
                    meridiem = clk_en.group(3).lower()
            elif clk_bn:
                hour = int(clk_bn.group(1))
                minute = int(clk_bn.group(2)) if clk_bn.group(2) else 0
            elif clk_hr_only:
                hour = int(clk_hr_only.group(1))
                minute = 0
                meridiem = clk_hr_only.group(2).lower()

            if hour is not None and 0 <= hour <= 23 and 0 <= minute <= 59:
                parsed_explicit = True
                if meridiem in ("am", "pm") and 1 <= hour <= 12:
                    h24 = 0 if (meridiem == "am" and hour == 12) else (hour + 12 if (meridiem == "pm" and hour != 12) else hour)
                    cand = now_local.replace(hour=h24, minute=minute, second=0, microsecond=0)
                    if cand <= now_local - timedelta(seconds=30):
                        cand += timedelta(days=1)
                    trigger_local = cand
                elif hour > 12 or hour == 0:
                    cand = now_local.replace(hour=hour, minute=minute, second=0, microsecond=0)
                    if cand <= now_local - timedelta(seconds=30):
                        cand += timedelta(days=1)
                    trigger_local = cand
                else:
                    am_h = 0 if hour == 12 else hour
                    pm_h = hour if hour == 12 else hour + 12
                    cands = [
                        now_local.replace(hour=am_h, minute=minute, second=0, microsecond=0),
                        now_local.replace(hour=pm_h, minute=minute, second=0, microsecond=0),
                        now_local.replace(hour=am_h, minute=minute, second=0, microsecond=0) + timedelta(days=1),
                    ]
                    future = [c for c in cands if c > now_local - timedelta(seconds=30)]
                    trigger_local = min(future) if future else cands[-1]

        if trigger_local is None:
            trigger_local = now_local + timedelta(hours=1)

        if clean_text.lower().startswith("to "):
            clean_text = clean_text[3:].strip()

        title = clean_text.capitalize() if clean_text else "Reminder"
        trigger_utc = trigger_local.astimezone(timezone.utc)

        return {
            "title": title,
            "trigger_at": trigger_utc.isoformat(),
            "trigger_at_local": trigger_local.isoformat(),
            "parsed_time_explicit": parsed_explicit,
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

