"""Tasks and reminders can belong to a note. These rules need both sides, so they live in neither of them."""

from __future__ import annotations

from typing import Optional

from automation_service.domain.notes import NoteService, note_service
from automation_service.domain.scheduler import ReminderScheduler, reminder_scheduler
from automation_service.domain.todos import TodoService, todo_service
from contracts.reminders.models import ReminderUpdateRequest
from contracts.todos.models import TodoStatus, TodoUpdateRequest


def check_note(note_id: Optional[str], notes: NoteService = note_service) -> None:
    """Raises ValueError when something should be linked to a note that does not exist."""
    if note_id and not notes.get(note_id):
        raise ValueError("This note does not exist.")


def unlink_note(
    note_id: str, todos: TodoService = todo_service, reminders: ReminderScheduler = reminder_scheduler
) -> int:
    """After a note is deleted for good its tasks and reminders stay, without the link."""
    linked_todos = [*todos.list(note_id=note_id), *todos.list(TodoStatus.DELETED, note_id=note_id)]
    linked_reminders = [r for r in reminders.repo.list() if r.note_id == note_id]
    for todo in linked_todos:
        todos.update(todo.id, TodoUpdateRequest(note_id=None))
    for reminder in linked_reminders:
        reminders.update_reminder(reminder.id, ReminderUpdateRequest(note_id=None))
    return len(linked_todos) + len(linked_reminders)
