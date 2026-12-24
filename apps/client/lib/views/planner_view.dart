import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/todo.dart';
import 'package:personal_ai_assistant_apps/services/notes_controller.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_nav_button.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_editor.dart';

enum PlannerSection {
  today('Today', Icons.today_rounded),
  upcoming('Upcoming', Icons.date_range_rounded),
  tasks('All tasks', Icons.checklist_rounded),
  reminders('Reminders', Icons.alarm_rounded),
  completed('Completed', Icons.task_alt_rounded),
  trash('Trash', Icons.delete_outline_rounded);

  final String label;
  final IconData icon;

  const PlannerSection(this.label, this.icon);
}

/// One row of the page: a task or a reminder.
class _Entry {
  final TodoItem? todo;
  final ReminderItem? reminder;

  const _Entry.todo(TodoItem this.todo) : reminder = null;
  const _Entry.reminder(ReminderItem this.reminder) : todo = null;

  DateTime? get time => todo == null ? reminder!.triggerAt : todo!.plannedAt;
  String get searchText => '${todo?.title ?? reminder!.title}\n${todo?.notes ?? reminder!.description ?? ''}'.toLowerCase();
}

/// The Tasks & Reminders page.
class PlannerView extends StatefulWidget {
  final PlannerController planner;

  /// The notes that tasks and reminders can belong to.
  final NotesController? notes;
  final ValueChanged<String>? onOpenNote;

  const PlannerView({super.key, required this.planner, this.notes, this.onOpenNote});

  @override
  State<PlannerView> createState() => _PlannerViewState();
}

class _PlannerViewState extends State<PlannerView> {
  static const _fieldText = TextStyle(color: HudColors.text, fontSize: 14);
  static const _fieldPadding = EdgeInsets.symmetric(horizontal: 12, vertical: 11);

  final _quickAdd = TextEditingController();
  final _quickAddFocus = FocusNode();
  final _search = TextEditingController();
  PlannerSection _section = PlannerSection.today;

  /// Set while the page shows one list of tasks instead of a section.
  String? _listName;

  PlannerController get _planner => widget.planner;

  @override
  void initState() {
    super.initState();
    _planner.refresh();
  }

  @override
  void dispose() {
    _quickAdd.dispose();
    _quickAddFocus.dispose();
    _search.dispose();
    super.dispose();
  }

  // ---------------------------------------------------------------- content

  /// Dated entries of tasks and reminders. A reminder that belongs to an open task is shown through the task.
  List<_Entry> get _dated {
    final open = {for (final t in _planner.openTodos) t.id};
    return [
      for (final t in _planner.openTodos)
        if (t.plannedAt != null) _Entry.todo(t),
      for (final r in _planner.openReminders)
        if (!open.contains(r.todoId)) _Entry.reminder(r),
    ]..sort((a, b) => a.time!.compareTo(b.time!));
  }

  List<_Entry> _entriesOf(PlannerSection section) {
    final now = DateTime.now();
    switch (section) {
      case PlannerSection.today:
        return _dated.where((e) => daysFromToday(e.time!, now) <= 0).toList();
      case PlannerSection.upcoming:
        return _dated.where((e) => daysFromToday(e.time!, now) > 0).toList();
      case PlannerSection.tasks:
        return _planner.openTodos.map(_Entry.todo).toList();
      case PlannerSection.reminders:
        return _planner.openReminders.map(_Entry.reminder).toList();
      case PlannerSection.completed:
        return [
          ..._planner.todos.where((t) => t.isDone).map(_Entry.todo),
          ..._planner.reminders.reversed.where((r) => r.isDismissed && r.todoId == null).map(_Entry.reminder),
        ];
      case PlannerSection.trash:
        return [
          ..._planner.deletedTodos.map(_Entry.todo),
          ..._planner.reminders.reversed.where((r) => r.isDeleted && r.todoId == null).map(_Entry.reminder),
        ];
    }
  }

  List<_Entry> get _visible {
    final entries = _listName == null
        ? _entriesOf(_section)
        : _planner.openTodos.where((t) => t.listName == _listName).map(_Entry.todo).toList();
    final wanted = _search.text.trim().toLowerCase();
    return wanted.isEmpty ? entries : entries.where((e) => e.searchText.contains(wanted)).toList();
  }

  String _groupOf(_Entry entry) {
    if (_listName == null && (_section == PlannerSection.completed || _section == PlannerSection.trash)) {
      return entry.todo != null ? 'Tasks' : 'Reminders';
    }
    final now = DateTime.now();
    final time = entry.time;
    if (time == null) return 'No date';
    final late = entry.todo?.isOverdue(now) ?? (entry.reminder!.isDue);
    return late ? 'Overdue' : dayLabel(time, now);
  }

