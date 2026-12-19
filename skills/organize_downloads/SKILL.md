---
name: organize_downloads
description: Safely preview and organize cluttered files in the Downloads folder by extension or date with user approval.
license: MIT
allowed:
  - list_directory
  - organize_folder
metadata:
  category: file_management
  requires_approval: true
---

# Organize Downloads Workflow

1. Always run a **dry-run preview** first (`dry_run=True`) to count files per category (`Documents`, `Images`, `Videos`, `Archives`, `Audio`, `Code`).
2. Present the exact counts clearly to the user before moving any files.
3. Only execute moves after explicit human approval via the UI confirmation gate (`task-service` approval token).
4. Record the resulting batch move in `UndoStack` so the user can reverse the entire operation with one click.
