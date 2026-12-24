from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest

from automation_service.domain.repeat import next_occurrence
from automation_service.domain.scheduler import ReminderScheduler
from automation_service.domain.todos import TodoService
from automation_service.main import app
from automation_service.repository.sqlite_reminders import SqliteReminderRepository
from automation_service.repository.sqlite_todos import SqliteTodoRepository
from contracts.reminders.models import (
    ReminderCreateRequest,
    ReminderSnoozeRequest,
    ReminderStatus,
    ReminderUpdateRequest,
    RepeatRule,
)
from contracts.todos.models import Subtask, TodoCreateRequest, TodoPriority, TodoStatus, TodoUpdateRequest

DHAKA = timezone(timedelta(hours=6))


class FakeNotifier:
    def __init__(self) -> None:
        self.rang: list[str] = []
        self.changes: list[tuple[str, str]] = []

    def changed(self, kind: str, item_id: str) -> None:
        self.changes.append((kind, item_id))

    def reminder_due(self, reminder) -> None:
        self.rang.append(reminder.title)


@pytest.fixture
def notifier() -> FakeNotifier:
    return FakeNotifier()


@pytest.fixture
def reminders(tmp_path, notifier) -> ReminderScheduler:
    return ReminderScheduler(SqliteReminderRepository(str(tmp_path / "plan.db")), notifier)


@pytest.fixture
def todos(tmp_path, reminders, notifier) -> TodoService:
    return TodoService(SqliteTodoRepository(str(tmp_path / "plan.db")), reminders, notifier)


def local(*parts: int) -> datetime:
    return datetime(*parts, tzinfo=DHAKA)


@pytest.mark.parametrize(
    ("anchor", "rule", "after", "expected"),
    [
        (local(2026, 12, 23, 9), {"frequency": "daily"}, local(2026, 12, 23, 9), local(2026, 12, 24, 9)),
        (local(2020, 1, 1, 9), {"frequency": "daily", "interval": 2}, local(2026, 12, 23, 9), local(2026, 12, 25, 9)),
        (local(2026, 12, 23, 9), {"frequency": "hourly", "interval": 2}, local(2026, 12, 23, 12), local(2026, 12, 23, 13)),
        # 24 December 2026 is a Thursday: the working week goes on on Sunday.
        (local(2026, 12, 24, 9), {"frequency": "weekdays"}, local(2026, 12, 24, 9), local(2026, 12, 27, 9)),
        (local(2026, 12, 23, 9), {"frequency": "weekly", "weekdays": [0, 2]}, local(2026, 12, 23, 9), local(2026, 12, 28, 9)),
        (local(2026, 12, 23, 9), {"frequency": "weekly", "interval": 2}, local(2026, 12, 23, 9), local(2027, 1, 6, 9)),
        (local(2027, 1, 31, 9), {"frequency": "monthly"}, local(2027, 1, 31, 9), local(2027, 2, 28, 9)),
        (local(2027, 1, 31, 9), {"frequency": "monthly"}, local(2027, 2, 28, 9), local(2027, 3, 31, 9)),
        (local(2028, 2, 29, 9), {"frequency": "yearly"}, local(2028, 2, 29, 9), local(2029, 2, 28, 9)),
        (local(2026, 12, 23, 9), {"frequency": "daily", "until": local(2026, 12, 24, 8)}, local(2026, 12, 23, 9), None),
    ],
)
def test_next_occurrence(anchor, rule, after, expected):
    assert next_occurrence(anchor, RepeatRule(**rule), after, tz=DHAKA) == expected


def test_repeating_reminder_goes_on_after_it_is_answered_or_ignored(reminders, notifier):
    start = datetime.now(timezone.utc) - timedelta(days=2, minutes=5)
    made = reminders.create_reminder(
        ReminderCreateRequest(title="Medicine", trigger_at=start, repeat=RepeatRule(frequency="daily"))
    )
    reminders.check_due_reminders(start)
    reminders.check_due_reminders(start + timedelta(hours=1))
    assert notifier.rang == ["Medicine"]  # once per occurrence

    reminders.check_due_reminders()  # two days without an answer: only the newest one rings
    assert notifier.rang == ["Medicine", "Medicine"]
    assert reminders.repo.get(made.id).trigger_at == start + timedelta(days=2)

    done = reminders.dismiss_reminder(made.id)
    assert done.status == ReminderStatus.PENDING
    assert done.trigger_at == start + timedelta(days=3)


def test_snooze_edit_delete_and_restore_a_reminder(reminders, notifier):
    now = datetime.now(timezone.utc)
    made = reminders.create_reminder(ReminderCreateRequest(title="Call", trigger_at=now - timedelta(minutes=1)))
    reminders.check_due_reminders()

    later = reminders.snooze_reminder(made.id, ReminderSnoozeRequest(minutes=10))
    assert later.status == ReminderStatus.PENDING and later.trigger_at > now + timedelta(minutes=9)
    reminders.check_due_reminders(now + timedelta(minutes=11))
    assert notifier.rang == ["Call", "Call"]

    with pytest.raises(ValueError):
        reminders.snooze_reminder(made.id, ReminderSnoozeRequest(until=now - timedelta(hours=1)))

    moved = reminders.update_reminder(made.id, ReminderUpdateRequest(title="Call Rahim", trigger_at=now + timedelta(days=1)))
    assert (moved.title, moved.status) == ("Call Rahim", ReminderStatus.PENDING)

    reminders.cancel_reminder(made.id)
    assert reminders.check_due_reminders(now + timedelta(days=2)) == []
    assert reminders.restore_reminder(made.id).status == ReminderStatus.PENDING


