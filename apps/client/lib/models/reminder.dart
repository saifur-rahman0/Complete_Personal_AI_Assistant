import 'package:personal_ai_assistant_apps/models/repeat_rule.dart';

class ReminderItem {
  final String id;
  final String title;
  final String? description;
  final DateTime triggerAt;
  final String status;
  final String targetDevice;
  final RepeatRule? repeat;
  final Map<String, dynamic> metadata;
  final DateTime createdAt;

  /// The note this reminder belongs to.
  final String? noteId;

  ReminderItem({
    required this.id,
    required this.title,
    this.description,
    required this.triggerAt,
    required this.status,
    required this.targetDevice,
    this.repeat,
    this.metadata = const {},
    required this.createdAt,
    this.noteId,
  });

  bool get isDue => status.toLowerCase() == 'due';
  bool get isPending => status.toLowerCase() == 'pending';
  bool get isDismissed => status.toLowerCase() == 'dismissed';
  bool get isDeleted => status.toLowerCase() == 'cancelled';
  bool get isOpen => isDue || isPending;

  /// Set when the reminder belongs to a task of the to-do list.
  String? get todoId => metadata['todo_id'] as String?;

  /// Changes with every new ringing, so an answered alert does not come back but a later one does.
  String get ringKey => '$id@${triggerAt.millisecondsSinceEpoch}';

  factory ReminderItem.fromJson(Map<String, dynamic> json) {
    return ReminderItem(
      id: json['id'] as String,
      title: json['title'] as String,
      description: json['description'] as String?,
      triggerAt: DateTime.parse(json['trigger_at'] as String),
      status: (json['status'] as String?) ?? 'pending',
      targetDevice: (json['target_device'] as String?) ?? 'any',
      repeat: RepeatRule.tryParse(json['repeat']),
      metadata: (json['metadata'] as Map<String, dynamic>?) ?? {},
      createdAt: json['created_at'] != null
          ? DateTime.parse(json['created_at'] as String)
          : DateTime.now(),
      noteId: json['note_id'] as String?,
    );
  }
}
