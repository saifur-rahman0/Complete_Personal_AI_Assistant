import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:personal_ai_assistant_apps/models/note.dart';
import 'package:personal_ai_assistant_apps/services/notes_controller.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_dialogs.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_links.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_markdown.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_text.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_text_controller.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';

const noteColors = {
  NoteColor.none: HudColors.steel,
  NoteColor.blue: HudColors.sky,
  NoteColor.green: HudColors.green,
  NoteColor.amber: HudColors.amber,
  NoteColor.red: HudColors.red,
  NoteColor.purple: HudColors.sky,
};

enum _MenuAction { history, copy, private, archive, delete }

/// The open note: title, notebook, tags and text. Everything is saved while typing.
class NoteEditor extends StatefulWidget {
  final NotesController notes;

  /// Shown on narrow windows, where the editor covers the list.
  final VoidCallback? onBack;

  /// Tasks and reminders that belong to the note. Null where there is no planner.
  final PlannerController? planner;
  final ValueChanged<String>? onOpenLink;
  final void Function(bool worked, String message, {Future<bool> Function()? undo}) onReport;

  const NoteEditor({super.key, required this.notes, required this.onReport, this.onBack, this.planner, this.onOpenLink});

  @override
  State<NoteEditor> createState() => _NoteEditorState();
}

class _NoteEditorState extends State<NoteEditor> {
  final _title = TextEditingController();
  final _content = NoteTextController();
  final _titleFocus = FocusNode();
  final _contentFocus = FocusNode();
  final _writerKey = GlobalKey();
  Offset? _pressedAt;
  bool _isOverBox = false;
  String? _shownId;
  int _shownLoad = -1;
  bool _reading = false;

  NotesController get _notes => widget.notes;
  Note get _note => _notes.open!;
  bool get _canEdit => _note.state != NoteState.deleted;

  @override
  void initState() {
    super.initState();
    _notes.addListener(_takeOverText);
    _takeOverText();
  }

  @override
  void dispose() {
    _notes.removeListener(_takeOverText);
    for (final c in [_title, _content]) {
      c.dispose();
    }
    _titleFocus.dispose();
    _contentFocus.dispose();
    super.dispose();
  }

  /// Puts text that came from the service into the fields. What the user types never goes this way.
  void _takeOverText() {
    final note = _notes.open;
    if (note == null || _shownLoad == _notes.loadCount) return;
    _shownLoad = _notes.loadCount;
    _title.text = note.title;
    final cursor = _content.selection;
    _content.text = note.content;
    if (_shownId == note.id && cursor.isValid && cursor.end <= note.content.length) _content.selection = cursor;
    if (_shownId != note.id) {
      _shownId = note.id;
      _reading = note.state == NoteState.deleted;
      if (note.isDraft) WidgetsBinding.instance.addPostFrameCallback((_) => mounted ? _titleFocus.requestFocus() : null);
    }
  }

  void _format(TextEditingValue Function(TextEditingValue) apply) {
    setState(() => _reading = false);
    _content.value = apply(_content.value);
    _notes.change({'content': _content.text});
    _contentFocus.requestFocus();
  }

  void _toggleStep(int line) {
    _content.value = _content.value.copyWith(text: toggleStep(_content.text, line));
    _notes.change({'content': _content.text});
  }

  /// The line whose box is at this place of the screen, if there is one.
  int? _boxAt(Offset place) {
    EditableTextState? field;
    void look(Element element) {
      if (element is StatefulElement && element.state is EditableTextState) {
        field = element.state as EditableTextState;
      } else if (field == null) {
        element.visitChildElements(look);
      }
    }

    _writerKey.currentContext?.visitChildElements(look);
    final render = field?.renderEditable;
    if (render == null) return null;
    final text = _content.text;
    final start = lineStartOf(text, render.getPositionForPoint(place).offset.clamp(0, text.length));
    final mark = LineMark.of(lineAt(text, start));
    if (mark?.kind != LineKind.step) return null;
    final left = render.getLocalRectForCaret(TextPosition(offset: start + mark!.indent));
    final right = render.getLocalRectForCaret(TextPosition(offset: start + mark.length));
    final box = Rect.fromLTRB(left.left - 4, left.top - 3, right.left - 2, left.bottom + 3);
    return box.contains(render.globalToLocal(place)) ? '\n'.allMatches(text.substring(0, start)).length : null;
  }

  void _onPointerUp(PointerUpEvent event) {
    final pressedAt = _pressedAt;
    _pressedAt = null;
    if (!_canEdit || pressedAt == null || (event.position - pressedAt).distance > 6) return;
    if (_boxAt(event.position) case final line?) _toggleStep(line);
  }

