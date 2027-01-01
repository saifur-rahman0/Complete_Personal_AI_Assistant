"""Rules of the user's to-do list, including the reminder that can belong to a task."""

from __future__ import annotations

from datetime import datetime, timezone
import threading
from typing import List, Optional
from uuid import uuid4

from automation_service.config import settings
from automation_service.domain.notifications import PlannerNotifier, planner_notifier
from automation_service.domain.repeat import next_occurrence
from automation_service.domain.scheduler import ReminderScheduler, as_utc, reminder_scheduler
from automation_service.repository.sqlite_todos import SqliteTodoRepository
from contracts.reminders.models import ReminderCreateRequest, ReminderStatus, ReminderUpdateRequest
from contracts.todos.models import (
    TodoCreateRequest,
    TodoPriority,
    TodoResponse,
    TodoStatus,
    TodoUpdateRequest,
)

_PRIORITY_ORDER = {TodoPriority.URGENT: 0, TodoPriority.HIGH: 1, TodoPriority.NORMAL: 2, TodoPriority.LOW: 3}
_FAR_AWAY = datetime.max.replace(tzinfo=timezone.utc)
_DATE_FIELDS = ("start_at", "due_at", "remind_at")
_CLEARABLE = {"repeat", "note_id", "start_at"}


class TodoService:
    def __init__(
        self,
        repo: SqliteTodoRepository,
        reminders: ReminderScheduler = reminder_scheduler,
        notifier: PlannerNotifier = planner_notifier,
    ) -> None:
        self._repo = repo
        self._reminders = reminders
        self._notifier = notifier
        self._lock = threading.RLock()

    def list(
        self,
        status: Optional[TodoStatus] = None,
        list_name: Optional[str] = None,
        text: Optional[str] = None,
        note_id: Optional[str] = None,
    ) -> List[TodoResponse]:
        """Open tasks by due (or else reminder) time and priority, then finished ones, newest first. Deleted ones only on request."""
        found = [t for t in self._repo.list(status) if status or t.status != TodoStatus.DELETED]
        if list_name:
            found = [t for t in found if t.list_name.lower() == list_name.lower()]
        if note_id:
            found = [t for t in found if t.note_id == note_id]
        if text:
            found = [t for t in found if text.lower() in f"{t.title}\n{t.notes}".lower()]
        still_open = [t for t in found if t.status == TodoStatus.OPEN]
        others = [t for t in found if t.status != TodoStatus.OPEN]
        still_open.sort(key=lambda t: (t.due_at or t.remind_at or _FAR_AWAY, _PRIORITY_ORDER[t.priority], t.created_at))
        others.sort(key=lambda t: t.completed_at or t.updated_at, reverse=True)
        return still_open + others

    def get(self, todo_id: str) -> Optional[TodoResponse]:
        return self._repo.get(todo_id)

    def create(self, req: TodoCreateRequest) -> TodoResponse:
        values = req.model_dump()
        for field in _DATE_FIELDS:
            values[field] = as_utc(values[field]) if values[field] else None
        todo = TodoResponse(id=str(uuid4()), **values)
        todo.repeat_anchor = self._anchor(todo)
        with self._lock:
            self._link_reminder(todo)
            return self._save(todo)

    def update(self, todo_id: str, req: TodoUpdateRequest) -> Optional[TodoResponse]:
        with self._lock:
            todo = self._repo.get(todo_id)
            if not todo:
                return None
            changes = {name: getattr(req, name) for name in req.model_fields_set}
            for name, value in changes.items():
                if name in _DATE_FIELDS:
                    value = as_utc(value) if value else None
                elif value is None and name not in _CLEARABLE:
                    continue  # the other fields cannot be empty
                setattr(todo, name, value)
            if changes.keys() & {"due_at", "repeat"}:
                todo.repeat_anchor = self._anchor(todo)
            if changes.keys() & {"title", "remind_at"}:
                self._link_reminder(todo)
            return self._save(todo)

    def complete(self, todo_id: str) -> Optional[TodoResponse]:
        """Ticks a task off. A repeating task leaves a finished copy behind and moves on to its next date."""
        now = datetime.now(timezone.utc)
        with self._lock:
            todo = self._repo.get(todo_id)
            if not todo or todo.status != TodoStatus.OPEN:
                return todo
            following = None
            if todo.repeat and todo.due_at:
                following = next_occurrence(todo.repeat_anchor or todo.due_at, todo.repeat, max(now, todo.due_at))
            if following is None:
                todo.status, todo.completed_at = TodoStatus.DONE, now
                if todo.reminder_id:
                    self._reminders.dismiss_reminder(todo.reminder_id)
                return self._save(todo)

            finished = todo.model_copy(
                deep=True,
                update={
                    "id": str(uuid4()), "status": TodoStatus.DONE, "completed_at": now, "updated_at": now,
                    "repeat": None, "repeat_anchor": None, "remind_at": None, "reminder_id": None,
                },
            )
            if todo.remind_at:
                todo.remind_at += following - todo.due_at
                self._link_reminder(todo)
            if todo.start_at:
                todo.start_at += following - todo.due_at
            todo.due_at = following
            for subtask in todo.subtasks:
                subtask.done = False
            return self._save(todo, finished)

    def reopen(self, todo_id: str) -> Optional[TodoResponse]:
        """Brings a finished or deleted task back to the open list."""
        with self._lock:
            todo = self._repo.get(todo_id)
            if not todo or todo.status == TodoStatus.OPEN:
                return todo
            todo.status, todo.completed_at = TodoStatus.OPEN, None
            self._link_reminder(todo)
            return self._save(todo)

    def restore(self, todo_id: str) -> Optional[TodoResponse]:
        """Undoes a deletion. A task that was already finished stays finished."""
        with self._lock:
            todo = self._repo.get(todo_id)
            if not todo or todo.status != TodoStatus.DELETED:
                return todo
            if not todo.completed_at:
                return self.reopen(todo_id)
            todo.status = TodoStatus.DONE
            return self._save(todo)

    def delete(self, todo_id: str) -> Optional[TodoResponse]:
        """Moves a task to the trash, from where it can be restored."""
        with self._lock:
            todo = self._repo.get(todo_id)
            if not todo:
                return None
            todo.status = TodoStatus.DELETED
            if todo.reminder_id:
                self._reminders.cancel_reminder(todo.reminder_id)
            return self._save(todo)

    @staticmethod
    def _anchor(todo: TodoResponse) -> Optional[datetime]:
        if todo.repeat and not todo.due_at:
            raise ValueError("A repeating task needs a due date.")
        return todo.due_at if todo.repeat else None

    def _link_reminder(self, todo: TodoResponse) -> None:
        """Makes the task's own reminder match its `remind_at`."""
        current = self._reminders.repo.get(todo.reminder_id) if todo.reminder_id else None
        if not todo.remind_at:
            if current:
                self._reminders.cancel_reminder(current.id)
            todo.reminder_id = None
        elif current is None:
            request = ReminderCreateRequest(title=todo.title, trigger_at=todo.remind_at, metadata={"todo_id": todo.id})
            todo.reminder_id = self._reminders.create_reminder(request).id
        else:
            waiting = current.status in (ReminderStatus.PENDING, ReminderStatus.DUE)
            moved = current.trigger_at != todo.remind_at
            if moved or (not waiting and todo.remind_at > datetime.now(timezone.utc)):
                change = ReminderUpdateRequest(title=todo.title, trigger_at=todo.remind_at)
            else:
                change = ReminderUpdateRequest(title=todo.title)
            self._reminders.update_reminder(current.id, change)

    def _save(self, todo: TodoResponse, *more: TodoResponse) -> TodoResponse:
        todo.updated_at = datetime.now(timezone.utc)
        self._repo.save(todo, *more)
        self._notifier.changed("todo", todo.id)
        return todo


todo_service = TodoService(SqliteTodoRepository(settings.MEMORY_DB_PATH))
