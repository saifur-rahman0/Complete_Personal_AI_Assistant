import 'package:personal_ai_assistant_apps/models/approval.dart';
import 'package:personal_ai_assistant_apps/models/memory.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/models/todo.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';

enum TodayItemKind { approval, reminder, todo, failedTask, runningTask, memory }

/// One thing worth the user's attention right now, taken from their own data.
class TodayItem {
  final TodayItemKind kind;
  final String title;
  final String detail;

  const TodayItem({required this.kind, required this.title, required this.detail});
}

/// Picks the most urgent things first: waiting approvals, reminders of the next day, tasks due today, failed and running tasks.
/// Something the assistant remembers is only used to fill what is left.
List<TodayItem> pickTodayItems({
  required DateTime now,
  required List<ApprovalItem> approvals,
  required List<ReminderItem> reminders,
  List<TodoItem> todos = const [],
  required List<TaskItem> tasks,
  required List<MemoryEntryItem> memories,
  int limit = 3,
}) {
  final soon = reminders
      .where((r) => r.isDue || (r.isPending && r.triggerAt.isAfter(now) && r.triggerAt.difference(now).inHours < 24))
      .toList()
    ..sort((a, b) => a.triggerAt.compareTo(b.triggerAt));
  final dueTodos = todos.where((t) => t.isOpen && t.dueAt != null && daysFromToday(t.dueAt!, now) <= 0).toList()
    ..sort((a, b) => a.dueAt!.compareTo(b.dueAt!));
  final failed = tasks.where((t) => t.status.toLowerCase() == 'failed' && now.difference(t.updatedAt).inHours < 24);
  final running = tasks.where((t) => t.isRunning);
  final remembered = memories.where((m) => !m.archived && m.tier != 'archival').toList()
    ..sort((a, b) => b.importance.compareTo(a.importance));

  return [
    for (final a in approvals)
      TodayItem(kind: TodayItemKind.approval, title: a.description, detail: 'Waiting for your approval'),
    for (final r in soon)
      TodayItem(kind: TodayItemKind.reminder, title: r.title, detail: r.isDue ? 'Due now' : 'At ${clockLabel(r.triggerAt)}'),
    for (final t in dueTodos)
      TodayItem(
        kind: TodayItemKind.todo,
        title: t.title,
        detail: '${t.isOverdue(now) ? 'Overdue' : 'Due'}: ${whenLabel(t.dueAt!, now, allDay: t.allDay)}',
      ),
    for (final t in failed)
      TodayItem(kind: TodayItemKind.failedTask, title: t.title, detail: t.errorMessage ?? 'This task failed'),
    for (final t in running) TodayItem(kind: TodayItemKind.runningTask, title: t.title, detail: 'Working on it now'),
    for (final m in remembered) TodayItem(kind: TodayItemKind.memory, title: m.content, detail: 'From memory'),
  ].take(limit).toList();
}