def test_task_with_a_reminder_keeps_both_in_step(todos, reminders):
    tomorrow = datetime.now(timezone.utc) + timedelta(days=1)
    todo = todos.create(TodoCreateRequest(title="Pay the bill", due_at=tomorrow, remind_at=tomorrow))
    reminder = reminders.repo.get(todo.reminder_id)
    assert (reminder.title, reminder.metadata) == ("Pay the bill", {"todo_id": todo.id})

    todos.update(todo.id, TodoUpdateRequest(title="Pay the gas bill", remind_at=tomorrow - timedelta(hours=1)))
    reminder = reminders.repo.get(todo.reminder_id)
    assert (reminder.title, reminder.trigger_at) == ("Pay the gas bill", tomorrow - timedelta(hours=1))

    assert todos.complete(todo.id).status == TodoStatus.DONE
    assert reminders.repo.get(todo.reminder_id).status == ReminderStatus.DISMISSED
    todos.reopen(todo.id)
    assert reminders.repo.get(todo.reminder_id).status == ReminderStatus.PENDING
    todos.delete(todo.id)
    assert reminders.repo.get(todo.reminder_id).status == ReminderStatus.CANCELLED
    assert todos.list() == []
    todos.restore(todo.id)
    assert reminders.repo.get(todo.reminder_id).status == ReminderStatus.PENDING

    old_reminder = todo.reminder_id
    assert todos.update(todo.id, TodoUpdateRequest(remind_at=None)).reminder_id is None
    assert reminders.repo.get(old_reminder).status == ReminderStatus.CANCELLED


def test_repeating_task_leaves_a_finished_copy_and_moves_on(todos, reminders):
    due = datetime.now(timezone.utc) + timedelta(hours=3)
    todo = todos.create(
        TodoCreateRequest(
            title="Backup", due_at=due, remind_at=due - timedelta(hours=1), repeat=RepeatRule(frequency="daily"),
            subtasks=[Subtask(title="Photos", done=True)],
        )
    )
    todos.complete(todo.id)

    [still_open] = todos.list(TodoStatus.OPEN)
    [finished] = todos.list(TodoStatus.DONE)
    assert (still_open.id, still_open.due_at) == (todo.id, due + timedelta(days=1))
    assert still_open.subtasks[0].done is False and finished.subtasks[0].done is True
    assert reminders.repo.get(still_open.reminder_id).trigger_at == due + timedelta(hours=23)


def test_open_tasks_are_sorted_by_date_then_priority(todos):
    due = datetime.now(timezone.utc) + timedelta(days=1)
    todos.create(TodoCreateRequest(title="no date, urgent", priority=TodoPriority.URGENT))
    todos.create(TodoCreateRequest(title="tomorrow", due_at=due, list_name="Office"))
    todos.create(TodoCreateRequest(title="no date, low", priority=TodoPriority.LOW))
    assert [t.title for t in todos.list()] == ["tomorrow", "no date, urgent", "no date, low"]
    assert [t.title for t in todos.list(list_name="office")] == ["tomorrow"]
    assert [t.title for t in todos.list(text="LOW")] == ["no date, low"]
    todos.create(TodoCreateRequest(title="only a reminder", remind_at=due - timedelta(hours=1)))
    assert [t.title for t in todos.list()][:2] == ["only a reminder", "tomorrow"]


def test_todo_api():
    client = TestClient(app)
    made = client.post("/api/v1/todos", json={"title": "বাজার করা", "priority": "high"}).json()
    url = f"/api/v1/todos/{made['id']}"
    assert client.patch(url, json={"notes": "দুধ, ডিম"}).json()["notes"] == "দুধ, ডিম"
    assert client.post(f"{url}/complete").json()["status"] == "done"
    assert client.delete(url).json()["status"] == "deleted"
    assert made["id"] not in [t["id"] for t in client.get("/api/v1/todos").json()["items"]]
    assert client.post(f"{url}/restore").json()["status"] == "done"
    assert client.post("/api/v1/todos", json={"title": "x", "repeat": {"frequency": "daily"}}).status_code == 422
    assert client.post("/api/v1/todos/unknown/complete").status_code == 404


def test_tasks_and_reminders_belong_to_a_note(tmp_path, todos, reminders, notifier):
    from automation_service.domain.note_links import check_note, unlink_note
    from automation_service.domain.notes import NoteService
    from automation_service.repository.sqlite_notes import SqliteNoteRepository
    from contracts.notes.models import NoteCreateRequest

    notes = NoteService(SqliteNoteRepository(tmp_path / "notes.db"), notifier, embed_after_s=3600)
    note_id = notes.create(NoteCreateRequest(title="Trip")).id
    check_note(None, notes)
    check_note(note_id, notes)
    with pytest.raises(ValueError):
        check_note("unknown", notes)

    hotel = todos.create(TodoCreateRequest(title="Book the hotel", note_id=note_id))
    other = todos.create(TodoCreateRequest(title="Something else"))
    gone = todos.delete(todos.create(TodoCreateRequest(title="Not needed", note_id=note_id)).id)
    pack = reminders.create_reminder(ReminderCreateRequest(title="Pack", trigger_at=local(2030, 1, 1, 9), note_id=note_id))
    assert [t.id for t in todos.list(note_id=note_id)] == [hotel.id]
    assert todos.update(hotel.id, TodoUpdateRequest(title="Book a hotel")).note_id == note_id  # what is not sent stays

    assert unlink_note(note_id, todos, reminders) == 3
    assert [todos.get(t.id).note_id for t in (hotel, other, gone)] == [None, None, None]
    assert reminders.repo.get(pack.id).note_id is None and reminders.repo.get(pack.id).title == "Pack"