  void _onHover(PointerHoverEvent event) {
    final isOverBox = _boxAt(event.position) != null;
    if (isOverBox != _isOverBox) setState(() => _isOverBox = isOverBox);
  }

  Future<void> _onMenu(_MenuAction action) async {
    final note = _note;
    switch (action) {
      case _MenuAction.history:
        await showNoteHistory(context, _notes, note);
      case _MenuAction.copy:
        await Clipboard.setData(ClipboardData(text: note.title.isEmpty ? note.content : '# ${note.title}\n\n${note.content}'));
        widget.onReport(true, 'Note copied');
      case _MenuAction.private:
        _notes.change({'private': !note.isPrivate});
      case _MenuAction.archive:
        widget.onReport(await _notes.archive(note.id), 'Note archived', undo: () => _notes.restore(note.id));
      case _MenuAction.delete:
        widget.onReport(await _notes.delete(note.id), 'Note moved to the trash', undo: () => _notes.restore(note.id));
    }
  }

  @override
  Widget build(BuildContext context) {
    final note = _note;
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(padding: const EdgeInsets.fromLTRB(12, 8, 12, 0), child: _buildToolbar(note)),
        if (_notes.notice != null || _notes.error != null)
          Container(
            margin: const EdgeInsets.fromLTRB(16, 6, 16, 0),
            padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
            color: (_notes.error != null ? HudColors.red : HudColors.amber).withValues(alpha: 0.13),
            child: Text(_notes.error ?? _notes.notice!, style: const TextStyle(color: HudColors.text, fontSize: 13)),
          ),
        Padding(
          padding: const EdgeInsets.fromLTRB(20, 8, 20, 0),
          child: TextField(
            key: const Key('note-title'),
            controller: _title,
            focusNode: _titleFocus,
            readOnly: !_canEdit,
            maxLength: 200,
            style: const TextStyle(color: HudColors.text, fontSize: 20, fontWeight: FontWeight.w600),
            decoration: const InputDecoration(
              filled: false, border: InputBorder.none, enabledBorder: InputBorder.none, focusedBorder: InputBorder.none, isDense: true, counterText: '', hintText: 'Title', 
            ),
            onChanged: (text) => _notes.change({'title': text}),
            onSubmitted: (_) => _contentFocus.requestFocus(),
          ),
        ),
        Padding(padding: const EdgeInsets.fromLTRB(20, 2, 20, 8), child: _buildLabels(note)),
        if (widget.planner != null && _canEdit)
          NoteLinks(note: note, notes: _notes, planner: widget.planner!, onReport: widget.onReport),
        const Divider(height: 1, color: HudColors.lineSoft),
        Expanded(child: _reading ? _buildReader(note) : _buildWriter()),
        _buildStatus(note),
      ],
    );
  }

  Widget _buildWriter() => CallbackShortcuts(
        bindings: {
          const SingleActivator(LogicalKeyboardKey.keyB, control: true): () => _format((v) => wrapSelection(v, '**')),
          const SingleActivator(LogicalKeyboardKey.tab): () => _format((v) => indentLines(v, deeper: true)),
          const SingleActivator(LogicalKeyboardKey.tab, shift: true): () => _format((v) => indentLines(v, deeper: false)),
        },
        child: Listener(
          key: _writerKey,
          onPointerDown: (event) => _pressedAt = event.buttons == kPrimaryButton ? event.position : null,
          onPointerUp: _onPointerUp,
          onPointerHover: _onHover,
          child: TextField(
            key: const Key('note-content'),
            controller: _content,
            focusNode: _contentFocus,
            readOnly: !_canEdit,
            maxLines: null,
            expands: true,
            mouseCursor: _isOverBox ? SystemMouseCursors.click : null,
            textAlignVertical: TextAlignVertical.top,
            keyboardType: TextInputType.multiline,
            inputFormatters: [NoteTyping()],
            style: const TextStyle(color: HudColors.text, fontSize: 14, height: 1.6),
            // Lines with a heading are higher than the others.
            strutStyle: const StrutStyle(fontSize: 14, height: 1.6),
            decoration: const InputDecoration(
              filled: false, border: InputBorder.none, enabledBorder: InputBorder.none, focusedBorder: InputBorder.none,
              contentPadding: EdgeInsets.fromLTRB(20, 12, 20, 20),
              hintText: 'Write here. "- " starts a list, "[] " a box to tick off, "# " a heading.',
            ),
            onChanged: (text) => _notes.change({'content': text}),
          ),
        ),
      );

  Widget _buildReader(Note note) => SingleChildScrollView(
        key: const Key('note-reader'),
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
        child: note.content.trim().isEmpty
            ? const Text('This note is empty.', style: TextStyle(color: HudColors.textDim))
            : NoteMarkdown(note.content, onToggleStep: _canEdit ? _toggleStep : null, onOpenLink: widget.onOpenLink),
      );

  Widget _buildToolbar(Note note) {
    if (!_canEdit) {
      return Row(
        children: [
          if (widget.onBack != null) HudIconButton(icon: Icons.arrow_back_rounded, tooltip: 'Back to the list', onTap: widget.onBack),
          const Expanded(child: Text('In the trash', style: TextStyle(color: HudColors.textDim, fontSize: 13))),
          TextButton(onPressed: () async => widget.onReport(await _notes.restore(note.id), 'Note restored'), child: const Text('Restore')),
          TextButton(
            style: TextButton.styleFrom(foregroundColor: HudColors.red),
            onPressed: () async {
              if (await confirmPurge(context, note)) widget.onReport(await _notes.purge(note.id), 'Note deleted');
            },
            child: const Text('Delete forever'),
          ),
        ],
      );
    }
    return Row(
      children: [
        if (widget.onBack != null) HudIconButton(icon: Icons.arrow_back_rounded, tooltip: 'Back to the list', onTap: widget.onBack),
        Expanded(
          child: SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (final reading in const [false, true])
                  Padding(
                    padding: const EdgeInsets.only(right: 4),
                    child: TextButton(
                      key: Key(reading ? 'note-read' : 'note-write'),
                      style: TextButton.styleFrom(
                        minimumSize: const Size(0, 30),
                        padding: const EdgeInsets.symmetric(horizontal: 12),
                        foregroundColor: _reading == reading ? HudColors.tealSoft : HudColors.textDim,
                        backgroundColor: _reading == reading ? HudColors.teal.withValues(alpha: 0.14) : null,
                        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(6)),
                      ),
                      onPressed: () => setState(() => _reading = reading),
                      child: Text(reading ? 'Read' : 'Write', style: const TextStyle(fontSize: 13)),
                    ),
                  ),
                const SizedBox(width: 6),
                HudIconButton(icon: Icons.checklist_rounded, tooltip: 'Box to tick off', onTap: () => _format((v) => toggleLines(v, '- [ ] '))),
                HudIconButton(icon: Icons.format_list_bulleted_rounded, tooltip: 'List', onTap: () => _format((v) => toggleLines(v, '- '))),
                HudIconButton(icon: Icons.title_rounded, tooltip: 'Heading', onTap: () => _format((v) => toggleLines(v, '## '))),
                HudIconButton(icon: Icons.format_bold_rounded, tooltip: 'Bold', onTap: () => _format((v) => wrapSelection(v, '**'))),
              ],
            ),
          ),
        ),
        HudIconButton(
          icon: note.pinned ? Icons.push_pin_rounded : Icons.push_pin_outlined,
          tooltip: note.pinned ? 'Unpin' : 'Keep at the top',
          color: note.pinned ? HudColors.teal : HudColors.textDim,
          onTap: () => _notes.change({'pinned': !note.pinned}),
        ),
        PopupMenuButton<NoteColor>(
          tooltip: 'Colour',
          icon: Icon(Icons.circle, size: 14, color: noteColors[note.color]),
          onSelected: (color) => _notes.change({'color': color.name}),
          itemBuilder: (_) => [
            for (final MapEntry(:key, :value) in noteColors.entries)
              PopupMenuItem(
                value: key,
                child: Row(children: [Icon(Icons.circle, size: 14, color: value), const SizedBox(width: 10), Text(_capital(key.name))]),
              ),
          ],
        ),
        PopupMenuButton<_MenuAction>(
          key: const Key('note-menu'),
          tooltip: 'More',
          enabled: !note.isDraft,
          icon: const Icon(Icons.more_vert_rounded, size: 18, color: HudColors.textDim),
          onSelected: _onMenu,
          itemBuilder: (_) => [
            _menuItem(_MenuAction.history, Icons.history_rounded, 'History'),
            _menuItem(_MenuAction.copy, Icons.copy_rounded, 'Copy text'),
            _menuItem(
              _MenuAction.private,
              note.isPrivate ? Icons.lock_open_rounded : Icons.lock_outline_rounded,
              note.isPrivate ? 'Let Jarvis read it' : 'Hide from Jarvis',
            ),
            if (note.state == NoteState.active) _menuItem(_MenuAction.archive, Icons.archive_outlined, 'Archive'),
            _menuItem(_MenuAction.delete, Icons.delete_outline_rounded, 'Delete'),
          ],
        ),
      ],
    );
  }

  static PopupMenuItem<_MenuAction> _menuItem(_MenuAction action, IconData icon, String label) => PopupMenuItem(
        value: action,
        child: Row(children: [Icon(icon, size: 16, color: HudColors.textDim), const SizedBox(width: 10), Text(label)]),
      );

  static String _capital(String word) => '${word[0].toUpperCase()}${word.substring(1)}';

  Widget _buildLabels(Note note) {
    const small = TextStyle(color: HudColors.textDim, fontSize: 13);
    final names = {for (final book in _notes.overview.notebooks) book.name, note.notebook, Note.defaultNotebook};
    return Wrap(
      spacing: 6,
      runSpacing: 4,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        PopupMenuButton<String>(
          key: const Key('note-notebook'),
          tooltip: 'Notebook',
          enabled: _canEdit,
          onSelected: (name) async {
            final chosen = name.isNotEmpty ? name : await askForName(context, title: 'New notebook', label: 'Name');
            if (chosen != null) _notes.change({'notebook': chosen});
          },
          itemBuilder: (_) => [
            for (final name in names) PopupMenuItem(value: name, child: Text(name)),
            const PopupMenuItem(value: '', child: Text('New notebook…', style: TextStyle(color: HudColors.teal))),
          ],
          child: Padding(
            padding: const EdgeInsets.symmetric(vertical: 4),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                const Icon(Icons.book_outlined, size: 14, color: HudColors.teal),
                const SizedBox(width: 5),
                ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 160),
                  child: Text(note.notebook, overflow: TextOverflow.ellipsis, style: small.copyWith(color: HudColors.tealSoft)),
                ),
              ],
            ),
          ),
        ),
        for (final tag in note.tags)
          InputChip(
            label: Text('#$tag', style: small),
            visualDensity: VisualDensity.compact,
            deleteButtonTooltipMessage: 'Remove this tag',
            onDeleted: _canEdit ? () => _notes.change({'tags': [for (final t in note.tags) if (t != tag) t]}) : null,
          ),
        if (_canEdit)
          TextButton.icon(
            key: const Key('note-add-tag'),
            style: TextButton.styleFrom(minimumSize: const Size(0, 28), padding: const EdgeInsets.symmetric(horizontal: 8), foregroundColor: HudColors.textDim),
            icon: const Icon(Icons.add_rounded, size: 14),
            label: const Text('Tag'),
            onPressed: () async {
              final name = (await askForName(context, title: 'New tag', label: 'Tag', suggestions: [
                for (final t in _notes.overview.tags) if (!note.tags.contains(t.name)) t.name,
              ]))?.replaceAll('#', '').trim();
              if (name == null || name.isEmpty || !mounted) return;
              if (note.tags.every((t) => t.toLowerCase() != name.toLowerCase())) _notes.change({'tags': [...note.tags, name]});
            },
          ),
        if (note.isPrivate)
          const Tooltip(
            message: 'Jarvis cannot read this note, and it is never sent to a language model.',
            child: Row(mainAxisSize: MainAxisSize.min, children: [
              Icon(Icons.lock_rounded, size: 13, color: HudColors.amber), SizedBox(width: 4), Text('Private', style: TextStyle(color: HudColors.amber, fontSize: 13)),
            ]),
          ),
      ],
    );
  }

  Widget _buildStatus(Note note) {
    final String text;
    if (_notes.error != null && _notes.hasUnsaved) {
      text = 'Not saved yet. Trying again…';
    } else if (_notes.isSaving || _notes.hasUnsaved) {
      text = 'Saving…';
    } else if (note.isDraft) {
      text = 'New note';
    } else {
      text = 'Saved  ·  ${note.byAssistant ? 'Jarvis changed it' : 'Changed'} ${whenLabel(note.updatedAt, DateTime.now())}';
    }
    final words = RegExp(r'\S+').allMatches(note.content).length;
    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 6, 20, 8),
      child: Row(
        children: [
          Expanded(child: Text(text, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(color: HudColors.textDim, fontSize: 12))),
          Text('$words ${words == 1 ? 'word' : 'words'}', style: const TextStyle(color: HudColors.textDim, fontSize: 12)),
        ],
      ),
    );
  }
}
