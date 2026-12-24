import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/models/note.dart';
import 'package:personal_ai_assistant_apps/services/notes_controller.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/views/notes_view.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_text.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_text_controller.dart';

/// Keeps notes like the service does, as far as the page needs it.
class FakeNotes {
  final List<Map<String, dynamic>> notes = [];
  final List<String> writes = [];
  final List<Map<String, dynamic>> bodies = [];
  List<Map<String, dynamic>> revisions = [];
  bool offline = false;

  Map<String, dynamic> add(String title, {String content = '', Map<String, dynamic> more = const {}}) {
    final note = {
      'id': 'n${notes.length + 1}', 'title': title, 'content': content, 'preview': content, 'notebook': 'Notes', 'tags': <String>[],
      'state': 'active', 'version': 1, 'updated_at': DateTime.now().toUtc().toIso8601String(), ...more,
    };
    notes.add(note);
    return note;
  }

  /// What Jarvis does through the MCP tools.
  void changeElsewhere(String id, String content) {
    final note = notes.firstWhere((n) => n['id'] == id);
    note.addAll({'content': content, 'version': (note['version'] as int) + 1, 'changed_by': 'assistant'});
  }

  Future<dynamic> call(String method, String path, {Map<String, dynamic>? body}) async {
    if (offline) throw const SocketException('offline');
    final uri = Uri.parse(path);
    final rest = uri.pathSegments.skip(1).toList();
    if (rest.firstOrNull == 'overview') {
      int count(String state) => notes.where((n) => n['state'] == state).length;
      final books = {for (final n in notes) if (n['state'] == 'active') n['notebook'] as String};
      return {
        'active': count('active'), 'archived': count('archived'), 'deleted': count('deleted'),
        'notebooks': [for (final b in books) {'name': b, 'count': notes.where((n) => n['notebook'] == b).length}],
        'tags': [{'name': 'home', 'count': 1}],
      };
    }
    if (method == 'GET' && rest.isEmpty) {
      final q = uri.queryParameters;
      final found = notes.where((n) =>
          n['state'] == q['state'] &&
          (q['notebook'] == null || n['notebook'] == q['notebook']) &&
          (q['q'] == null || '${n['title']}${n['content']}'.toLowerCase().contains(q['q']!.toLowerCase())));
      return {'items': [for (final n in found) {...n}..remove('content')]};
    }
    if (method == 'POST' && rest.isEmpty) {
      writes.add('POST');
      bodies.add(body!);
      return {...add('', more: body)};
    }
    final note = notes.where((n) => n['id'] == rest.first).firstOrNull;
    if (note == null) throw const HttpException('HTTP 404: {"detail": "This note does not exist."}');
    if (method == 'GET') return rest.length > 1 ? {'items': revisions} : {...note};
    writes.add('$method ${rest.join('/')}');
    if (method == 'PATCH') {
      if (body!['base_version'] != note['version']) throw const HttpException('HTTP 409: {"detail": "changed"}');
      bodies.add(body);
      note.addAll({...body}..remove('base_version'));
    } else {
      note['state'] = method == 'DELETE' ? 'deleted' : const {'archive': 'archived', 'restore': 'active'}[rest.last] ?? note['state'];
      if (rest.last == 'purge') notes.remove(note);
    }
    note['version'] = (note['version'] as int) + 1;
    return {...note};
  }
}

/// Keeps tasks and reminders like the service does.
class FakePlanner {
  final todos = <Map<String, dynamic>>[];
  final reminders = <Map<String, dynamic>>[];

  Future<dynamic> call(String method, String path, {Map<String, dynamic>? body}) async {
    final parts = Uri.parse(path).pathSegments;
    final list = parts.first == 'todos' ? todos : reminders;
    if (method == 'GET') return {'items': path.contains('deleted') ? [] : list};
    if (method == 'POST') {
      list.add({'id': '${parts.first}${list.length}', ...body!});
      return list.last;
    }
    return list.firstWhere((item) => item['id'] == parts[1])..addAll(body!);
  }
}

class _Owner extends StatefulWidget {
  final NotesController notes;
  final PlannerController? planner;

  const _Owner(this.notes, [this.planner]);

  @override
  State<_Owner> createState() => _OwnerState();
}

