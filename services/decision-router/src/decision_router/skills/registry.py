"""Progressive Disclosure SkillRegistry (OpenJarvis agentskills.io standard)."""

from __future__ import annotations

from pathlib import Path
import threading
from typing import Dict, List, Optional

from contracts.skills import SkillActivation, SkillSummary
from decision_router.skills.parser import SkillParser, skill_parser


def _default_skills_dir() -> Path:
    # .../services/decision-router/src/decision_router/skills/registry.py -> repo root / "skills"
    return Path(__file__).resolve().parents[5] / "skills"


class SkillRegistry:
    """
    Discovers ONLY lightweight `SKILL.md` frontmatter at startup (~20 tokens/skill)
    and loads full markdown instructions strictly on demand via `activate(name)`.
    """

    def __init__(
        self,
        skills_dir: Optional[Path] = None,
        parser: SkillParser = skill_parser,
    ) -> None:
        self.skills_dir = Path(skills_dir) if skills_dir else _default_skills_dir()
        self._parser = parser
        self._lock = threading.RLock()
        self._summaries: Dict[str, SkillSummary] = {}
        self.discover()

    def discover(self) -> List[SkillSummary]:
        found: Dict[str, SkillSummary] = {}
        if self.skills_dir.is_dir():
            for skill_md in sorted(self.skills_dir.glob("*/SKILL.md")):
                summary = self._parser.parse_summary(skill_md)
                if summary is not None:
                    found[summary.name.lower()] = summary
        with self._lock:
            self._summaries = found
            return list(self._summaries.values())

    def list_skills(self) -> List[SkillSummary]:
        with self._lock:
            return list(self._summaries.values())

    def get_summary(self, name: str) -> Optional[SkillSummary]:
        if not name:
            return None
        with self._lock:
            return self._summaries.get(name.strip().lower())

    def activate(self, name: str) -> Optional[SkillActivation]:
        summary = self.get_summary(name)
        if summary is None:
            return None
        return self._parser.activate(summary)

    def build_discovery_prompt_block(self, max_skills: int = 40) -> str:
        """Minimal prompt footprint: names + one-line descriptions ONLY."""
        skills = self.list_skills()[:max_skills]
        if not skills:
            return ""
        lines = [
            "Available Skills (call `activate_skill(name)` to load full instructions on demand):"
        ]
        for s in skills:
            lines.append(f"- `{s.name}`: {s.description}")
        return "\n".join(lines)


skill_registry = SkillRegistry()
