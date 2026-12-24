"""What a file says about itself: size of a picture, when and where it was taken, length of a video, author of a document."""

from __future__ import annotations

import asyncio
from datetime import date, datetime
import logging
from pathlib import Path
import re
import sys
from typing import Any, Dict, Optional
import xml.etree.ElementTree as ET
import zipfile

logger = logging.getLogger("windows_agent.indexer.media_info")

_MAKE, _MODEL, _DATE, _EXIF, _GPS = 0x010F, 0x0110, 0x0132, 0x8769, 0x8825
_DATE_ORIGINAL = 0x9003
# WhatsApp and most phones write the day into the name: IMG-20240501-WA0003.jpg
_DAY_IN_NAME = re.compile(r"(?<!\d)(20\d{2})[-_]?(0[1-9]|1[0-2])[-_]?(0[1-9]|[12]\d|3[01])(?!\d)")
_CORE_FIELDS = {"title": "title", "creator": "author", "created": "created", "lastModifiedBy": "last_changed_by"}
_MAX_VALUE_CHARS = 200


def _clean(values: Dict[str, Any]) -> Dict[str, Any]:
    """Drops what is empty and cuts what is too long, since these values were written by whoever made the file."""
    out: Dict[str, Any] = {}
    for name, value in values.items():
        if isinstance(value, str):
            value = " ".join(value.replace("\x00", " ").split())[:_MAX_VALUE_CHARS]
        if value not in (None, "", 0):
            out[name] = value
    return out


def _degrees(parts: Any, side: Any) -> Optional[float]:
    try:
        value = float(parts[0]) + float(parts[1]) / 60 + float(parts[2]) / 3600
        return round(-value if str(side).upper() in ("S", "W") else value, 5)
    except (TypeError, ValueError, IndexError, ZeroDivisionError):
        return None


def _exif_time(raw: Any) -> Optional[str]:
    try:
        return datetime.strptime(str(raw).strip()[:19], "%Y:%m:%d %H:%M:%S").isoformat()
    except ValueError:
        return None


def _day_from_name(name: str) -> Optional[str]:
    found = _DAY_IN_NAME.search(name)
    try:
        return date(*map(int, found.groups())).isoformat() if found else None
    except ValueError:
        return None


def picture_info(path: Path) -> Dict[str, Any]:
    from PIL import Image

    with Image.open(path) as image:
        width, height = image.size
        exif = image.getexif()
        original, gps = exif.get_ifd(_EXIF), exif.get_ifd(_GPS)
    if exif.get(0x0112) in (5, 6, 7, 8):  # held upright
        width, height = height, width
    make, model = str(exif.get(_MAKE) or "").strip(), str(exif.get(_MODEL) or "").strip()
    return _clean({
        "width": width,
        "height": height,
        "taken_at": _exif_time(original.get(_DATE_ORIGINAL)) or _exif_time(exif.get(_DATE)) or _day_from_name(path.name),
        "camera": model if model.lower().startswith(make.lower()) else f"{make} {model}",
        "latitude": _degrees(gps.get(2), gps.get(1)),
        "longitude": _degrees(gps.get(4), gps.get(3)),
    })


async def _windows_media(path: Path, is_video: bool) -> Dict[str, Any]:
    from winrt.windows.storage import StorageFile

    file = await StorageFile.get_file_from_path_async(str(path))
    if is_video:
        found = await file.properties.get_video_properties_async()
        extra = {"width": found.width, "height": found.height}
    else:
        found = await file.properties.get_music_properties_async()
        extra = {"artist": found.artist, "album": found.album}
    return {"title": found.title, "seconds": round(found.duration.total_seconds()), **extra}


def media_length(path: Path, is_video: bool) -> Dict[str, Any]:
    if sys.platform != "win32":
        return {}
    found = asyncio.run(_windows_media(path, is_video))
    return _clean({**found, "taken_at": _day_from_name(path.name) if is_video else None})


def document_info(path: Path) -> Dict[str, Any]:
    if path.suffix.lower() == ".pdf":
        from pypdf import PdfReader

        reader = PdfReader(str(path))
        about = reader.metadata
        return _clean({
            "pages": len(reader.pages), "title": about and about.title, "author": about and about.author,
        })
    if path.suffix.lower() in (".docx", ".xlsx", ".pptx"):
        with zipfile.ZipFile(path) as archive:
            if "docProps/core.xml" not in archive.namelist():
                return {}
            fields = {element.tag.rsplit("}", 1)[-1]: element.text or "" for element in ET.fromstring(archive.read("docProps/core.xml"))}
        return _clean({ours: fields.get(theirs, "") for theirs, ours in _CORE_FIELDS.items()})
    return {}


def read_info(path: Path, media_kind: str) -> Dict[str, Any]:
    """Never fails: a damaged file simply says nothing about itself."""
    try:
        if media_kind == "image":
            return picture_info(path)
        if media_kind in ("video", "audio"):
            return media_length(path, media_kind == "video")
        if media_kind == "document":
            return document_info(path)
    except Exception as e:
        logger.debug("No metadata from '%s': %s", path.name, e)
    return {}


def describe_info(info: Dict[str, Any]) -> str:
    """One line in words, so that "photos from May 2024" or "long videos" can be searched for."""
    parts = []
    if info.get("width") and info.get("height"):
        parts.append(f"{info['width']}x{info['height']}")
    if info.get("seconds"):
        hours, rest = divmod(int(info["seconds"]), 3600)
        parts.append(f"length {f'{hours} h ' if hours else ''}{rest // 60} min {rest % 60} s")
    if info.get("taken_at"):
        moment = datetime.fromisoformat(info["taken_at"])
        parts.append("taken " + moment.strftime("%d %B %Y" + (" %H:%M" if "T" in info["taken_at"] else "")))
    if info.get("latitude") is not None and info.get("longitude") is not None:
        parts.append(f"at {info['latitude']}, {info['longitude']}")
    if info.get("pages"):
        parts.append(f"{info['pages']} pages")
    parts += [f"{name.replace('_', ' ')} {info[name]}" for name in ("camera", "title", "artist", "album", "author", "kind") if info.get(name)]
    if info.get("tags"):
        parts.append("tags " + ", ".join(info["tags"]))
    return " | ".join(parts)
