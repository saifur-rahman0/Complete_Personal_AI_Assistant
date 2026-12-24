import os
from pathlib import Path
from typing import List, Optional

DANGEROUS_SYSTEM_PATHS = [
    Path(os.environ.get("SystemRoot", r"C:\Windows")).resolve(),
    Path(os.environ.get("ProgramFiles", r"C:\Program Files")).resolve(),
    Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")).resolve(),
    Path(os.environ.get("ProgramData", r"C:\ProgramData")).resolve(),
]
_FORBIDDEN_SEGMENT_NAMES = {"$recycle.bin", "system volume information", "recovery"}


# Ordinary documents only: no settings, keys, scripts or data files, which programs also keep in the home folder.
_HOME_DOCUMENT_TYPES = {
    ".html", ".htm", ".txt", ".md", ".pdf", ".csv", ".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".png", ".jpg", ".jpeg", ".webp",
}


def is_home_document(path: str | Path, home: Path) -> bool:
    """
    True for a document that lies directly in the user's home folder, where the command prompt saves its reports.
    Hidden files, other file types and everything in subfolders (AppData, .ssh, ...) stay out.
    """
    target = Path(path).resolve()
    return (
        target.parent == home.resolve()
        and target.suffix.lower() in _HOME_DOCUMENT_TYPES
        and not target.name.startswith((".", "_", "~"))
    )


class SecurityValidationError(PermissionError):
    """Raised when an operation targets an unauthorized or dangerous path."""
    pass


def validate_path(
    path: str | Path,
    allowed_roots: List[Path],
    *,
    access_mode: str = "write",
    home: Optional[Path] = None,
) -> Path:
    """
    Validates that a path is safe and strictly contained within permitted root directories.
    - access_mode="write" (default): forbids direct drive roots (C:\\, D:\\) and OS system paths.
    - access_mode="read": permits read-only listing/searching of non-OS drive roots (e.g. D:\\, E:\\, F:\\)
      when listed in allowed_roots, while still blocking OS root (C:\\) and all system directories.
    - home: with access_mode="read", documents directly in this folder are allowed too (see is_home_document).
    """
    if not path:
        raise SecurityValidationError("Path cannot be empty.")

    target = Path(path).resolve()

    # Check reserved system volume segments anywhere on any drive
    for part in target.parts:
        if part.lower() in _FORBIDDEN_SEGMENT_NAMES:
            raise SecurityValidationError(f"Access to critical system path '{target}' is strictly forbidden.")

    # Reject drive roots for writes and OS system drive root always
    is_drive_root = target.parent == target or str(target) == target.anchor
    if is_drive_root:
        sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/").upper()
        tgt_drive = (target.drive or "").rstrip("\\/").upper()
        if access_mode != "read" or not tgt_drive or tgt_drive in (sys_drive, "C:"):
            raise SecurityValidationError(f"Access to root drive '{target}' is strictly forbidden.")

    # Check against known dangerous Windows system directories
    for dangerous in DANGEROUS_SYSTEM_PATHS:
        try:
            if target == dangerous or target.is_relative_to(dangerous):
                raise SecurityValidationError(f"Access to critical system path '{target}' is strictly forbidden.")
        except AttributeError:
            if str(target).lower().startswith(str(dangerous).lower()):
                raise SecurityValidationError(f"Access to critical system path '{target}' is strictly forbidden.")

    # Check if target is inside at least one allowed root
    is_allowed = access_mode == "read" and home is not None and is_home_document(target, home)
    for root in allowed_roots:
        resolved_root = root.resolve()
        try:
            if target == resolved_root or target.is_relative_to(resolved_root):
                is_allowed = True
                break
        except AttributeError:
            if str(target).lower().startswith(str(resolved_root).lower()):
                is_allowed = True
                break

    if not is_allowed:
        allowed_str = ", ".join(str(r) for r in allowed_roots)
        raise SecurityValidationError(
            f"Path '{target}' is outside allowed directories: [{allowed_str}]"
        )

    return target


def is_safe_path(path: str | Path, allowed_roots: List[Path], *, access_mode: str = "write") -> bool:
    """Helper returning boolean without raising exception."""
    try:
        validate_path(path, allowed_roots, access_mode=access_mode)
        return True
    except SecurityValidationError:
        return False