  // ---------------------------------------------------------------- actions

  Future<void> _addQuickly() async {
    final title = _quickAdd.text.trim();
    if (title.isEmpty) return;
    final now = DateTime.now();
    final forToday = _listName == null && _section == PlannerSection.today;
    final added = await _planner.addTodo({
      'title': title,
      'list_name': _listName ?? 'Inbox',
      if (forToday) 'due_at': DateTime(now.year, now.month, now.day).toUtc().toIso8601String(),
      if (forToday) 'all_day': true,
    });
    if (!mounted) return;
    if (added) _quickAdd.clear();
    _quickAddFocus.requestFocus();
    _report(added, null);
  }

  /// Tells the user what went wrong, or offers to take the action back.
  void _report(bool worked, String? message, {Future<bool> Function()? undo}) {
    if (!mounted || (worked && message == null)) return;
    ScaffoldMessenger.of(context)
      ..clearSnackBars()
      ..showSnackBar(
        SnackBar(
          behavior: SnackBarBehavior.floating,
          width: 420,
          persist: false,
          content: Text(worked ? message! : _planner.error ?? 'That did not work.'),
          action: worked && undo != null ? SnackBarAction(label: 'Undo', onPressed: undo) : null,
        ),
      );
  }

  Future<void> _tick(_Entry entry) async {
    final todo = entry.todo;
    if (todo == null) {
      final reminder = entry.reminder!;
      // Going on to the next time of a repeating reminder cannot be taken back.
      final undo = reminder.repeat == null && reminder.todoId == null ? () => _planner.restoreReminder(reminder.id) : null;
      _report(await _planner.finishReminder(reminder), 'Reminder done', undo: undo);
    } else if (todo.isOpen) {
      final undo = todo.repeat == null ? () => _planner.reopenTodo(todo.id) : null;
      _report(await _planner.completeTodo(todo.id), todo.repeat == null ? 'Task done' : 'Done. The next one is planned.', undo: undo);
    } else {
      _report(await _planner.reopenTodo(todo.id), null);
    }
  }

  Future<void> _delete(_Entry entry) async {
    final todo = entry.todo;
    if (todo != null) {
      _report(await _planner.deleteTodo(todo.id), 'Task moved to the trash', undo: () => _planner.restoreTodo(todo.id));
    } else {
      final id = entry.reminder!.id;
      _report(await _planner.deleteReminder(id), 'Reminder moved to the trash', undo: () => _planner.restoreReminder(id));
    }
  }

  Future<void> _restore(_Entry entry) async {
    final todo = entry.todo;
    _report(todo != null ? await _planner.restoreTodo(todo.id) : await _planner.restoreReminder(entry.reminder!.id), 'Restored');
  }

  void _edit(_Entry entry) {
    if (entry.todo != null) {
      showTodoEditor(context, _planner, todo: entry.todo, notes: widget.notes);
    } else {
      showReminderEditor(context, _planner, reminder: entry.reminder, notes: widget.notes);
    }
  }

  String? _noteId(_Entry entry) => entry.todo?.noteId ?? (entry.reminder == null ? null : _planner.noteOf(entry.reminder!));

  String? _noteName(_Entry entry) => widget.onOpenNote == null || _noteId(entry) == null ? null : widget.notes?.names[_noteId(entry)];

