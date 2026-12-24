import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/repeat_rule.dart';
import 'package:personal_ai_assistant_apps/models/todo.dart';
import 'package:personal_ai_assistant_apps/services/notes_controller.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_dialogs.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';

/// Opens the form for a new or an existing task.
Future<void> showTodoEditor(
  BuildContext context,
  PlannerController planner, {
  TodoItem? todo,
  String? listName,
  String? title,
  String? noteId,
  NotesController? notes,
}) =>
    showDialog<void>(
      context: context,
      builder: (_) => PlannerEditor(planner: planner, todo: todo, listName: listName, title: title, noteId: noteId, notes: notes, isReminder: false),
    );

/// Opens the form for a new or an existing reminder.
Future<void> showReminderEditor(
  BuildContext context,
  PlannerController planner, {
  ReminderItem? reminder,
  String? title,
  String? noteId,
  NotesController? notes,
}) =>
    showDialog<void>(
      context: context,
      builder: (_) => PlannerEditor(planner: planner, reminder: reminder, title: title, noteId: noteId, notes: notes, isReminder: true),
    );

class PlannerEditor extends StatefulWidget {
  final PlannerController planner;
  final TodoItem? todo;
  final ReminderItem? reminder;
  final String? listName;

  /// Filled in for a new item.
  final String? title;
  final String? noteId;

  /// The notes an item can belong to. Without them the form does not offer it.
  final NotesController? notes;
  final bool isReminder;

  const PlannerEditor({
    super.key,
    required this.planner,
    required this.isReminder,
    this.todo,
    this.reminder,
    this.listName,
    this.title,
    this.noteId,
    this.notes,
  });

  @override
  State<PlannerEditor> createState() => _PlannerEditorState();
}

class _PlannerEditorState extends State<PlannerEditor> {
  late final TextEditingController _title;
  late final TextEditingController _notes;
  late final TextEditingController _list;
  final _step = TextEditingController();
  final _stepFocus = FocusNode();
  late final Map<String, dynamic> _before;

  /// When the reminder rings, or when the task is due.
  DateTime? _time;
  bool _allDay = false;
  DateTime? _remindAt;
  RepeatRule? _repeat;
  TodoPriority _priority = TodoPriority.normal;
  List<Subtask> _steps = [];
  String? _noteId;
  bool _saving = false;
  String? _problem;

  bool get _isNew => widget.todo == null && widget.reminder == null;

  @override
  void initState() {
    super.initState();
    final todo = widget.todo;
    final reminder = widget.reminder;
    _title = TextEditingController(text: todo?.title ?? reminder?.title ?? widget.title);
    _notes = TextEditingController(text: todo?.notes ?? _reminderNotes(reminder));
    _list = TextEditingController(text: todo?.listName ?? widget.listName ?? 'Inbox');
    _time = (todo?.dueAt ?? reminder?.triggerAt)?.toLocal();
    if (widget.isReminder) _time ??= _inMinutes(10);
    _allDay = todo?.allDay ?? false;
    _remindAt = todo?.remindAt?.toLocal();
    _repeat = todo?.repeat ?? reminder?.repeat;
    _priority = todo?.priority ?? TodoPriority.normal;
    _steps = [...?todo?.subtasks];
    _noteId = todo?.noteId ?? reminder?.noteId ?? widget.noteId;
    _before = _values();
    // A finished reminder is opened to set it again, which needs a new time.
    if (reminder != null && !reminder.isOpen && !_time!.isAfter(DateTime.now())) _time = _inMinutes(10);
  }

  /// Reminders made by voice repeat their title as description, which is no note.
  static String _reminderNotes(ReminderItem? r) => r == null || r.description == r.title ? '' : r.description ?? '';

  static DateTime _inMinutes(int minutes) {
    final t = DateTime.now().add(Duration(minutes: minutes));
    return DateTime(t.year, t.month, t.day, t.hour, t.minute);
  }

  @override
  void dispose() {
    for (final c in [_title, _notes, _list, _step]) {
      c.dispose();
    }
    _stepFocus.dispose();
    super.dispose();
  }

  Map<String, dynamic> _values() {
    String? iso(DateTime? t) => t?.toUtc().toIso8601String();
    final notes = _notes.text.trim();
    if (widget.isReminder) {
      return {
        'title': _title.text.trim(),
        'description': notes.isEmpty ? null : notes,
        'trigger_at': iso(_time),
        'repeat': _repeat?.toJson(),
        'note_id': _noteId,
      };
    }
    return {
      'title': _title.text.trim(),
      'notes': notes,
      'list_name': _list.text.trim().isEmpty ? 'Inbox' : _list.text.trim(),
      'priority': _priority.name,
      'due_at': iso(_time),
      'all_day': _time != null && _allDay,
      'remind_at': iso(_remindAt),
      'repeat': _time == null ? null : _repeat?.toJson(),
      'subtasks': [for (final s in _steps) s.toJson()],
      'note_id': _noteId,
    };
  }

