---
name: daily_digest
description: Give the morning briefing or a summary of the day - tasks, reminders, notes and what is still open.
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

1. In voice call `manage_planner` with `list_reminders` and `list_tasks`; elsewhere `get_system_overview`.
2. Say in this order, and leave out what is empty:
   - what is overdue
   - what is due today, with the time
   - the next important thing after today
   - approvals or background jobs that wait for the user (`check_task_status`)
3. Offer once to look at new messages. Open WhatsApp or mail only after a yes.
4. At most five short sentences in the user's language. No ids, no file counts.
5. End with one useful suggestion, for example which task to begin with.