  // ---------------------------------------------------------------- layout

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: Listenable.merge([_planner, _search, widget.notes]),
      builder: (context, _) => LayoutBuilder(
        builder: (context, box) {
          final page = _buildPage(narrow: box.maxWidth < 620);
          if (box.maxWidth < 620) {
            return Column(
              children: [
                SizedBox(height: 44, child: ListView(scrollDirection: Axis.horizontal, children: _navigation(compact: true))),
                Expanded(child: page),
              ],
            );
          }
          return Row(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              SizedBox(width: 188, child: ListView(padding: const EdgeInsets.all(10), children: _navigation(compact: false))),
              Container(width: 1, color: HudColors.lineSoft),
              Expanded(child: page),
            ],
          );
        },
      ),
    );
  }

  List<Widget> _navigation({required bool compact}) {
    final lists = _planner.listNames..sort();
    return [
      for (final s in PlannerSection.values)
        HudNavButton(
          key: Key('planner-${s.name}'),
          icon: s.icon,
          label: s.label,
          count: s == PlannerSection.completed || s == PlannerSection.trash ? 0 : _entriesOf(s).length,
          selected: _listName == null && _section == s,
          compact: compact,
          onTap: () => setState(() {
            _section = s;
            _listName = null;
          }),
        ),
      if (!compact)
        Padding(
          padding: const EdgeInsets.fromLTRB(10, 16, 10, 6),
          child: Text('LISTS', style: HudText.label(color: HudColors.textDim, size: 10)),
        ),
      for (final name in lists)
        HudNavButton(
          icon: Icons.label_outline_rounded,
          label: name,
          count: _planner.openTodos.where((t) => t.listName == name).length,
          selected: _listName == name,
          compact: compact,
          onTap: () => setState(() => _listName = name),
        ),
    ];
  }

  Widget _buildPage({required bool narrow}) {
    final entries = _visible;
    final canAdd = _listName != null || (_section != PlannerSection.completed && _section != PlannerSection.trash);
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  key: const Key('planner-search'),
                  controller: _search,
                  style: _fieldText,
                  decoration: InputDecoration(
                    isDense: true,
                    contentPadding: _fieldPadding,
                    border: const OutlineInputBorder(),
                    hintText: 'Search ${(_listName ?? _section.label).toLowerCase()}',
                    prefixIcon: const Icon(Icons.search_rounded, size: 18),
                    suffixIcon: _search.text.isEmpty
                        ? null
                        : IconButton(tooltip: 'Clear search', icon: const Icon(Icons.close_rounded, size: 16), onPressed: _search.clear),
                  ),
                ),
              ),
              const SizedBox(width: 10),
              if (narrow) ...[
                HudIconButton(
                  icon: Icons.alarm_add_rounded,
                  tooltip: 'New reminder',
                  color: HudColors.amber,
                  onTap: () => showReminderEditor(context, _planner, notes: widget.notes),
                ),
                HudIconButton(
                  icon: Icons.add_task_rounded,
                  tooltip: 'New task',
                  color: HudColors.teal,
                  onTap: () => showTodoEditor(context, _planner, listName: _listName, notes: widget.notes),
                ),
              ] else ...[
                OutlinedButton.icon(
                  icon: const Icon(Icons.alarm_add_rounded, size: 16),
                  label: const Text('New reminder'),
                  onPressed: () => showReminderEditor(context, _planner, notes: widget.notes),
                ),
                const SizedBox(width: 8),
                FilledButton.icon(
                  icon: const Icon(Icons.add_task_rounded, size: 16),
                  label: const Text('New task'),
                  onPressed: () => showTodoEditor(context, _planner, listName: _listName, notes: widget.notes),
                ),
              ],
            ],
          ),
        ),
        if (canAdd && _section != PlannerSection.reminders || _listName != null)
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 2, 16, 6),
            child: TextField(
              key: const Key('planner-quick-add'),
              controller: _quickAdd,
              focusNode: _quickAddFocus,
              maxLength: 200,
              style: _fieldText,
              decoration: InputDecoration(
                isDense: true,
                contentPadding: _fieldPadding,
                border: const OutlineInputBorder(),
                counterText: '',
                hintText: _listName == null && _section == PlannerSection.today
                    ? 'Add a task for today and press Enter'
                    : 'Add a task and press Enter',
                prefixIcon: const Icon(Icons.add_rounded, size: 18, color: HudColors.teal),
              ),
              onSubmitted: (_) => _addQuickly(),
            ),
          ),
        Expanded(child: entries.isEmpty ? _buildEmpty() : _buildList(entries)),
      ],
    );
  }

  Widget _buildEmpty() {
    final String text;
    if (!_planner.isLoaded) {
      text = 'Tasks and reminders cannot be loaded. Check that the services are running.';
    } else if (_search.text.trim().isNotEmpty) {
      text = 'Nothing here matches "${_search.text.trim()}".';
    } else {
      text = _listName != null
          ? 'No open tasks in this list.'
          : const {
              PlannerSection.today: 'Nothing left for today.',
              PlannerSection.upcoming: 'Nothing planned for the coming days.',
              PlannerSection.tasks: 'No open tasks.',
              PlannerSection.reminders: 'No reminders set.',
              PlannerSection.completed: 'Finished tasks and reminders appear here.',
              PlannerSection.trash: 'The trash is empty.',
            }[_section]!;
    }
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(24),
        child: Text(text, textAlign: TextAlign.center, style: const TextStyle(color: HudColors.textDim, fontSize: 13.5)),
      ),
    );
  }

  Widget _buildList(List<_Entry> entries) {
    final groups = <String, List<_Entry>>{};
    for (final entry in entries) {
      groups.putIfAbsent(_groupOf(entry), () => []).add(entry);
    }
    final rows = [
      for (final MapEntry(:key, :value) in groups.entries) ...[
        _GroupHeading(key, value.length, isLate: key == 'Overdue'),
        for (final entry in value)
          _EntryRow(
            key: ValueKey(entry.todo?.id ?? entry.reminder!.id),
            entry: entry,
            isTrash: entry.todo?.status == 'deleted' || (entry.reminder?.isDeleted ?? false),
            showDay: key == 'Overdue' || key == 'Tasks' || key == 'Reminders',
            showList: _listName == null,
            noteName: _noteName(entry),
            onOpenNote: () => widget.onOpenNote?.call(_noteId(entry)!),
            onTick: () => _tick(entry),
            onEdit: () => _edit(entry),
            onDelete: () => _delete(entry),
            onRestore: () => _restore(entry),
            onSnooze: (wait) async => _report(await _planner.snoozeReminder(entry.reminder!.id, wait), null),
            onToggleStep: (i) async => _report(await _planner.toggleSubtask(entry.todo!, i), null),
          ),
      ],
    ];
    return ListView.builder(
      padding: const EdgeInsets.fromLTRB(16, 0, 16, 16),
      itemCount: rows.length,
      itemBuilder: (_, i) => rows[i],
    );
  }
}

