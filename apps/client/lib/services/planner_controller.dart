import 'dart:async';
import 'dart:convert';
import 'dart:io';

import 'package:flutter/foundation.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/todo.dart';

/// Sends one request to the planner part of the gateway, for example `('POST', 'todos', body: {...})`.
typedef PlannerRequest = Future<dynamic> Function(String method, String path, {Map<String, dynamic>? body});

/// The user's tasks and reminders as the service knows them. Every change goes to the service first.
class PlannerController extends ChangeNotifier {
  static const _defaultSnooze = Duration(minutes: 10);

  final PlannerRequest _request;
  final Set<String> _hiddenAlerts = {};
  Timer? _nextRing;
  bool _disposed = false;

  List<TodoItem> todos = [];
  List<TodoItem> deletedTodos = [];
  List<ReminderItem> reminders = [];
  bool isLoaded = false;

  /// Why the last action did not work, in words for the user. Null when all is well.
  String? error;

  PlannerController(this._request);

  List<TodoItem> get openTodos => todos.where((t) => t.isOpen).toList();
  List<ReminderItem> get openReminders =>
      reminders.where((r) => r.isOpen).toList()..sort((a, b) => a.triggerAt.compareTo(b.triggerAt));

  /// Reminders that are ringing and have not been answered or put aside.
  List<ReminderItem> get alerts => openReminders.where((r) => r.isDue && !_hiddenAlerts.contains(r.ringKey)).toList();

  List<String> get listNames => {'Inbox', for (final t in openTodos) t.listName}.toList();

  /// The note a reminder belongs to, by itself or through its task.
  String? noteOf(ReminderItem reminder) => reminder.noteId ?? todos.where((t) => t.id == reminder.todoId).firstOrNull?.noteId;

  List<TodoItem> openTodosOf(String? noteId) => [
        for (final t in openTodos)
          if (noteId != null && t.noteId == noteId) t,
      ];

  /// The open reminders of a note. Those of a task are left out: the task shows its own time.
  List<ReminderItem> openRemindersOf(String? noteId) => [
        for (final r in openReminders)
          if (noteId != null && r.noteId == noteId && r.todoId == null) r,
      ];

  Future<void> refresh() async {
    try {
      final answers = await Future.wait([
        _request('GET', 'todos'),
        _request('GET', 'todos?status=deleted'),
        _request('GET', 'reminders'),
      ]);
      List<T> read<T>(dynamic answer, T Function(Map<String, dynamic>) parse) =>
          (answer['items'] as List<dynamic>).map((i) => parse(i as Map<String, dynamic>)).toList();
      todos = read(answers[0], TodoItem.fromJson);
      deletedTodos = read(answers[1], TodoItem.fromJson);
      reminders = read(answers[2], ReminderItem.fromJson);
      isLoaded = true;
      _waitForNextRing();
    } catch (e) {
      // The page keeps what it had; the connection state is shown in the top bar.
      debugPrint('Planner refresh failed: $e');
    }
    if (!_disposed) notifyListeners();
  }

  /// The service announces due reminders itself. This also catches one when that message is lost.
  void _waitForNextRing() {
    _nextRing?.cancel();
    if (_disposed) return;
    final waiting = openReminders.where((r) => r.isPending);
    if (waiting.isEmpty) return;
    final wait = waiting.first.triggerAt.difference(DateTime.now()) + const Duration(seconds: 2);
    if (wait > const Duration(days: 1)) return;
    _nextRing = Timer(wait < const Duration(seconds: 2) ? const Duration(seconds: 2) : wait, refresh);
  }

  Future<bool> _change(String method, String path, {Map<String, dynamic>? body}) async {
    var worked = true;
    error = null;
    try {
      await _request(method, path, body: body);
    } catch (e) {
      error = serviceReason(e);
      worked = false;
    }
    await refresh();
    return worked;
  }

  Future<bool> addTodo(Map<String, dynamic> body) => _change('POST', 'todos', body: body);
  Future<bool> updateTodo(String id, Map<String, dynamic> changes) => _change('PATCH', 'todos/$id', body: changes);
  Future<bool> completeTodo(String id) => _change('POST', 'todos/$id/complete');
  Future<bool> reopenTodo(String id) => _change('POST', 'todos/$id/reopen');
  Future<bool> deleteTodo(String id) => _change('DELETE', 'todos/$id');
  Future<bool> restoreTodo(String id) => _change('POST', 'todos/$id/restore');

  Future<bool> toggleSubtask(TodoItem todo, int index) => updateTodo(todo.id, {
        'subtasks': [
          for (final (i, s) in todo.subtasks.indexed) (i == index ? s.copyWith(done: !s.done) : s).toJson(),
        ],
      });

  Future<bool> addReminder(Map<String, dynamic> body) => _change('POST', 'reminders', body: body);
  Future<bool> updateReminder(String id, Map<String, dynamic> changes) => _change('PATCH', 'reminders/$id', body: changes);
  Future<bool> deleteReminder(String id) => _change('DELETE', 'reminders/$id');
  Future<bool> restoreReminder(String id) => _change('POST', 'reminders/$id/restore');

  /// Answers a reminder. When it belongs to a task, "done" means the task is done.
  Future<bool> finishReminder(ReminderItem reminder) {
    final todoId = reminder.todoId;
    final hasOpenTodo = todoId != null && todos.any((t) => t.id == todoId && t.isOpen);
    return hasOpenTodo ? completeTodo(todoId) : _change('POST', 'reminders/${reminder.id}/dismiss');
  }

  Future<bool> snoozeReminder(String id, [Duration wait = _defaultSnooze]) =>
      _change('POST', 'reminders/$id/snooze', body: {'minutes': wait.inMinutes});

  /// Puts the alert away without answering it; the reminder stays in the list as due.
  void hideAlert(ReminderItem reminder) {
    _hiddenAlerts.add(reminder.ringKey);
    notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    _nextRing?.cancel();
    super.dispose();
  }
}

/// What the service said about a failed request, in words for the user.
String serviceReason(Object e) {
  if (e is HttpException) {
    try {
      final start = e.message.indexOf('{');
      final detail = (jsonDecode(e.message.substring(start)) as Map<String, dynamic>)['detail'];
      if (detail is String) return detail;
      if (detail is List && detail.isNotEmpty) return '${detail.first['msg']}';
    } catch (_) {
      // not JSON: use the general text
    }
  }
  return 'The change could not be saved. Check that the services are running.';
}
