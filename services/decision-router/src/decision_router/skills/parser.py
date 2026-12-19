"""Pure-stdlib agentskills.io SKILL.md YAML frontmatter parser & progressive loader."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any, Dict, List, Optional, Tuple

from contracts.skills import SkillActivation, SkillSummary
from decision_router.skills.translator import tool_translator

_FRONTMATTER_RE = re.compile(r"\A---\s*\r?\n(.*?)\r?\n---\s*(?:\r?\n|\Z)", re.DOTALL)


def _strip_quotes(val: str) -> str:
    s = val.strip()
    if len(s) >= 2 and ((s[0] == '"' and s[-1] == '"') or (s[0] == "'" and s[-1] == "'")):
        return s[1:-1]
    return s


def parse_yaml_frontmatter(markdown_text: str) -> Tuple[Dict[str, Any], str]:
    """
    Parses simple YAML frontmatter (scalars, inline lists, indented lists, nested flat dicts)
    without requiring PyYAML. Returns (frontmatter_dict, body_markdown).
    """
    text = markdown_text or ""
    match = _FRONTMATTER_RE.match(text)
    if not match:
        return {}, text

    raw_fm = match.group(1)
    body = text[match.end():].strip()
    data: Dict[str, Any] = {}
    current_key: Optional[str] = None
    current_mode: Optional[str] = None  # "list" | "dict"

    for raw_line in raw_fm.splitlines():
        if not raw_line.strip() or raw_line.lstrip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        stripped = raw_line.strip()

        if indent > 0 and current_key is not None:
            if stripped.startswith("- "):
                if current_mode != "list":
                    data[current_key] = []
                    current_mode = "list"
                data[current_key].append(_strip_quotes(stripped[2:]))
                continue
            if ":" in stripped and current_mode in (None, "dict"):
                k, v = stripped.split(":", 1)
                if not isinstance(data.get(current_key), dict):
                    data[current_key] = {}
                current_mode = "dict"
                data[current_key][k.strip()] = _strip_quotes(v)
                continue

        if ":" not in stripped:
            continue
        k, v = stripped.split(":", 1)
        key = k.strip()
        val = v.strip()
        current_key = key
        current_mode = None

        if val == "":
            data[key] = ""
        elif val.startswith("[") and val.endswith("]"):
            inner = val[1:-1].strip()
            items = [_strip_quotes(x) for x in inner.split(",") if x.strip()] if inner else []
            data[key] = items
            current_mode = "list"
        else:
            data[key] = _strip_quotes(val)

    return data, body


class SkillParser:
    """Validates and parses agentskills.io SKILL.md folders."""

    @staticmethod
    def parse_summary(skill_md_path: Path) -> Optional[SkillSummary]:
        try:
            raw = skill_md_path.read_text(encoding="utf-8")
        except OSError:
            return None

        fm, _ = parse_yaml_frontmatter(raw)
        name = str(fm.get("name") or "").strip()
        description = str(fm.get("description") or "").strip()
        if not name or not description:
            return None

        raw_allowed = fm.get("allowed") or fm.get("allowed-tools") or []
        if isinstance(raw_allowed, str):
            declared = [x.strip() for x in raw_allowed.split(",") if x.strip()]
        elif isinstance(raw_allowed, list):
            declared = [str(x).strip() for x in raw_allowed if str(x).strip()]
        else:
            declared = []

        safe_tools, blocked_tools = tool_translator.translate(declared)
        meta = fm.get("metadata") if isinstance(fm.get("metadata"), dict) else {}

        return SkillSummary(
            name=name,
            description=description,
            path=str(skill_md_path.resolve()),
            license=str(fm["license"]) if fm.get("license") else None,
            compatibility=str(fm["compatibility"]) if fm.get("compatibility") else None,
            allowed_tools=declared,
            translated_tools=safe_tools,
            blocked_tools=blocked_tools,
            metadata=meta,
        )

    @staticmethod
    def activate(summary: SkillSummary) -> SkillActivation:
        skill_path = Path(summary.path)
        raw = skill_path.read_text(encoding="utf-8")
        _, body = parse_yaml_frontmatter(raw)
        skill_dir = skill_path.parent

        scripts: List[str] = []
        scripts_dir = skill_dir / "scripts"
        if scripts_dir.is_dir():
            scripts = sorted(p.name for p in scripts_dir.iterdir() if p.is_file())

        refs: List[str] = []
        refs_dir = skill_dir / "references"
        if refs_dir.is_dir():
            refs = sorted(p.name for p in refs_dir.iterdir() if p.is_file())

        return SkillActivation(
            summary=summary,
            instructions_markdown=body,
            bundled_scripts=scripts,
            bundled_references=refs,
        )


skill_parser = SkillParser()