class _GroupHeading extends StatelessWidget {
  final String label;
  final int count;
  final bool isLate;

  const _GroupHeading(this.label, this.count, {this.isLate = false});

  @override
  Widget build(BuildContext context) => Padding(
        padding: const EdgeInsets.fromLTRB(2, 14, 2, 6),
        child: Text(
          '$label  $count',
          style: TextStyle(color: isLate ? HudColors.red : HudColors.textDim, fontSize: 12.5, fontWeight: FontWeight.w600),
        ),
      );
}

class _EntryRow extends StatelessWidget {
  final _Entry entry;
  final bool isTrash;
  final bool showDay;
  final bool showList;

  /// The note this entry belongs to, when it can be opened.
  final String? noteName;
  final VoidCallback onOpenNote;
  final VoidCallback onTick;
  final VoidCallback onEdit;
  final VoidCallback onDelete;
  final VoidCallback onRestore;
  final ValueChanged<Duration> onSnooze;
  final ValueChanged<int> onToggleStep;

  const _EntryRow({
    super.key,
    required this.entry,
    required this.isTrash,
    required this.showDay,
    required this.showList,
    required this.noteName,
    required this.onOpenNote,
    required this.onTick,
    required this.onEdit,
    required this.onDelete,
    required this.onRestore,
    required this.onSnooze,
    required this.onToggleStep,
  });

  static const _priorityColors = {TodoPriority.urgent: HudColors.red, TodoPriority.high: HudColors.amber, TodoPriority.low: HudColors.steel};

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    final todo = entry.todo;
    final reminder = entry.reminder;
    final isOpen = !isTrash && (todo?.isOpen ?? reminder!.isOpen);
    final isLate = todo?.isOverdue(now) ?? reminder!.isDue;
    final notes = todo?.notes ?? (reminder!.description == reminder.title ? '' : reminder.description ?? '');