class _OwnerState extends State<_Owner> {
  @override
  void dispose() {
    widget.notes.dispose();
    widget.planner?.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => Scaffold(body: NotesView(notes: widget.notes, planner: widget.planner));
}

TextEditingValue at(String text, [int? cursor]) =>
    TextEditingValue(text: text, selection: TextSelection.collapsed(offset: cursor ?? text.length));

void main() {
  late FakeNotes service;
  late NotesController notes;

  setUp(() {
    service = FakeNotes();
    notes = NotesController(service.call, saveDelay: const Duration(milliseconds: 50), retryDelay: const Duration(milliseconds: 200));
  });

  Future<void> open(WidgetTester tester, {Size size = const Size(1200, 760), PlannerController? planner}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(theme: buildHudTheme(), home: _Owner(notes, planner)));
    await tester.pumpAndSettle();
  }

  group('Text', () {
    test('Enter goes on with a list and ends an empty item', () {
      TextEditingValue enter(String text) => NoteTyping().formatEditUpdate(at(text), at('$text\n'));
      expect(enter('- [x] milk').text, '- [x] milk\n- [ ] ');
      expect(enter('  - milk').text, '  - milk\n  - ');
      expect(enter('9. nine').text, '9. nine\n10. ');
      expect(enter('- milk\n- ').text, '- milk\n');
      expect(enter('plain').text, 'plain\n');
    });

    TextEditingValue typing(String before, String after, int cursorBefore, int cursorAfter) =>
        NoteTyping().formatEditUpdate(at(before, cursorBefore), at(after, cursorAfter));

    test('Enter before the words of an item makes room above it', () {
      expect(typing('- [ ] milk', '- [ ] \nmilk', 6, 7).text, '- [ ] \n- [ ] milk');
    });

    test('Backspace takes a mark away as one piece', () {
      final result = typing('a\n- [ ] milk', 'a\n- [ ]milk', 8, 7);
      expect((result.text, result.selection.start), ('a\nmilk', 2));
      expect(typing('- [ ] milk', '- [ ] mlk', 8, 7).text, '- [ ] mlk');
    });

    test('Delete at the end of a line joins it with the words of the next', () {
      expect(typing('- a\n- b', '- a- b', 3, 3).text, '- ab');
    });

    test('Two brackets make a box', () {
      expect(typing('x\n[]', 'x\n[] ', 4, 5).text, 'x\n- [ ] ');
      expect(typing('- [ ]', '- [ ] ', 5, 6).text, '- [ ] ');
      expect(typing('see []', 'see [] ', 6, 7).text, 'see [] ');
    });

    test('Items move to the right and back', () {
      final deeper = indentLines(at('- a\ntext'.substring(0, 3)), deeper: true);
      expect(deeper.text, '  - a');
      expect(indentLines(deeper, deeper: false).text, '- a');
      expect(indentLines(at('text'), deeper: true).text, 'text');
    });

    test('The cursor is never inside a drawn mark', () {
      final note = NoteTextController()..text = 'top\n- [ ] milk';
      addTearDown(note.dispose);
      void moveTo(int offset) => note.selection = TextSelection.collapsed(offset: offset);
      moveTo(10);
      moveTo(9); // the left arrow at the start of the words
      expect(note.selection.start, 3);
      moveTo(4); // the right arrow at the end of the line above
      expect(note.selection.start, 10);
      moveTo(12);
      moveTo(4); // Home
      expect(note.selection.start, 10);
      note.selection = const TextSelection(baseOffset: 12, extentOffset: 6);
      expect(note.selection.extentOffset, 4);
    });
  });

  testWidgets('Every character of a note is drawn, so the cursor fits', (tester) async {
    await tester.pumpWidget(const SizedBox());
    final note = NoteTextController();
    addTearDown(note.dispose);
    const text = '# Title\n\n- [ ] one **bold** and `code`\n  - [x] done ~~old~~\n* point\n12. twelfth *it*\n> said\n---\n'
        '```\n- [ ] code\n```\nhttps://example.com ব্যাগ';
    note.value = const TextEditingValue(text: text, selection: TextSelection.collapsed(offset: 20), composing: TextRange(start: 16, end: 24));
    final span = note.buildTextSpan(context: tester.element(find.byType(SizedBox)), withComposing: true);
    final shown = span.toPlainText();
    expect(shown.length, text.length);
    final box = String.fromCharCode(Icons.check_box_outline_blank.codePoint);
    expect(shown.split('\n')[2], startsWith('$box ['));
    expect(shown, contains('\u2022 point'));
    expect(shown, contains('- [ ] code'));
  });

