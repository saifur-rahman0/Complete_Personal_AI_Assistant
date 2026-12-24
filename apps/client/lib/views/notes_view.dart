import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:personal_ai_assistant_apps/models/note.dart';
import 'package:personal_ai_assistant_apps/services/notes_controller.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_nav_button.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_dialogs.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_editor.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';

/// The Notes page: notebooks and tags, the list of notes, and the open note.
class NotesView extends StatefulWidget {
  final NotesController notes;

  /// Shows and adds the tasks and reminders of a note.
  final PlannerController? planner;
  final ValueChanged<String>? onOpenLink;

  const NotesView({super.key, required this.notes, this.planner, this.onOpenLink});

  @override
  State<NotesView> createState() => _NotesViewState();
}

class _NotesViewState extends State<NotesView> {
  static const _threeColumns = 880.0;
  static const _twoColumns = 600.0;
  static const _searchDelay = Duration(milliseconds: 300);

  late final _search = TextEditingController(text: widget.notes.search);
  final _searchFocus = FocusNode();
  Timer? _searchTimer;

  NotesController get _notes => widget.notes;

  @override
  void initState() {
    super.initState();
    unawaited(_notes.refresh());
    unawaited(widget.planner?.refresh());
  }

  @override
  void dispose() {
    unawaited(_notes.flush());
    _searchTimer?.cancel();
    _search.dispose();
    _searchFocus.dispose();
    super.dispose();
  }

  void _find(String text) {
    _searchTimer?.cancel();
    _searchTimer = Timer(_searchDelay, () => _notes.find(text));
  }

  void _clearSearch() {
    _search.clear();
    _searchTimer?.cancel();
    unawaited(_notes.find(''));
  }