  /// Unchanged fields are left out: sending the time again would make a due reminder ring once more.
  Map<String, dynamic> _changes() {
    bool same(Object? a, Object? b) {
      if (a is Map && b is Map) return a.length == b.length && a.keys.every((k) => same(a[k], b[k]));
      if (a is List && b is List) return a.length == b.length && [for (var i = 0; i < a.length; i++) i].every((i) => same(a[i], b[i]));
      return a == b;
    }

    return Map.of(_values())..removeWhere((key, value) => same(value, _before[key]));
  }

  Future<void> _save() async {
    if (_title.text.trim().isEmpty) {
      setState(() => _problem = 'Give it a title first.');
      return;
    }
    if (widget.isReminder && _changes().containsKey('trigger_at') && !_time!.isAfter(DateTime.now())) {
      setState(() => _problem = 'That time has already passed.');
      return;
    }
    if (_step.text.trim().isNotEmpty) _addStep();
    setState(() {
      _saving = true;
      _problem = null;
    });
    final planner = widget.planner;
    final body = _isNew ? (_values()..removeWhere((_, v) => v == null)) : _changes();
    final id = widget.todo?.id ?? widget.reminder?.id;
    final bool saved;
    if (id != null && body.isEmpty) {
      saved = true;
    } else if (widget.isReminder) {
      saved = id == null ? await planner.addReminder(body) : await planner.updateReminder(id, body);
    } else {
      saved = id == null ? await planner.addTodo(body) : await planner.updateTodo(id, body);
    }
    if (!mounted) return;
    if (saved) {
      Navigator.pop(context);
    } else {
      setState(() {
        _saving = false;
        _problem = planner.error;
      });
    }
  }

  void _addStep() {
    final text = _step.text.trim();
    if (text.isEmpty) return;
    setState(() => _steps = [..._steps, Subtask(title: text)]);
    _step.clear();
    _stepFocus.requestFocus();
  }

  Future<DateTime?> _pick(DateTime? present, {bool dateOnly = false}) async {
    final now = DateTime.now();
    final start = present ?? DateTime(now.year, now.month, now.day, now.hour + 1);
    final date = await showDatePicker(
      context: context,
      initialDate: start,
      firstDate: start.isBefore(now) ? DateTime(start.year, start.month, start.day) : now,
      lastDate: DateTime(now.year + 20),
    );
    if (date == null || !mounted) return null;
    if (dateOnly) return date;
    final clock = await showTimePicker(context: context, initialTime: TimeOfDay.fromDateTime(start));
    if (clock == null) return null;
    return DateTime(date.year, date.month, date.day, clock.hour, clock.minute);
  }

  Future<void> _pickTime({bool dateOnly = false}) async {
    final picked = await _pick(_time, dateOnly: dateOnly);
    if (picked != null) _setTime(picked, allDay: dateOnly);
  }

  void _setTime(DateTime? time, {bool allDay = false}) => setState(() {
        final before = _time;
        // A reminder of the task moves along with its due time.
        if (time != null && before != null && _remindAt != null) _remindAt = _remindAt!.add(time.difference(before));
        _time = time;
        _allDay = allDay;
        if (time == null) _repeat = null;
      });