  group('Buttons', () {
    test('A mark is put on lines and take it away', () {
      final marked = toggleLines(at('- milk\neggs', 2), '- [ ] ');
      expect(marked.text, '- [ ] milk\neggs');
      expect(toggleLines(marked, '- [ ] ').text, 'milk\neggs');
      const both = TextEditingValue(text: 'a\nb', selection: TextSelection(baseOffset: 0, extentOffset: 3));
      expect(toggleLines(both, '- ').text, '- a\n- b');
      expect(wrapSelection(both, '**').text, '**a\nb**');
      expect(wrapSelection(at(''), '**').selection.start, 2);
    });

    test('A box is ticked by its line', () {
      expect(toggleStep('# x\n- [ ] a\n- [X] b', 1), '# x\n- [x] a\n- [X] b');
      expect(toggleStep('# x\n- [ ] a\n- [X] b', 2), '# x\n- [ ] a\n- [ ] b');
      expect(toggleStep('plain', 0), 'plain');
    });

    test('Two changes are joined when one only added text', () {
      expect(mergeTexts('a', 'a b', 'a\n- c'), 'a b\n- c');
      expect(mergeTexts('a', 'a', 'z'), 'z');
      expect(mergeTexts('a', 'mine', 'theirs'), 'mine');
    });
  });

  testWidgets('A new note is saved while typing, once', (tester) async {
    await open(tester);
    await tester.tap(find.byKey(const Key('notes-new')));
    await tester.pumpAndSettle();
    expect(service.writes, isEmpty, reason: 'an empty note is not kept');
    await tester.enterText(find.byKey(const Key('note-title')), 'বাজার');
    await tester.enterText(find.byKey(const Key('note-content')), '- [ ] ডিম');
    await tester.pumpAndSettle(const Duration(milliseconds: 60));
    expect(service.writes, ['POST']);
    expect(service.bodies.single, containsPair('content', '- [ ] ডিম'));
    await tester.enterText(find.byKey(const Key('note-content')), '- [ ] ডিম\n- [ ] দুধ');
    await tester.pumpAndSettle(const Duration(milliseconds: 60));
    expect(service.writes, ['POST', 'PATCH n1']);
    expect(service.bodies.last.keys, unorderedEquals(['content', 'base_version']));
    expect(find.textContaining('Saved'), findsOneWidget);
  });