  void _report(bool worked, String message, {Future<bool> Function()? undo}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context)
      ..clearSnackBars()
      ..showSnackBar(
        SnackBar(
          behavior: SnackBarBehavior.floating,
          width: 420,
          persist: false,
          content: Text(worked ? message : _notes.error ?? 'That did not work.'),
          action: worked && undo != null ? SnackBarAction(label: 'Undo', onPressed: undo) : null,
        ),
      );
  }

  Future<void> _renameNotebook(String name) async {
    final newName = await askForName(context, title: 'Rename notebook', label: 'Name', initial: name);
    if (newName != null && newName != name) _report(await _notes.renameNotebook(name, newName), 'Notebook renamed');
  }

  @override
  Widget build(BuildContext context) {
    return CallbackShortcuts(
      bindings: {
        const SingleActivator(LogicalKeyboardKey.keyN, control: true): _notes.startNew,
        const SingleActivator(LogicalKeyboardKey.keyF, control: true): _searchFocus.requestFocus,
        const SingleActivator(LogicalKeyboardKey.keyS, control: true): _notes.flush,
      },
      child: ListenableBuilder(
        listenable: Listenable.merge([_notes, widget.planner]),
        builder: (context, _) => LayoutBuilder(
          builder: (context, box) {
            const line = VerticalDivider(width: 1, color: HudColors.lineSoft);
            if (box.maxWidth >= _threeColumns) {
              return Row(
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  SizedBox(width: 176, child: ListView(padding: const EdgeInsets.all(10), children: _navigation(compact: false))),
                  line,
                  SizedBox(width: 280, child: _buildList()),
                  line,
                  Expanded(child: _buildEditor()),
                ],
              );
            }
            final navigation = SizedBox(height: 44, child: ListView(scrollDirection: Axis.horizontal, children: _navigation(compact: true)));
            if (box.maxWidth >= _twoColumns) {
              return Column(children: [
                navigation,
                Expanded(
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [SizedBox(width: 240, child: _buildList()), line, Expanded(child: _buildEditor())],
                  ),
                ),
              ]);
            }
            if (_notes.open != null) return _buildEditor(onBack: _notes.close);
            return Column(children: [navigation, Expanded(child: _buildList())]);
          },
        ),
      ),
    );
  }

  List<Widget> _navigation({required bool compact}) {
    final overview = _notes.overview;
    Widget button(String key, IconData icon, String label, int count, {NoteState state = NoteState.active, String? notebook, String? tag}) =>
        HudNavButton(
          key: Key('notes-$key'),
          icon: icon,
          label: label,
          count: count,
          selected: _notes.state == state && _notes.notebook == notebook && _notes.tag == tag,
          compact: compact,
          onTap: () => _notes.showList(state: state, notebook: notebook, tag: tag),
          onSecondaryTap: notebook == null ? null : () => _renameNotebook(notebook),
        );
    Widget heading(String text) => Padding(
          padding: const EdgeInsets.fromLTRB(10, 16, 10, 6),
          child: Text(text, style: HudText.label(color: HudColors.textDim, size: 10)),
        );
    return [
      button('all', Icons.sticky_note_2_outlined, 'All notes', overview.active),
      if (!compact && overview.notebooks.isNotEmpty) heading('NOTEBOOKS'),
      for (final book in overview.notebooks)
        if (compact)
          button('book-${book.name}', Icons.book_outlined, book.name, book.count, notebook: book.name)
        else
          Tooltip(message: 'Right-click to rename', child: button('book-${book.name}', Icons.book_outlined, book.name, book.count, notebook: book.name)),
      if (!compact && overview.tags.isNotEmpty) heading('TAGS'),
      for (final tag in overview.tags) button('tag-${tag.name}', Icons.tag_rounded, tag.name, tag.count, tag: tag.name),
      if (!compact) const SizedBox(height: 14),
      button('archive', Icons.archive_outlined, 'Archive', overview.archived, state: NoteState.archived),
      button('trash', Icons.delete_outline_rounded, 'Trash', overview.deleted, state: NoteState.deleted),
    ];
  }

  Widget _buildList() {
    final shown = _notes.notes;
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(10, 10, 10, 8),
          child: Row(
            children: [
              Expanded(
                child: TextField(
                  key: const Key('notes-search'),
                  controller: _search,
                  focusNode: _searchFocus,
                  style: const TextStyle(color: HudColors.text, fontSize: 13.5),
                  decoration: InputDecoration(
                    isDense: true,
                    contentPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 10),
                    border: const OutlineInputBorder(),
                    hintText: 'Search notes',
                    prefixIcon: const Icon(Icons.search_rounded, size: 16, color: HudColors.textDim),
                    prefixIconConstraints: const BoxConstraints(minWidth: 32),
                    suffixIcon: _notes.search.isEmpty
                        ? null
                        : IconButton(tooltip: 'Clear search', icon: const Icon(Icons.close_rounded, size: 15), onPressed: _clearSearch),
                  ),
                  onChanged: _find,
                ),
              ),
              const SizedBox(width: 6),
              Tooltip(
                message: 'New note (Ctrl+N)',
                child: FilledButton(
                  key: const Key('notes-new'),
                  style: FilledButton.styleFrom(minimumSize: const Size(40, 40), padding: EdgeInsets.zero),
                  onPressed: _notes.startNew,
                  child: const Icon(Icons.add_rounded, size: 20),
                ),
              ),
            ],
          ),
        ),
        Expanded(
          child: shown.isEmpty
              ? Center(
                  child: Padding(
                    padding: const EdgeInsets.all(20),
                    child: Text(_emptyText(), textAlign: TextAlign.center, style: const TextStyle(color: HudColors.textDim, fontSize: 13)),
                  ),
                )
              : ListView.builder(
                  padding: const EdgeInsets.fromLTRB(8, 0, 8, 12),
                  itemCount: shown.length,
                  itemBuilder: (_, i) => _NoteTile(
                    key: ValueKey(shown[i].id),
                    note: shown[i],
                    selected: shown[i].id == _notes.open?.id,
                    showNotebook: _notes.notebook == null,
                    links: _linksOf(shown[i].id),
                    onTap: () => _notes.openNote(shown[i].id),
                  ),
                ),
        ),
      ],
    );
  }

  /// The open tasks and reminders of a note, as its entry in the list names them.
  List<(IconData, String)> _linksOf(String? noteId) {
    final planner = widget.planner;
    if (planner == null) return const [];
    final now = DateTime.now();
    return [
      for (final t in planner.openTodosOf(noteId))
        (
          Icons.check_box_outline_blank_rounded,
          t.plannedAt == null ? t.title : '${whenLabel(t.plannedAt!, now, allDay: t.dueAt != null && t.allDay)}  ·  ${t.title}',
        ),
      for (final r in planner.openRemindersOf(noteId)) (Icons.alarm_rounded, '${whenLabel(r.triggerAt, now)}  ·  ${r.title}'),
    ];
  }

  String _emptyText() {
    if (!_notes.isLoaded) return 'Notes cannot be loaded. Check that the services are running.';
    if (_notes.search.trim().isNotEmpty) return 'No note matches "${_notes.search.trim()}".';
    return switch (_notes.state) {
      NoteState.archived => 'The archive is empty.',
      NoteState.deleted => 'The trash is empty.',
      NoteState.active => 'No notes here yet. Press + or tell Jarvis "ekta note likho".',
    };
  }

  Widget _buildEditor({VoidCallback? onBack}) {
    if (_notes.open == null) {
      return const Center(
        child: Text('Choose a note, or press Ctrl+N for a new one.', style: TextStyle(color: HudColors.textDim, fontSize: 13)),
      );
    }
    return NoteEditor(notes: _notes, onBack: onBack, planner: widget.planner, onOpenLink: widget.onOpenLink, onReport: _report);
  }
}

