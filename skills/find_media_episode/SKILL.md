---
name: find_media_episode
description: Locate specific movies, series, seasons, or episodes across C/D/E/F drives using hybrid index search and fuzzy folder lookup.
license: MIT
allowed:
  - search_file_index
  - list_directory
  - search_files
metadata:
  category: media
  read_only: true
---

# Find Media Episode Workflow

1. Normalize natural episode references (e.g., "Season 1 Episode 9" -> `S01E09`).
2. Query `search_file_index` first using the series title, episode code, and optional drive letter (`D`, `E`, `F`).
3. If the index misses, call `list_directory` on the target drive root (e.g. `D:\`) and drill down into matching media folders (fuzzy match handles spelling variations like `One Punch Man` vs `One Punch Men`).
4. Return clickable `file:///` links with file size and modified date. Never suggest raw shell commands (`dir`/`findstr`).
