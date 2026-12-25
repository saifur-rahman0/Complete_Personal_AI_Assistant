"""One name for every key, whatever a model or a person calls it. The safety checks compare these names."""

from __future__ import annotations

from typing import List

_ALIASES = {
    "control": "ctrl", "ctl": "ctrl", "controlleft": "ctrl", "controlright": "ctrl",
    "option": "alt", "altleft": "alt", "altright": "alt",
    "shiftleft": "shift", "shiftright": "shift",
    "windows": "win", "meta": "win", "super": "win", "cmd": "win", "command": "win", "lwin": "win", "metaleft": "win",
    "return": "enter", "numpadenter": "enter", "escape": "esc", "del": "delete", "ins": "insert", "spacebar": "space",
    "arrowup": "up", "arrowdown": "down", "arrowleft": "left", "arrowright": "right",
    "uparrow": "up", "downarrow": "down", "leftarrow": "left", "rightarrow": "right",
    "pgup": "pageup", "pgdn": "pagedown", "pgdown": "pagedown", "prtsc": "printscreen", "contextmenu": "menu", "apps": "menu",
    "comma": ",", "period": ".", "slash": "/", "+": "plus", "=": "plus", "equal": "plus", "-": "minus",
}


def canonical_key(name: str) -> str:
    """'Page_Up' becomes 'pageup', 'Meta' becomes 'win'. An unknown name comes back in small letters."""
    if name == " ":
        return "space"
    low = name.strip().lower()
    if len(low) > 1:
        low = low.replace("_", "").replace("-", "").replace(" ", "")
    return _ALIASES.get(low, low)


def split_keys(keys: List[str]) -> List[str]:
    """Key names of a combination, also when it came as one text such as 'ctrl+shift+t'."""
    names: List[str] = []
    for key in keys:
        parts = [key] if len(key.strip()) <= 1 else [p for p in key.split("+") if p.strip()]
        names.extend(canonical_key(p) for p in parts)
    return names
