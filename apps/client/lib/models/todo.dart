import 'package:personal_ai_assistant_apps/models/repeat_rule.dart';

enum TodoPriority { low, normal, high, urgent }

class Subtask {
  final String? id;
  final String title;
  final bool done;

  const Subtask({this.id, required this.title, this.done = false});

  factory Subtask.fromJson(Map<String, dynamic> json) =>
      Subtask(id: json['id'] as String?, title: json['title'] as String, done: json['done'] as bool? ?? false);

  Map<String, dynamic> toJson() => {if (id != null) 'id': id, 'title': title, 'done': done};

  Subtask copyWith({bool? done}) => Subtask(id: id, title: title, done: done ?? this.done);
}

/// One entry of the user's own to-do list. Work of the agents is a `TaskItem`.
class TodoItem {
  final String id;
  final String title;
  final String notes;
  final String status;
  final TodoPriority priority;
  final String listName;
  final DateTime? dueAt;
  final bool allDay;
  final DateTime? remindAt;
  final RepeatRule? repeat;
  final List<Subtask> subtasks;
  final DateTime? completedAt;

  /// The note this task belongs to.
  final String? noteId;

  const TodoItem({
    required this.id,
    required this.title,
    this.notes = '',
    this.status = 'open',
    this.priority = TodoPriority.normal,
    this.listName = 'Inbox',
    this.dueAt,
    this.allDay = false,
    this.remindAt,
    this.repeat,
    this.subtasks = const [],
    this.completedAt,
    this.noteId,
  });

  bool get isOpen => status == 'open';
  bool get isDone => status == 'done';

  /// The time the task belongs to: when it is due, or else when it reminds.
  DateTime? get plannedAt => dueAt ?? remindAt;

  /// A task for a whole day is late only when that day is over.
  bool isOverdue(DateTime now) {
    final due = dueAt?.toLocal();
    if (due == null || !isOpen) return false;
    return allDay ? DateTime(due.year, due.month, due.day + 1).isBefore(now) : due.isBefore(now);
  }

  factory TodoItem.fromJson(Map<String, dynamic> json) {
    DateTime? time(String key) => DateTime.tryParse(json[key] as String? ?? '');
    return TodoItem(
      id: json['id'] as String,
      title: json['title'] as String,
      notes: json['notes'] as String? ?? '',
      status: json['status'] as String? ?? 'open',
      priority: TodoPriority.values.asNameMap()[json['priority']] ?? TodoPriority.normal,
      listName: json['list_name'] as String? ?? 'Inbox',
      dueAt: time('due_at'),
      allDay: json['all_day'] as bool? ?? false,
      remindAt: time('remind_at'),
      repeat: RepeatRule.tryParse(json['repeat']),
      subtasks: ((json['subtasks'] as List<dynamic>?) ?? [])
          .map((s) => Subtask.fromJson(s as Map<String, dynamic>))
          .toList(),
      completedAt: time('completed_at'),
      noteId: json['note_id'] as String?,
    );
  }
}