  testWidgets('Boxes can be ticked in a formatted note', (tester) async {
    service.add('Trip', content: '# Plan\n- [ ] Pack **bags**');
    await open(tester);
    await tester.tap(find.text('Trip'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('note-read')));
    await tester.pumpAndSettle();
    expect(find.text('Pack bags', findRichText: true), findsOneWidget);
    await tester.tap(find.byKey(const Key('note-step-1')));
    await tester.pumpAndSettle(const Duration(milliseconds: 60));
    expect(service.notes.single['content'], '# Plan\n- [x] Pack **bags**');
    await tester.tap(find.byKey(const Key('note-write')));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('note-content')), findsOneWidget);
  });

  testWidgets('A box is ticked by a click while writing', (tester) async {
    service.add('Trip', content: 'Plan\n- [ ] Pack\n- [ ] Go');
    await open(tester);
    await tester.tap(find.text('Trip'));
    await tester.pumpAndSettle();
    final render = tester.state<EditableTextState>(find.descendant(of: find.byKey(const Key('note-content')), matching: find.byType(EditableText))).renderEditable;
    Offset at(int offset) => render.localToGlobal(render.getLocalRectForCaret(TextPosition(offset: offset)).center);
    await tester.tapAt(at(16) + const Offset(6, 0));
    await tester.pumpAndSettle(const Duration(milliseconds: 60));
    expect(service.notes.single['content'], 'Plan\n- [ ] Pack\n- [x] Go');
    await tester.tapAt(at(24));
    await tester.pumpAndSettle(const Duration(milliseconds: 400));
    expect(service.notes.single['content'], 'Plan\n- [ ] Pack\n- [x] Go', reason: 'a click on the words only moves the cursor');
  });

  testWidgets('A note has tasks and reminders of its own', (tester) async {
    service.add('Trip', content: 'x');
    final work = FakePlanner()
      ..todos.addAll([{'id': 'a', 'title': 'Book the hotel', 'note_id': 'n1'}, {'id': 'b', 'title': 'Buy a bag'}])
      ..reminders.add({'id': 'r', 'title': 'Of the hotel', 'trigger_at': '2030-01-01T10:00:00Z', 'note_id': 'n1', 'metadata': {'todo_id': 'a'}});
    final planner = PlannerController(work.call);
    await planner.refresh();
    await open(tester, planner: planner);
    await tester.tap(find.text('Trip'));
    await tester.pumpAndSettle();
    expect(find.byKey(const Key('note-link-a')), findsOneWidget);
    expect(find.text('Book the hotel'), findsNWidgets(2), reason: 'in the list and in the open note');
    expect(find.textContaining('Of the hotel'), findsNothing, reason: 'the task shows its own reminder');

    Future<void> add(String way) async {
      await tester.tap(find.byKey(const Key('note-link-add')));
      await tester.pumpAndSettle();
      await tester.tap(find.text(way));
      await tester.pumpAndSettle();
    }

    await add('Link existing');
    await tester.enterText(find.byKey(const Key('choose-search')), 'bag');
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(ListTile, 'Buy a bag'));
    await tester.pumpAndSettle();
    expect(work.todos[1]['note_id'], 'n1');

    await tester.tap(find.descendant(of: find.byKey(const Key('note-link-a')), matching: find.byTooltip('Remove the link')));
    await tester.pumpAndSettle();
    expect(work.todos[0], containsPair('note_id', null));

    await add('New task');
    expect(find.descendant(of: find.byKey(const Key('planner-note')), matching: find.text('Trip')), findsOneWidget);
    await tester.tap(find.text('Add task'));
    await tester.pumpAndSettle();
    expect(work.todos.last, allOf(containsPair('title', 'Trip'), containsPair('note_id', 'n1')));
    planner.reminders = [];
  });

  testWidgets('The list and the open note name the linked tasks with their time', (tester) async {
    service
      ..add('Battery', content: 'x')
      ..add('Other', content: 'y');
    final now = DateTime.now();
    final at = DateTime(now.year, now.month, now.day, 15, 23).toUtc().toIso8601String();
    final work = FakePlanner()..todos.add({'id': 'a', 'title': 'Check it', 'note_id': 'n1', 'remind_at': at});
    final planner = PlannerController(work.call);
    await open(tester, planner: planner); // the page loads the tasks itself
    expect(find.text('Today, 3:23 PM  ·  Check it'), findsOneWidget);

    await tester.tap(find.text('Battery'));
    await tester.pumpAndSettle();
    expect(find.text('Linked:'), findsOneWidget);
    expect(find.descendant(of: find.byKey(const Key('note-link-a')), matching: find.text('Today, 3:23 PM  ·  Check it')), findsOneWidget);

    for (final (i, title) in ['Second', 'Third'].indexed) {
      work.todos.add({'id': 'b$i', 'title': title, 'note_id': 'n1'});
    }
    await planner.refresh();
    await tester.pumpAndSettle();
    expect(find.text('1 more linked'), findsOneWidget);

    await tester.tap(find.text('Other'));
    await tester.pumpAndSettle();
    expect(find.text('Linked:'), findsNothing);
  });

  testWidgets('What Jarvis adds appears in the open note, also while the user types', (tester) async {
    service.add('Shopping', content: 'milk');
    await open(tester);
    await tester.tap(find.text('Shopping'));
    await tester.pumpAndSettle();
    service.changeElsewhere('n1', 'milk\neggs');
    await notes.refresh();
    await tester.pumpAndSettle();
    expect(find.text('milk\neggs'), findsWidgets);
    expect(find.textContaining('Jarvis changed it'), findsOneWidget);

    await tester.enterText(find.byKey(const Key('note-content')), 'fresh milk\neggs');
    service.changeElsewhere('n1', 'milk\neggs\nbread');
    await tester.pumpAndSettle(const Duration(milliseconds: 60));
    expect(service.notes.single['content'], 'fresh milk\neggs\nbread');
    expect(notes.open!.content, 'fresh milk\neggs\nbread');
    expect(notes.notice, isNull);

    await tester.enterText(find.byKey(const Key('note-content')), 'my own text');
    service.changeElsewhere('n1', 'something else');
    await tester.pumpAndSettle(const Duration(milliseconds: 60));
    expect(service.notes.single['content'], 'my own text');
    expect(find.textContaining('That version is in the history'), findsOneWidget);
  });

  testWidgets('Nothing typed is lost while the service is away', (tester) async {
    service.add('Idea', content: 'one');
    await open(tester);
    await tester.tap(find.text('Idea'));
    await tester.pumpAndSettle();
    service.offline = true;
    await tester.enterText(find.byKey(const Key('note-content')), 'one two');
    await tester.pump(const Duration(milliseconds: 60));
    await tester.pump();
    expect(find.textContaining('Not saved yet'), findsOneWidget);
    await notes.startNew();
    expect(notes.open!.content, 'one two', reason: 'the note stays open until it is saved');
    service.offline = false;
    await tester.pump(const Duration(milliseconds: 250));
    await tester.pumpAndSettle();
    expect(service.notes.single['content'], 'one two');
    expect(notes.error, isNull);
  });

  testWidgets('Deleting can be undone, and only the trash deletes for good', (tester) async {
    service.add('Old');
    await open(tester);
    await tester.tap(find.text('Old'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('note-menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete'));
    await tester.pumpAndSettle();
    expect(service.notes.single['state'], 'deleted');
    await tester.tap(find.text('Undo'));
    await tester.pumpAndSettle();
    expect(service.notes.single['state'], 'active');

    await notes.delete('n1');
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('notes-trash')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Old'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Delete forever'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    expect(service.notes, hasLength(1));
    await tester.tap(find.text('Delete forever'));
    await tester.pumpAndSettle();
    await tester.tap(find.widgetWithText(FilledButton, 'Delete forever'));
    await tester.pumpAndSettle();
    expect(service.notes, isEmpty);
  });

  testWidgets('Labels of an empty new note never block the app, and are saved with the first words', (tester) async {
    service.add('Old', more: {'notebook': 'Work'});
    await open(tester);
    await tester.tap(find.byKey(const Key('notes-new')));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('note-notebook')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Work').last);
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Keep at the top'));
    await tester.enterText(find.byKey(const Key('note-title')), ' '); // still empty
    await tester.pumpAndSettle(const Duration(milliseconds: 60));
    expect(service.writes, isEmpty);
    expect(find.text('New note'), findsWidgets);
    await tester.enterText(find.byKey(const Key('note-title')), 'Plan');
    await tester.pumpAndSettle(const Duration(milliseconds: 60));
    expect(service.writes, ['POST']);
    expect(service.bodies.single, allOf(containsPair('title', 'Plan'), containsPair('notebook', 'Work'), containsPair('pinned', true)));
  });

  testWidgets('Notebook, tag, pin and privacy are saved at once', (tester) async {
    service.add('Idea');
    await open(tester);
    await tester.tap(find.text('Idea'));
    await tester.pumpAndSettle();
    await tester.tap(find.byTooltip('Keep at the top'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('note-add-tag')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('name-field')), '#work');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('note-menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Hide from Jarvis'));
    await tester.pumpAndSettle();
    expect(service.notes.single, allOf(containsPair('pinned', true), containsPair('tags', ['work']), containsPair('private', true)));
    expect(find.text('Private'), findsOneWidget);
  });

  testWidgets('Searching asks the service, and the keyboard starts a note', (tester) async {
    service.add('Rent');
    service.add('Trip');
    await open(tester);
    await tester.enterText(find.byKey(const Key('notes-search')), 'rent');
    await tester.pumpAndSettle(const Duration(milliseconds: 350));
    expect(find.text('Trip'), findsNothing);
    expect(find.text('Rent'), findsOneWidget);
    await tester.sendKeyDownEvent(LogicalKeyboardKey.control);
    await tester.sendKeyEvent(LogicalKeyboardKey.keyN);
    await tester.sendKeyUpEvent(LogicalKeyboardKey.control);
    await tester.pumpAndSettle();
    expect(notes.open!.isDraft, isTrue);
  });

  testWidgets('An earlier version can be brought back', (tester) async {
    service.add('Idea', content: 'new');
    service.revisions = [{'version': 3, 'title': 'Idea', 'content': 'old text', 'changed_by': 'assistant', 'updated_at': '2026-12-01T10:00:00Z'}];
    await open(tester);
    await tester.tap(find.text('Idea'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('note-menu')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('History'));
    await tester.pumpAndSettle();
    expect(find.text('by Jarvis'), findsOneWidget);
    await tester.tap(find.text('Bring this back'));
    await tester.pumpAndSettle();
    expect(service.writes, ['POST n1/undo']);
  });

  for (final size in const [Size(1200, 700), Size(700, 600), Size(390, 700)]) {
    testWidgets('The page fits ${size.width.toInt()} px', (tester) async {
      service.add('A very long title that does not fit into the list of notes at all', content: '- [ ] step\n' * 30, more: {
        'tags': ['one', 'a rather long tag name here'], 'color': 'blue', 'steps_total': 30, 'notebook': 'A notebook with a long name',
      });
      await open(tester, size: size);
      await tester.tap(find.textContaining('A very long title'));
      await tester.pumpAndSettle();
      expect(notes.open?.id, 'n1');
      await tester.tap(find.byKey(const Key('note-write')));
      await tester.pumpAndSettle();
      expect(tester.takeException(), isNull);
      if (size.width < 600) {
        await tester.tap(find.byTooltip('Back to the list'));
        await tester.pumpAndSettle();
        expect(notes.open, isNull);
      }
    });
  }

  test('A note without a title is named by its first line', () {
    expect(Note(updatedAt: DateTime.now(), preview: 'first\nsecond').name, 'first');
    expect(Note(updatedAt: DateTime.now()).name, 'Untitled');
  });
}
