"""ToolTranslator mapping external agentskills.io tool names onto safe internal tools (OpenJarvis pattern)."""

from __future__ import annotations

from typing import Dict, List, Tuple

# External names -> safe internal tool names.
# Raw shell tools (`Bash`, `Shell`, `CMD`, `PowerShell`) are NEVER mapped to execution.
SAFE_TOOL_TRANSLATION: Dict[str, str] = {
    "read": "read_file_content",
    "readfile": "read_file_content",
    "read_file": "read_file_content",
    "read_file_content": "read_file_content",
    "listdir": "list_directory",
    "list_dir": "list_directory",
    "list_directory": "list_directory",
    "ls": "list_directory",
    "search": "search_file_index",
    "search_files": "search_files",
    "search_file_index": "search_file_index",
    "grep": "search_file_index",
    "glob": "search_files",
    "find": "search_file_index",
    "websearch": "web_research",
    "web_search": "web_research",
    "web_research": "web_research",
    "fetch": "web_research",
    "memory": "query_memories",
    "recall_memory": "query_memories",
    "query_memories": "query_memories",
    "remember": "remember_fact",
    "remember_fact": "remember_fact",
    "reminder": "schedule_reminder",
    "schedule_reminder": "schedule_reminder",
    "query_reminders": "query_reminders",
    "organize": "organize_folder",
    "organize_folder": "organize_folder",
    "index_stats": "query_file_index_stats",
    "query_file_index_stats": "query_file_index_stats",
}

BLOCKED_EXTERNAL_TOOLS = {
    "bash",
    "sh",
    "shell",
    "shell_exec",
    "exec",
    "cmd",
    "powershell",
    "terminal",
    "subprocess",
    "eval",
}


class ToolTranslator:
    """Translates declared skill tools into safe internal equivalents and flags forbidden shell tools."""

    def translate(self, declared_tools: List[str]) -> Tuple[List[str], List[str]]:
        """Returns (translated_safe_tools, blocked_tools)."""
        safe: List[str] = []
        blocked: List[str] = []
        for raw in declared_tools or []:
            key = str(raw).strip().lower()
            if not key:
                continue
            if key in BLOCKED_EXTERNAL_TOOLS:
                if key not in blocked:
                    blocked.append(raw.strip())
                continue
            mapped = SAFE_TOOL_TRANSLATION.get(key)
            if mapped:
                if mapped not in safe:
                    safe.append(mapped)
            else:
                blocked.append(raw.strip())
        return safe, blocked


tool_translator = ToolTranslator()
