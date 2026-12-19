---
name: daily_digest
description: Compile a concise daily summary covering pending tasks, upcoming reminders, indexed files, and recent memories.
license: MIT
allowed:
  - query_reminders
  - query_memories
  - query_file_index_stats
metadata:
  category: productivity
  mode: scheduled_or_on_demand
---

# Daily Digest Skill

1. Call `get_system_overview` or query reminders, pending approvals, and file index statistics.
2. Summarize:
   - Upcoming / due reminders for today
   - Pending tasks or human approvals awaiting action
   - Background Cold File Indexer progress (files, chunks, embedded vectors, pending cloud queue)
   - Active device focus & any relevant long-term reminders
3. Keep the digest warm, concise, and tailored to the user's preferred language (Bangla/Banglish or English).
