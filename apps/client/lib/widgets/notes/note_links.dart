import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/note.dart';
import 'package:personal_ai_assistant_apps/services/notes_controller.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_dialogs.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_editor.dart';

enum _LinkAction { newTask, newReminder, existing }

/// The open tasks and reminders of a note, and the ways to add one.
class NoteLinks extends StatelessWidget {
  final Note note;
  final NotesController notes;
  final PlannerController planner;
  final void Function(bool worked, String message, {Future<bool> Function()? undo}) onReport;

  const NoteLinks({super.key, required this.note, required this.notes, required this.planner, required this.onReport});

  Future<void> _add(BuildContext context, _LinkAction action) async {
    // A note that was never saved has no id to link to.
    final saved = await notes.flush();
    final open = notes.open;
    if (!context.mounted || !saved || open == null) return;
    if (open.isDraft) return onReport(true, 'Give the note a title or a text first.');
    switch (action) {
      case _LinkAction.newTask:
        await showTodoEditor(context, planner, title: open.name, noteId: open.id, notes: notes);
      case _LinkAction.newReminder:
        await showReminderEditor(context, planner, title: open.name, noteId: open.id, notes: notes);
      case _LinkAction.existing:
        final chosen = await chooseOne(
          context,
          title: 'Link a task or reminder',
          emptyText: 'There is no other open task or reminder.',
          choices: {
            for (final t in planner.openTodos)
              if (t.noteId != open.id) 'todo:${t.id}': (Icons.check_box_outline_blank_rounded, t.title),
            for (final r in planner.openReminders)
              if (r.noteId != open.id && r.todoId == null) 'reminder:${r.id}': (Icons.alarm_rounded, r.title),
          },
        );
        if (chosen != null) await _setNote(chosen, open.id);
    }
  }

  Future<bool> _setNote(String item, String? noteId) async {
    final id = item.substring(item.indexOf(':') + 1);
    final worked = item.startsWith('todo') ? await planner.updateTodo(id, {'note_id': noteId}) : await planner.updateReminder(id, {'note_id': noteId});
    if (!worked) onReport(true, planner.error ?? 'That did not work.');
    return worked;
  }

  Future<void> _unlink(String item) async {
    if (await _setNote(item, null)) onReport(true, 'Link removed', undo: () => _setNote(item, note.id));
  }

  @override
  Widget build(BuildContext context) => ListenableBuilder(
        listenable: planner,
        builder: (context, _) {
          final now = DateTime.now();
          final todos = planner.openTodosOf(note.isDraft ? null : note.id);
          final reminders = planner.openRemindersOf(note.isDraft ? null : note.id);
          return Padding(
            padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
            child: Wrap(
              spacing: 6,
              runSpacing: 6,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                if (todos.isNotEmpty || reminders.isNotEmpty)
                  const Text('Linked:', style: TextStyle(color: HudColors.textDim, fontSize: 12.5)),
                for (final t in todos)
                  _chip(
                    key: Key('note-link-${t.id}'),
                    icon: Icons.check_box_outline_blank_rounded,
                    color: t.isOverdue(now) ? HudColors.red : HudColors.teal,
                    label: t.plannedAt == null ? t.title : '${whenLabel(t.plannedAt!, now, allDay: t.dueAt != null && t.allDay)}  ·  ${t.title}',
                    onTap: () => showTodoEditor(context, planner, todo: t, notes: notes),
                    onUnlink: () => _unlink('todo:${t.id}'),
                  ),
                for (final r in reminders)
                  _chip(
                    key: Key('note-link-${r.id}'),
                    icon: Icons.alarm_rounded,
                    color: HudColors.amber,
                    label: '${whenLabel(r.triggerAt, now)}  ·  ${r.title}',
                    onTap: () => showReminderEditor(context, planner, reminder: r, notes: notes),
                    onUnlink: () => _unlink('reminder:${r.id}'),
                  ),
                PopupMenuButton<_LinkAction>(
                  key: const Key('note-link-add'),
                  tooltip: 'Task or reminder for this note',
                  onSelected: (action) => _add(context, action),
                  itemBuilder: (_) => [
                    for (final (action, icon, label) in const [
                      (_LinkAction.newTask, Icons.add_task_rounded, 'New task'),
                      (_LinkAction.newReminder, Icons.alarm_add_rounded, 'New reminder'),
                      (_LinkAction.existing, Icons.link_rounded, 'Link existing'),
                    ])
                      PopupMenuItem(
                        value: action,
                        child: Row(children: [Icon(icon, size: 16, color: HudColors.textDim), const SizedBox(width: 10), Text(label)]),
                      ),
                  ],
                  child: const Padding(
                    padding: EdgeInsets.symmetric(vertical: 5),
                    child: Row(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        Icon(Icons.add_link_rounded, size: 15, color: HudColors.textDim),
                        SizedBox(width: 5),
                        Text('Task or reminder', style: TextStyle(color: HudColors.textDim, fontSize: 12.5)),
                      ],
                    ),
                  ),
                ),
              ],
            ),
          );
        },
      );

  Widget _chip({
    required Key key,
    required IconData icon,
    required Color color,
    required String label,
    required VoidCallback onTap,
    required VoidCallback onUnlink,
  }) =>
      InputChip(
        key: key,
        avatar: Icon(icon, size: 15, color: color),
        label: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 260),
          child: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: HudColors.text, fontSize: 12.5)),
        ),
        visualDensity: VisualDensity.compact,
        onPressed: onTap,
        deleteButtonTooltipMessage: 'Remove the link',
        onDeleted: onUnlink,
      );
}
