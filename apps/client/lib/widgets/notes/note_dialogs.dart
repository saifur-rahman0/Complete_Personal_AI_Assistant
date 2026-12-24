import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/note.dart';
import 'package:personal_ai_assistant_apps/services/notes_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_markdown.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';

/// Asks for a short name. Null when the user cancels.
Future<String?> askForName(
  BuildContext context, {
  required String title,
  required String label,
  String initial = '',
  List<String> suggestions = const [],
}) =>
    showDialog<String>(context: context, builder: (_) => _NameDialog(title: title, label: label, initial: initial, suggestions: suggestions));

class _NameDialog extends StatefulWidget {
  final String title;
  final String label;
  final String initial;
  final List<String> suggestions;

  const _NameDialog({required this.title, required this.label, required this.initial, required this.suggestions});

  @override
  State<_NameDialog> createState() => _NameDialogState();
}

class _NameDialogState extends State<_NameDialog> {
  late final _name = TextEditingController(text: widget.initial);

  @override
  void dispose() {
    _name.dispose();
    super.dispose();
  }

  void _finish() {
    if (_name.text.trim().isNotEmpty) Navigator.pop(context, _name.text.trim());
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.title, style: const TextStyle(fontSize: 17)),
        content: SizedBox(
          width: 320,
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              TextField(
                key: const Key('name-field'),
                controller: _name,
                autofocus: true,
                maxLength: 40,
                decoration: InputDecoration(labelText: widget.label, counterText: '', border: const OutlineInputBorder()),
                onSubmitted: (_) => _finish(),
              ),
              if (widget.suggestions.isNotEmpty) ...[
                const SizedBox(height: 10),
                Wrap(spacing: 6, runSpacing: 6, children: [
                  for (final name in widget.suggestions.take(12)) ActionChip(label: Text(name), onPressed: () => Navigator.pop(context, name)),
                ]),
              ],
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: _finish, child: const Text('OK')),
        ],
      );
}

Future<bool> confirmPurge(BuildContext context, Note note) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('Delete forever?', style: TextStyle(fontSize: 17)),
        content: Text('"${note.name}" and its history will be gone. This cannot be undone.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(context, false), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: HudColors.red, foregroundColor: Colors.white),
            onPressed: () => Navigator.pop(context, true),
            child: const Text('Delete forever'),
          ),
        ],
      ),
    ) ??
    false;

/// Shows how the note looked before each change and brings one of these versions back.
Future<void> showNoteHistory(BuildContext context, NotesController notes, Note note) =>
    showDialog<void>(context: context, builder: (_) => _HistoryDialog(notes: notes, note: note));

class _HistoryDialog extends StatefulWidget {
  final NotesController notes;
  final Note note;

  const _HistoryDialog({required this.notes, required this.note});

  @override
  State<_HistoryDialog> createState() => _HistoryDialogState();
}

class _HistoryDialogState extends State<_HistoryDialog> {
  late final Future<List<NoteRevision>> _loading = widget.notes.history(widget.note.id);
  int _selected = 0;

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: const Text('Earlier versions', style: TextStyle(fontSize: 17)),
        content: SizedBox(
          width: 640,
          height: 400,
          child: FutureBuilder(
            future: _loading,
            builder: (context, answer) {
              if (answer.hasError) return const Center(child: Text('The history cannot be loaded.'));
              final found = answer.data;
              if (found == null) return const Center(child: CircularProgressIndicator());
              if (found.isEmpty) return const Center(child: Text('This note has no earlier versions yet.', style: TextStyle(color: HudColors.textDim)));
              final shown = found[_selected];
              return Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SizedBox(
                    width: 190,
                    child: Material(
                      type: MaterialType.transparency,
                      child: ListView(children: [
                        for (final (i, revision) in found.indexed)
                          ListTile(
                            dense: true,
                            selected: i == _selected,
                            title: Text(whenLabel(revision.updatedAt, DateTime.now()), style: const TextStyle(fontSize: 12.5)),
                            subtitle: Text(revision.byAssistant ? 'by Jarvis' : 'by you', style: const TextStyle(fontSize: 11.5)),
                            onTap: () => setState(() => _selected = i),
                          ),
                      ]),
                    ),
                  ),
                  const VerticalDivider(width: 24, color: HudColors.lineSoft),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.stretch,
                      children: [
                        if (shown.title.isNotEmpty) Text(shown.title, style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w700)),
                        const SizedBox(height: 6),
                        Expanded(child: SingleChildScrollView(child: NoteMarkdown(shown.content))),
                        Align(
                          alignment: Alignment.centerRight,
                          child: FilledButton(
                            onPressed: () async {
                              await widget.notes.goBack(widget.note.id, shown.version);
                              if (context.mounted) Navigator.pop(context);
                            },
                            child: const Text('Bring this back'),
                          ),
                        ),
                      ],
                    ),
                  ),
                ],
              );
            },
          ),
        ),
        actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Close'))],
      );
}

/// Lets the user search and choose one entry. Returns its key.
Future<String?> chooseOne(
  BuildContext context, {
  required String title,
  required String emptyText,
  required Map<String, (IconData, String)> choices,
}) {
  var wanted = '';
  return showDialog<String>(
    context: context,
    builder: (context) => StatefulBuilder(
      builder: (context, setState) {
        final found = [for (final entry in choices.entries) if (entry.value.$2.toLowerCase().contains(wanted)) entry];
        return AlertDialog(
          title: Text(title, style: const TextStyle(color: HudColors.text, fontSize: 18)),
          content: SizedBox(
            width: 400,
            height: 340,
            child: Column(
              children: [
                TextField(
                  key: const Key('choose-search'),
                  autofocus: true,
                  decoration: const InputDecoration(hintText: 'Search', prefixIcon: Icon(Icons.search_rounded, size: 18)),
                  onChanged: (text) => setState(() => wanted = text.trim().toLowerCase()),
                  onSubmitted: (_) => found.length == 1 ? Navigator.pop(context, found.single.key) : null,
                ),
                const SizedBox(height: 8),
                Expanded(
                  child: found.isEmpty
                      ? Center(child: Text(choices.isEmpty ? emptyText : 'Nothing matches.', style: const TextStyle(color: HudColors.textDim)))
                      : ListView.builder(
                          itemCount: found.length,
                          itemBuilder: (context, i) => ListTile(
                            dense: true,
                            leading: Icon(found[i].value.$1, size: 17, color: HudColors.teal),
                            title: Text(found[i].value.$2, maxLines: 2, overflow: TextOverflow.ellipsis),
                            onTap: () => Navigator.pop(context, found[i].key),
                          ),
                        ),
                ),
              ],
            ),
          ),
          actions: [TextButton(onPressed: () => Navigator.pop(context), child: const Text('Cancel'))],
        );
      },
    ),
  );
}
