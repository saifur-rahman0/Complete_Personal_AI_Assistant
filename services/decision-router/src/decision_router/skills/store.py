"""
Writes skills: the user on the Skills page, or Jarvis with `manage_skill`.

A skill is only text that tells the model how to do something. It cannot run code, and it cannot change what needs the
user's yes, because that is decided in code. Earlier versions and removed skills are kept in hidden folders.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import re
import shutil
import threading
from typing import List, Literal, Optional

from contracts.skills import SkillActivation, SkillSummary
from core_security.taint import detect_prompt_injection
from decision_router.skills.parser import parse_yaml_frontmatter
from decision_router.skills.registry import SkillRegistry, skill_registry

Author = Literal["user", "jarvis"]

_NAME = re.compile(r"[a-z0-9][a-z0-9_]{1,47}")
_RESERVED = re.compile(r"con|prn|aux|nul|com\d|lpt\d")  # Windows does not allow folders with these names
_MAX_SKILLS = 80
_MIN_TEXT, _MAX_TEXT = 20, 12_000
_MIN_DESCRIPTION, _MAX_DESCRIPTION = 10, 300
_KEPT_VERSIONS = 20
_HISTORY, _TRASH = ".history", ".trash"


def skill_id(name: str) -> str:
    """'WhatsApp message' -> 'whatsapp_message'. Raises ValueError when no usable name is left."""
    found = re.sub(r"[^a-z0-9]+", "_", (name or "").strip().lower()).strip("_")[:48].rstrip("_")
    if not _NAME.fullmatch(found) or _RESERVED.fullmatch(found):
        raise ValueError("Give the skill a short name in English letters, such as whatsapp_message.")
    return found


class SkillStore:
    def __init__(self, registry: SkillRegistry = skill_registry) -> None:
        self._registry = registry
        self._lock = threading.RLock()

    def list(self) -> List[SkillSummary]:
        return self._registry.list_skills()

    def get(self, name: str) -> SkillActivation:
        """Also finds a skill by its name with spaces or other letters. Raises ValueError with the present names."""
        found = self._registry.activate(name) or self._registry.activate(_as_id(name))
        if not found:
            names = ", ".join(s.name for s in self._registry.list_skills()) or "none"
            raise ValueError(f"There is no skill '{name}'. Present skills: {names}")
        return found

    def create(self, name: str, description: str, instructions: str, by: Author) -> SkillActivation:
        with self._lock:
            new_name = skill_id(name)
            if self._registry.get_summary(new_name) or (self._root / new_name).exists():
                raise ValueError(f"A skill '{new_name}' exists already. Change that one instead.")
            if len(self._registry.list_skills()) >= _MAX_SKILLS:
                raise ValueError(f"There are {_MAX_SKILLS} skills already. Remove one that is not needed.")
            return self._write(self._root / new_name / "SKILL.md", {"name": new_name}, description, instructions, by)

    def change(self, name: str, by: Author, *, description: Optional[str] = None, instructions: Optional[str] = None) -> SkillActivation:
        """What is None stays as it is."""
        with self._lock:
            present = self.get(name)
            path = self._path_of(present)
            fields, body = parse_yaml_frontmatter(path.read_text(encoding="utf-8"))
            return self._write(path, fields, fields["description"] if description is None else description, body if instructions is None else instructions, by)

    def undo(self, name: str) -> SkillActivation:
        """Brings back the version before the last change, or a removed skill. Doing it again brings the newer one back."""
        with self._lock:
            wanted = _as_id(name)
            versions = self._versions(wanted)
            path = self._root / wanted / "SKILL.md"
            if not versions:
                raise ValueError(f"There is no earlier version of '{name}'.")
            if not path.parent.exists() and (self._root / _TRASH / wanted).is_dir():
                shutil.move(str(self._root / _TRASH / wanted), str(path.parent))
                self._registry.discover()
                return self.get(wanted)
            earlier = versions[-1].read_text(encoding="utf-8")
            versions[-1].unlink()
            self._keep_version(path)
            path.write_text(earlier, encoding="utf-8", newline="\n")
            self._registry.discover()
            return self.get(wanted)

    def remove(self, name: str) -> str:
        """Moves the skill to a hidden folder, from where `undo` brings it back."""
        with self._lock:
            path = self._path_of(self.get(name))
            self._keep_version(path)
            target = self._root / _TRASH / path.parent.name
            if target.exists():
                shutil.rmtree(target)  # an older removed skill of the same name; its text is in the history
            target.parent.mkdir(exist_ok=True)
            shutil.move(str(path.parent), str(target))
            self._registry.discover()
            return path.parent.name

    @property
    def _root(self) -> Path:
        return self._registry.skills_dir

    def _path_of(self, skill: SkillActivation) -> Path:
        path = Path(skill.summary.path).resolve()
        if path.parent.parent != self._root.resolve():
            raise ValueError("This skill is not in the skills folder.")
        return path

    def _write(self, path: Path, fields: dict, description: str, instructions: str, by: Author) -> SkillActivation:
        description = " ".join((description or "").replace('"', "'").split())
        instructions = (instructions or "").strip()
        if not _MIN_DESCRIPTION <= len(description) <= _MAX_DESCRIPTION:
            raise ValueError(f"The description says in {_MIN_DESCRIPTION} to {_MAX_DESCRIPTION} characters when the skill is used.")
        if not _MIN_TEXT <= len(instructions) <= _MAX_TEXT:
            raise ValueError(f"The instructions need {_MIN_TEXT} to {_MAX_TEXT} characters.")
        if detect_prompt_injection(f"{description}\n{instructions}"):
            raise ValueError("This text tries to switch off rules or to run commands, so it is not saved as a skill.")
        if path.exists():
            self._keep_version(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        fields = {**fields, "description": description, "metadata": {**(fields.get("metadata") or {}), "changed_by": by}}
        path.write_text(f"---\n{_frontmatter(fields)}\n---\n\n{instructions}\n", encoding="utf-8", newline="\n")
        self._registry.discover()
        return self.get(str(fields["name"]))

    def _versions(self, name: str) -> List[Path]:
        return sorted((self._root / _HISTORY / name).glob("*.md"))

    def _keep_version(self, path: Path) -> None:
        folder = self._root / _HISTORY / path.parent.name
        folder.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, folder / f"{datetime.now():%Y%m%d-%H%M%S-%f}.md")
        for old in self._versions(path.parent.name)[:-_KEPT_VERSIONS]:
            old.unlink()


def _as_id(name: str) -> str:
    try:
        return skill_id(name)
    except ValueError:
        return ""


def _frontmatter(fields: dict) -> str:
    """The simple YAML that the parser reads."""
    lines: List[str] = []
    for key, value in fields.items():
        if isinstance(value, dict):
            lines += [f"{key}:", *(f"  {k}: {v}" for k, v in value.items())]
        elif isinstance(value, list):
            lines += [f"{key}:", *(f"  - {v}" for v in value)]
        else:
            lines.append(f'{key}: "{value}"' if key == "description" else f"{key}: {value}")
    return "\n".join(lines)


skill_store = SkillStore()
