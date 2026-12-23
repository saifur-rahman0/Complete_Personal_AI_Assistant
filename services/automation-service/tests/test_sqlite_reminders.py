from datetime import datetime, timedelta, timezone

from automation_service.domain.scheduler import ReminderScheduler
from automation_service.repository.sqlite_reminders import SqliteReminderRepository
from contracts.reminders.models import ReminderCreateRequest, ReminderStatus

DHAKA = timezone(timedelta(hours=6))


def test_reminder_missed_while_offline_fires_once_after_restart(tmp_path):
    db = str(tmp_path / "rem.db")
    trigger = datetime(2026, 12, 25, 9, 0, tzinfo=DHAKA)  # 03:00 UTC
    created = ReminderScheduler(SqliteReminderRepository(db)).create_reminder(
        ReminderCreateRequest(title="Meeting", trigger_at=trigger)
    )

    scheduler = ReminderScheduler(SqliteReminderRepository(db))
    assert scheduler.check_due_reminders(datetime(2026, 12, 25, 2, 59, tzinfo=timezone.utc)) == []
    due = scheduler.check_due_reminders(datetime(2026, 12, 25, 3, 0, tzinfo=timezone.utc))
    assert [r.id for r in due] == [created.id]
    assert scheduler.repo.get(created.id).status == ReminderStatus.DUE

    scheduler.dismiss_reminder(created.id)
    assert ReminderScheduler(SqliteReminderRepository(db)).check_due_reminders(
        datetime(2026, 12, 26, tzinfo=timezone.utc)
    ) == []
