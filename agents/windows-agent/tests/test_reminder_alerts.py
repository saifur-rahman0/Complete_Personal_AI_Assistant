from windows_agent.reminder_alerts import ReminderAlerts


def reminder(id_: str, trigger_at: str = "2026-12-24T03:00:00Z", device: str = "any") -> dict:
    return {"id": id_, "title": f"title {id_}", "trigger_at": trigger_at, "target_device": device}


def test_every_ringing_is_announced_once():
    due, shown = [reminder("a")], []
    alerts = ReminderAlerts(lambda: due, lambda title, text: shown.append((title, text)) or True, lambda: False)
    alerts.tick()
    alerts.tick()
    assert shown == [("Reminder", "title a")]

    due[:] = []  # snoozed
    alerts.tick()
    due[:] = [reminder("a", "2026-12-24T03:10:00Z"), reminder("b"), reminder("c", device="android")]
    alerts.tick()
    assert shown[1:] == [("2 reminders", "• title a\n• title b")]


def test_no_second_alert_while_the_user_is_in_the_app():
    alerts = ReminderAlerts(lambda: [reminder("a")], lambda *_: (_ for _ in ()).throw(AssertionError), lambda: True)
    assert alerts.tick() == 0
