"""Convert a Microsoft To Do local SQLite JSON dump into an Entertainment import CSV.

Usage:
    python scripts/convert_mstodo_entertainment.py mstodo_local_dump.json mstodo_entertainment_import.csv
"""

from __future__ import annotations

import csv
import json
from pathlib import Path
import sys
from typing import Dict, List

ENTERTAINMENT_LIST_NAMES = {
    "Bangla Movies",
    "Bollywood Movies",
    "Foreign Movie",
    "Hollywood Movies",
    "South Indian Movies",
    "TV SERIES: Bangla",
    "TV SERIES: English",
    "TV SERIES: Foreign",
    "TV SERIES: Indian",
    "TV Series: MCU",
}


def convert_dump_to_csv(input_path: Path, output_path: Path) -> Dict[str, int]:
    raw = json.loads(input_path.read_text(encoding="utf-8"))
    db = raw.get("todosqlite.db", raw)

    folders: Dict[str, str] = {}
    for f in db.get("task_folders", []):
        if f.get("deleted"):
            continue
        lid = f.get("local_id")
        name = (f.get("name") or "").strip()
        if lid and name in ENTERTAINMENT_LIST_NAMES:
            folders[lid] = name

    steps_by_task: Dict[str, List[str]] = {}
    for s in db.get("steps", []):
        if s.get("deleted"):
            continue
        tid = s.get("task_local_id")
        subj = " ".join(str(s.get("subject") or "").split())
        if not tid or not subj:
            continue
        mark = "[x]" if s.get("completed") else "[ ]"
        steps_by_task.setdefault(tid, []).append(f"{mark} {subj}")

    rows: List[Dict[str, str]] = []
    counts: Dict[str, int] = {}
    skipped_empty = 0

    for t in db.get("tasks", []):
        if t.get("deleted"):
            continue
        list_name = folders.get(t.get("task_folder_local_id"))
        if not list_name:
            continue
        title = " ".join(str(t.get("subject") or "").split())
        if not title:
            skipped_empty += 1
            continue

        raw_status = str(t.get("status") or "").strip().lower()
        if raw_status == "completed":
            status = "completed"
        elif raw_status in ("notstarted", "not started", ""):
            status = "want to watch"
        elif raw_status in ("inprogress", "in progress"):
            status = "watching"
        else:
            status = raw_status

        notes_parts: List[str] = []
        body = " ".join(str(t.get("body_content") or "").split())
        if body:
            notes_parts.append(body)
        substeps = steps_by_task.get(t.get("local_id") or "", [])
        if substeps:
            notes_parts.append("Parts/Steps: " + " | ".join(substeps))

        rows.append(
            {
                "title": title,
                "list": list_name,
                "status": status,
                "notes": " — ".join(notes_parts),
            }
        )
        counts[list_name] = counts.get(list_name, 0) + 1

    rows.sort(key=lambda r: (r["list"].lower(), r["status"], r["title"].lower()))

    with output_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["title", "list", "status", "notes"])
        writer.writeheader()
        writer.writerows(rows)

    return {"total": len(rows), "skipped_empty": skipped_empty, "lists": len(counts), **counts}


if __name__ == "__main__":
    src = Path(sys.argv[1]) if len(sys.argv) > 1 else Path("mstodo_local_dump.json")
    dst = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("mstodo_entertainment_import.csv")
    stats = convert_dump_to_csv(src, dst)
    print(f"Wrote {stats['total']} rows across {stats['lists']} lists to {dst} (skipped_empty={stats['skipped_empty']})")
    for k, v in sorted(stats.items()):
        if k not in ("total", "skipped_empty", "lists"):
            print(f"  {k}: {v}")