class _NoteTile extends StatelessWidget {
  static const _shownLinks = 2;

  final Note note;
  final bool selected;
  final bool showNotebook;
  final List<(IconData, String)> links;
  final VoidCallback onTap;

  const _NoteTile({super.key, required this.note, required this.selected, required this.showNotebook, required this.links, required this.onTap});

  @override
  Widget build(BuildContext context) {
    final now = DateTime.now();
    final isToday = daysFromToday(note.updatedAt, now) == 0;
    // Without a title the first line of the text is the name, so it is not repeated below.
    final body = note.title.trim().isEmpty ? note.preview.split('\n').skip(1).join(' ') : note.preview.replaceAll('\n', ' ');
    final details = [
      isToday ? clockLabel(note.updatedAt) : dayLabel(note.updatedAt, now),
      if (showNotebook && note.notebook != Note.defaultNotebook) note.notebook,
      if (note.stepsTotal > 0) '${note.stepsDone} of ${note.stepsTotal}',
    ];
    return Padding(
      padding: const EdgeInsets.only(bottom: 5),
      child: Material(
        color: selected ? HudColors.teal.withValues(alpha: 0.12) : HudColors.panel,
        borderRadius: BorderRadius.circular(5),
        clipBehavior: Clip.antiAlias,
        child: InkWell(
          onTap: onTap,
          child: Container(
            decoration: BoxDecoration(
              border: Border(left: BorderSide(width: 3, color: note.color == NoteColor.none ? Colors.transparent : noteColors[note.color]!)),
            ),
            padding: const EdgeInsets.fromLTRB(10, 9, 10, 9),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    Expanded(
                      child: Text(
                        note.name, maxLines: 1, overflow: TextOverflow.ellipsis,
                        style: const TextStyle(color: HudColors.text, fontSize: 13.5, fontWeight: FontWeight.w600),
                      ),
                    ),
                    if (note.isPrivate) const Icon(Icons.lock_rounded, size: 12, color: HudColors.amber),
                    if (note.pinned) const Icon(Icons.push_pin_rounded, size: 12, color: HudColors.teal),
                  ],
                ),
                if (body.isNotEmpty)
                  Padding(
                    padding: const EdgeInsets.only(top: 3),
                    child: Text(body, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(color: HudColors.textDim, fontSize: 12.5, height: 1.35)),
                  ),
                for (final (icon, label) in links.take(_shownLinks))
                  Padding(
                    padding: const EdgeInsets.only(top: 4),
                    child: Row(
                      children: [
                        Icon(icon, size: 13, color: HudColors.teal),
                        const SizedBox(width: 5),
                        Expanded(
                          child: Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: HudColors.tealSoft, fontSize: 12)),
                        ),
                      ],
                    ),
                  ),
                if (links.length > _shownLinks)
                  Padding(
                    padding: const EdgeInsets.only(top: 3),
                    child: Text('${links.length - _shownLinks} more linked', style: const TextStyle(color: HudColors.textDim, fontSize: 12)),
                  ),
                const SizedBox(height: 5),
                Text(details.join('  ·  '), maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: HudColors.steel, fontSize: 11.5)),
              ],
            ),
          ),
        ),
      ),
    );
  }
}