    return Container(
      decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: HudColors.lineSoft))),
      child: InkWell(
        onTap: isOpen ? onEdit : null,
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 6),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              SizedBox(width: 40, child: _leading(isOpen)),
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(
                        todo?.title ?? reminder!.title,
                        style: TextStyle(
                          color: isOpen ? HudColors.text : HudColors.textDim,
                          fontSize: 14,
                          fontWeight: FontWeight.w500,
                          decoration: (todo?.isDone ?? false) ? TextDecoration.lineThrough : null,
                        ),
                      ),
                      if (notes.isNotEmpty)
                        Text(notes, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(color: HudColors.textDim, fontSize: 12.5)),
                      _details(now, isLate && isOpen),
                      if (todo != null && isOpen)
                        for (final (i, step) in todo.subtasks.indexed) _stepRow(i, step),
                    ],
                  ),
                ),
              ),
              if (isTrash)
                TextButton(onPressed: onRestore, child: const Text('Restore'))
              else ...[
                if (reminder != null && isOpen) _snoozeMenu(),
                if (!isOpen && reminder != null) TextButton(onPressed: onEdit, child: const Text('Set again')),
                HudIconButton(icon: Icons.delete_outline_rounded, tooltip: 'Delete', onTap: onDelete),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _leading(bool isOpen) {
    final todo = entry.todo;
    if (isTrash) {
      return Padding(
        padding: const EdgeInsets.only(top: 7),
        child: Icon(todo == null ? Icons.alarm_rounded : Icons.check_box_outline_blank_rounded, size: 18, color: HudColors.textDim),
      );
    }
    if (todo != null) {
      return Checkbox(
        value: todo.isDone,
        semanticLabel: todo.isDone ? 'Open again: ${todo.title}' : 'Done: ${todo.title}',
        side: BorderSide(color: _priorityColors[todo.priority] ?? HudColors.textDim, width: 1.6),
        onChanged: (_) => onTick(),
      );
    }
    final isDue = entry.reminder!.isDue;
    return IconButton(
      tooltip: isOpen ? 'Mark as done' : null,
      icon: Icon(
        isDue ? Icons.notifications_active_rounded : Icons.alarm_rounded,
        size: 18,
        color: isDue ? HudColors.amber : (isOpen ? HudColors.teal : HudColors.textDim),
      ),
      onPressed: isOpen ? onTick : null,
    );
  }

  Widget _details(DateTime now, bool isLate) {
    final todo = entry.todo;
    final repeat = todo?.repeat ?? entry.reminder?.repeat;
    // A task without a due time shows its reminder time next to the bell only.
    final time = todo == null ? entry.time : todo.dueAt;
    final allDay = todo?.allDay ?? false;
    final doneSteps = todo?.subtasks.where((s) => s.done).length ?? 0;
    final parts = <(IconData?, String, Color)>[
      if (time != null && (showDay || !allDay))
        (null, showDay ? whenLabel(time, now, allDay: allDay) : clockLabel(time), isLate ? HudColors.red : HudColors.tealSoft),
      if (repeat != null) (Icons.repeat_rounded, repeat.label, HudColors.textDim),
      if (todo?.remindAt != null) (Icons.notifications_none_rounded, whenLabel(todo!.remindAt!, now), HudColors.textDim),
      if (todo != null && _priorityColors.containsKey(todo.priority))
        (Icons.flag_rounded, '${todo.priority.name[0].toUpperCase()}${todo.priority.name.substring(1)}', _priorityColors[todo.priority]!),
      if (todo != null && showList && todo.listName != 'Inbox') (Icons.label_outline_rounded, todo.listName, HudColors.textDim),
      if (todo != null && todo.subtasks.isNotEmpty) (Icons.checklist_rounded, '$doneSteps of ${todo.subtasks.length}', HudColors.textDim),
      if (entry.reminder?.todoId != null) (Icons.link_rounded, 'From a task', HudColors.textDim),
    ];
    if (parts.isEmpty && noteName == null) return const SizedBox(height: 4);
    return Padding(
      padding: const EdgeInsets.only(top: 3, bottom: 3),
      child: Wrap(
        spacing: 12,
        runSpacing: 2,
        children: [
          for (final (icon, text, color) in parts)
            Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                if (icon != null) ...[Icon(icon, size: 13, color: color), const SizedBox(width: 4)],
                Flexible(child: Text(text, style: TextStyle(color: color, fontSize: 12))),
              ],
            ),
          if (noteName != null)
            Tooltip(
              message: 'Open the note',
              child: InkWell(
                onTap: onOpenNote,
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Icon(Icons.sticky_note_2_outlined, size: 13, color: HudColors.sky),
                    const SizedBox(width: 4),
                    Flexible(child: Text(noteName!, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: HudColors.sky, fontSize: 12))),
                  ],
                ),
              ),
            ),
        ],
      ),
    );
  }

  Widget _stepRow(int index, Subtask step) => InkWell(
        onTap: () => onToggleStep(index),
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 3),
          child: Row(
            children: [
              Icon(step.done ? Icons.check_circle_rounded : Icons.radio_button_unchecked_rounded, size: 15, color: step.done ? HudColors.teal : HudColors.textDim),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  step.title,
                  style: TextStyle(
                    color: step.done ? HudColors.textDim : HudColors.text,
                    fontSize: 12.5,
                    decoration: step.done ? TextDecoration.lineThrough : null,
                  ),
                ),
              ),
            ],
          ),
        ),
      );

  Widget _snoozeMenu() {
    final now = DateTime.now();
    final choices = {
      '10 minutes': const Duration(minutes: 10),
      '1 hour': const Duration(hours: 1),
      '3 hours': const Duration(hours: 3),
      'Tomorrow 9 AM': DateTime(now.year, now.month, now.day + 1, 9).difference(now),
    };
    return PopupMenuButton<Duration>(
      tooltip: 'Remind me later',
      icon: const Icon(Icons.snooze_rounded, size: 16, color: HudColors.textDim),
      onSelected: onSnooze,
      itemBuilder: (_) => [for (final MapEntry(:key, :value) in choices.entries) PopupMenuItem(value: value, child: Text(key))],
    );
  }
}