  @override
  Widget build(BuildContext context) {
    final kind = widget.isReminder ? 'reminder' : 'task';
    return AlertDialog(
      title: Text(_isNew ? 'New $kind' : 'Edit $kind', style: const TextStyle(color: HudColors.text, fontSize: 18)),
      content: SizedBox(
        width: 480,
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              TextField(
                key: const Key('planner-title'),
                controller: _title,
                autofocus: _isNew,
                maxLength: 200,
                decoration: InputDecoration(
                  labelText: widget.isReminder ? 'Remind me to' : 'What has to be done?',
                  counterText: '',
                ),
                onSubmitted: (_) => _save(),
              ),
              const SizedBox(height: 14),
              ..._timeSection(),
              if (!widget.isReminder && _time != null) ...[const SizedBox(height: 14), _remindSection()],
              if (_time != null) ...[const SizedBox(height: 14), _repeatSection()],
              if (!widget.isReminder) ...[
                const SizedBox(height: 14),
                _prioritySection(),
                const SizedBox(height: 10),
                _listSection(),
                const SizedBox(height: 14),
                ..._stepsSection(),
              ],
              const SizedBox(height: 10),
              TextField(
                controller: _notes,
                minLines: 1,
                maxLines: 4,
                decoration: const InputDecoration(labelText: 'Details'),
              ),
              if (widget.notes != null) ...[const SizedBox(height: 14), _noteSection(widget.notes!)],
              if (_problem != null)
                Padding(
                  padding: const EdgeInsets.only(top: 12),
                  child: Text(_problem!, style: const TextStyle(color: HudColors.red, fontSize: 13)),
                ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(onPressed: _saving ? null : () => Navigator.pop(context), child: const Text('Cancel')),
        FilledButton(onPressed: _saving ? null : _save, child: Text(_isNew ? 'Add $kind' : 'Save')),
      ],
    );
  }

  Widget _heading(String text) => Padding(
        padding: const EdgeInsets.only(bottom: 6),
        child: Text(text, style: const TextStyle(color: HudColors.textDim, fontSize: 12.5)),
      );

  List<Widget> _timeSection() {
    final now = DateTime.now();
    final tomorrow = DateTime(now.year, now.month, now.day + 1, 9);
    final evening = DateTime(now.year, now.month, now.day, 20);
    final presets = {
      if (widget.isReminder) 'In 10 min': _inMinutes(10),
      if (widget.isReminder) 'In 1 hour': _inMinutes(60),
      if (evening.isAfter(now)) 'Today 8 PM': evening,
      'Tomorrow 9 AM': tomorrow,
    };
    return [
      _heading(widget.isReminder ? 'When' : 'Due'),
      Wrap(
        spacing: 8,
        runSpacing: 8,
        crossAxisAlignment: WrapCrossAlignment.center,
        children: [
          ActionChip(
            key: const Key('planner-time'),
            avatar: const Icon(Icons.schedule_rounded, size: 16, color: HudColors.teal),
            label: Text(_time == null ? 'Date and time' : whenLabel(_time!, now, allDay: _allDay)),
            onPressed: _pickTime,
          ),
          if (!widget.isReminder)
            ActionChip(label: const Text('Date only'), onPressed: () => _pickTime(dateOnly: true)),
          for (final MapEntry(:key, :value) in presets.entries)
            ActionChip(label: Text(key), onPressed: () => _setTime(value)),
          if (!widget.isReminder && _time != null)
            IconButton(
              tooltip: 'Remove the due date',
              icon: const Icon(Icons.close_rounded, size: 16),
              onPressed: () => _setTime(null),
            ),
        ],
      ),
    ];
  }

  Widget _remindSection() {
    // A task for a whole day rings in the morning.
    final due = _allDay ? DateTime(_time!.year, _time!.month, _time!.day, 9) : _time!;
    final choices = <String, DateTime?>{
      'No reminder': null,
      _allDay ? 'That day at 9 AM' : 'At that time': due,
      '10 min before': due.subtract(const Duration(minutes: 10)),
      '1 hour before': due.subtract(const Duration(hours: 1)),
      '1 day before': due.subtract(const Duration(days: 1)),
    };
    final isOther = !choices.values.contains(_remindAt);
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading('Reminder'),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final MapEntry(:key, :value) in choices.entries)
              ChoiceChip(label: Text(key), selected: _remindAt == value, onSelected: (_) => setState(() => _remindAt = value)),
            ChoiceChip(
              label: Text(isOther ? whenLabel(_remindAt!, DateTime.now()) : 'Other time'),
              selected: isOther,
              onSelected: (_) async {
                final picked = await _pick(_remindAt ?? due);
                if (picked != null) setState(() => _remindAt = picked);
              },
            ),
          ],
        ),
      ],
    );
  }

  Widget _repeatSection() {
    const weekdayLetters = ['M', 'T', 'W', 'T', 'F', 'S', 'S'];
    final rule = _repeat;
    void change({RepeatFrequency? frequency, int? interval, List<int>? weekdays}) => setState(() {
          _repeat = RepeatRule(
            frequency: frequency ?? rule!.frequency,
            interval: interval ?? 1,
            weekdays: weekdays ?? const [],
            until: rule?.until,
          );
        });
    final counts = rule != null && rule.frequency != RepeatFrequency.weekdays;
    final chosenDays = rule == null || rule.weekdays.isEmpty ? [_time!.weekday - 1] : rule.weekdays;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        _heading('Repeat'),
        Wrap(
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            DropdownButton<RepeatFrequency?>(
              value: rule?.frequency,
              dropdownColor: HudColors.raised,
              items: [
                const DropdownMenuItem(value: null, child: Text('Does not repeat')),
                for (final f in RepeatFrequency.values) DropdownMenuItem(value: f, child: Text(f.label)),
              ],
              onChanged: (f) => f == null ? setState(() => _repeat = null) : change(frequency: f),
            ),
            if (counts) ...[
              const SizedBox(width: 16),
              IconButton(
                tooltip: 'More often',
                icon: const Icon(Icons.remove_rounded, size: 16),
                onPressed: rule.interval > 1 ? () => change(interval: rule.interval - 1, weekdays: rule.weekdays) : null,
              ),
              Text('every ${rule.interval} ${rule.frequency.unit}${rule.interval == 1 ? '' : 's'}'),
              IconButton(
                tooltip: 'Less often',
                icon: const Icon(Icons.add_rounded, size: 16),
                onPressed: rule.interval < 99 ? () => change(interval: rule.interval + 1, weekdays: rule.weekdays) : null,
              ),
            ],
          ],
        ),
        if (rule?.frequency == RepeatFrequency.weekly)
          Wrap(
            spacing: 6,
            children: [
              for (var day = 0; day < 7; day++)
                FilterChip(
                  label: Text(weekdayLetters[day]),
                  showCheckmark: false,
                  selected: chosenDays.contains(day),
                  onSelected: (on) {
                    final days = on ? ([...chosenDays, day]..sort()) : chosenDays.where((d) => d != day).toList();
                    if (days.isNotEmpty && !listEquals(days, chosenDays)) change(interval: rule!.interval, weekdays: days);
                  },
                ),
            ],
          ),
      ],
    );
  }

  Widget _noteSection(NotesController notes) => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _heading('Belongs to a note'),
          InputChip(
            key: const Key('planner-note'),
            avatar: const Icon(Icons.sticky_note_2_outlined, size: 16, color: HudColors.teal),
            label: Text(_noteId == null ? 'Choose a note' : notes.names[_noteId] ?? 'A note that is not in the list', overflow: TextOverflow.ellipsis),
            deleteButtonTooltipMessage: 'Remove the link',
            onDeleted: _noteId == null ? null : () => setState(() => _noteId = null),
            onPressed: () async {
              final chosen = await chooseOne(
                context,
                title: 'Choose a note',
                emptyText: 'There are no notes yet.',
                choices: {for (final MapEntry(:key, :value) in notes.names.entries) key: (Icons.sticky_note_2_outlined, value)},
              );
              if (chosen != null && mounted) setState(() => _noteId = chosen);
            },
          ),
        ],
      );

  Widget _prioritySection() => Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          _heading('Priority'),
          Wrap(
            spacing: 8,
            children: [
              for (final p in TodoPriority.values)
                ChoiceChip(
                  label: Text('${p.name[0].toUpperCase()}${p.name.substring(1)}'),
                  selected: _priority == p,
                  onSelected: (_) => setState(() => _priority = p),
                ),
            ],
          ),
        ],
      );

  Widget _listSection() => Row(
        crossAxisAlignment: CrossAxisAlignment.end,
        children: [
          Expanded(child: TextField(controller: _list, maxLength: 40, decoration: const InputDecoration(labelText: 'List', counterText: ''))),
          PopupMenuButton<String>(
            tooltip: 'Present lists',
            icon: const Icon(Icons.arrow_drop_down_rounded),
            onSelected: (name) => setState(() => _list.text = name),
            itemBuilder: (_) => [
              for (final name in {...widget.planner.listNames, 'Work', 'Home', 'Shopping'})
                PopupMenuItem(value: name, child: Text(name)),
            ],
          ),
        ],
      );

  List<Widget> _stepsSection() => [
        _heading('Steps'),
        for (final (i, step) in _steps.indexed)
          Row(
            children: [
              Checkbox(
                value: step.done,
                onChanged: (on) => setState(() => _steps = [..._steps]..[i] = step.copyWith(done: on)),
              ),
              Expanded(child: Text(step.title)),
              IconButton(
                tooltip: 'Remove this step',
                icon: const Icon(Icons.close_rounded, size: 16),
                onPressed: () => setState(() => _steps = [..._steps]..removeAt(i)),
              ),
            ],
          ),
        TextField(
          key: const Key('planner-step'),
          controller: _step,
          focusNode: _stepFocus,
          maxLength: 200,
          decoration: InputDecoration(
            hintText: 'Add a step',
            counterText: '',
            suffixIcon: IconButton(tooltip: 'Add this step', icon: const Icon(Icons.add_rounded, size: 18), onPressed: _addStep),
          ),
          onSubmitted: (_) => _addStep(),
        ),
      ];
}
