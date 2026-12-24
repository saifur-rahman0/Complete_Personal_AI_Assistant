import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/repeat_rule.dart';
import 'package:personal_ai_assistant_apps/models/todo.dart';
import 'package:personal_ai_assistant_apps/models/today_item.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/views/planner_view.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/reminder_alerts.dart';

/// Keeps tasks and reminders like the service does, as far as the page needs it.
class FakeService {
  final Map<String, List<Map<String, dynamic>>> items = {'todos': [], 'reminders': []};
  final List<String> calls = [];
  final List<Map<String, dynamic>> bodies = [];
  String? refusal;

  Future<dynamic> call(String method, String path, {Map<String, dynamic>? body}) async {
    final parts = Uri.parse(path);
    final [kind, ...rest] = parts.pathSegments;
    final all = items[kind]!;
    if (method == 'GET') {
      final wanted = parts.queryParameters['status'];
      final shown = all.where((i) => wanted == null ? kind == 'reminders' || i['status'] != 'deleted' : i['status'] == wanted);
      return {'items': shown.toList()};
    }
    calls.add('$method $path');
    bodies.add(body ?? {});
    if (refusal != null) throw HttpException('HTTP 422: {"detail": "$refusal"}');
    if (rest.isEmpty) {
      all.add({'id': 'new-${all.length}', 'status': kind == 'todos' ? 'open' : 'pending', ...body!});
      return all.last;
    }
    final item = all.firstWhere((i) => i['id'] == rest.first);
    if (method == 'PATCH') item.addAll(body!);
    if (method == 'DELETE') item['status'] = kind == 'todos' ? 'deleted' : 'cancelled';
    if (rest.length > 1) {
      final open = kind == 'todos' ? 'open' : 'pending';
      item['status'] = {'complete': 'done', 'dismiss': 'dismissed'}[rest[1]] ?? open;
    }
    return item;
  }

  void todo(String title, {DateTime? due, Map<String, dynamic> more = const {}}) =>
      items['todos']!.add({'id': title, 'title': title, 'status': 'open', 'due_at': due?.toUtc().toIso8601String(), ...more});

  void reminder(String title, DateTime at, {String status = 'pending', Map<String, dynamic> more = const {}}) => items['reminders']!
      .add({'id': title, 'title': title, 'status': status, 'trigger_at': at.toUtc().toIso8601String(), ...more});
}

/// Ends the planner together with the page, as the app does.
class _Owner extends StatefulWidget {
  final PlannerController planner;
  final Widget child;

  const _Owner(this.planner, this.child);

  @override
  State<_Owner> createState() => _OwnerState();
}

class _OwnerState extends State<_Owner> {
  @override
  void dispose() {
    widget.planner.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.child;
}

void main() {
  const fonts = {
    'Roboto': r'C:\Windows\Fonts\segoeui.ttf',
    'Cascadia Mono': r'C:\Windows\Fonts\CascadiaMono.ttf',
  };
  final hasFonts = fonts.values.every((path) => File(path).existsSync());
  final now = DateTime.now();
  final noon = DateTime(now.year, now.month, now.day, 12);
  late FakeService service;
  late PlannerController planner;

  setUp(() {
    service = FakeService();
    planner = PlannerController(service.call);
  });

  Future<void> open(WidgetTester tester, {Size size = const Size(1000, 760), Widget? child}) async {
    tester.view.physicalSize = size;
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(
      MaterialApp(theme: buildHudTheme(), home: _Owner(planner, Scaffold(body: child ?? PlannerView(planner: planner)))),
    );
    await tester.pumpAndSettle();
  }

  test('Models read what the service sends', () {
    final todo = TodoItem.fromJson({
      'id': 't', 'title': 'x', 'priority': 'urgent', 'list_name': 'Work', 'all_day': true,
      'due_at': noon.toUtc().toIso8601String(),
      'repeat': {'frequency': 'weekly', 'interval': 2, 'weekdays': [6, 1]},
      'subtasks': [{'id': 's', 'title': 'a', 'done': true}],
    });
    expect(todo.priority, TodoPriority.urgent);
    expect(todo.repeat!.label, 'Every 2 weeks on Sun, Tue');
    expect(todo.subtasks.single.done, isTrue);
    expect(todo.isOverdue(DateTime(now.year, now.month, now.day, 23)), isFalse, reason: 'the day is not over');
    expect(todo.isOverdue(DateTime(now.year, now.month, now.day + 1, 0, 1)), isTrue);
    expect(const RepeatRule(frequency: RepeatFrequency.daily).label, 'Every day');
  });

  test('Dates are named like people name them', () {
    final day = DateTime(2026, 12, 23, 21);
    expect(whenLabel(DateTime(2026, 12, 23, 0, 5), day), 'Today, 12:05 AM');
    expect(whenLabel(DateTime(2026, 12, 24, 15), day), 'Tomorrow, 3:00 PM');
    expect(whenLabel(DateTime(2027, 1, 2), day, allDay: true), 'Sat, 2 Jan 2027');
  });

  test('Today shows open tasks that are due', () {
    final items = pickTodayItems(
      now: now, approvals: const [], tasks: const [], memories: const [], reminders: const [],
      todos: [TodoItem(id: 'a', title: 'Pay', dueAt: noon, allDay: true), TodoItem(id: 'b', title: 'Later', dueAt: noon.add(const Duration(days: 4)))],
    );
    expect(items.map((i) => i.title), ['Pay']);
  });

  testWidgets('Tasks and reminders are sorted into their sections', (tester) async {
    service
      ..todo('Pay the bill', due: noon.subtract(const Duration(days: 2)))
      ..todo('Dentist', due: noon.add(const Duration(days: 3)))
      ..todo('Someday')
      ..reminder('Drink water', noon.add(const Duration(days: 1)))
      ..reminder('Rings with the bill', noon.add(const Duration(days: 1)), more: {'metadata': {'todo_id': 'Pay the bill'}});
    await open(tester);
    expect(find.text('Pay the bill'), findsOneWidget);
    expect(find.text('Overdue  1'), findsOneWidget);
    expect(find.text('Dentist'), findsNothing);

    await tester.tap(find.byKey(const Key('planner-upcoming')));
    await tester.pumpAndSettle();
    expect(find.text('Dentist'), findsOneWidget);
    expect(find.text('Drink water'), findsOneWidget);
    expect(find.text('Rings with the bill'), findsNothing, reason: 'its task is shown instead');

    await tester.tap(find.byKey(const Key('planner-tasks')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('planner-search')), 'some');
    await tester.pumpAndSettle();
    expect(find.text('Someday'), findsOneWidget);
    expect(find.text('Dentist'), findsNothing);
  });

  testWidgets('A task with only a reminder time belongs to the day of the reminder', (tester) async {
    service
      ..todo('Check the battery', more: {'remind_at': noon.toUtc().toIso8601String()})
      ..todo('Call home', more: {'remind_at': noon.add(const Duration(days: 2)).toUtc().toIso8601String()})
      ..todo('Someday');
    await open(tester);
    expect(find.text('Check the battery'), findsOneWidget);
    expect(find.text('Today  1'), findsOneWidget);
    expect(find.text('Today, 12:00 PM'), findsOneWidget, reason: 'the time is not said twice');
    expect(find.text('Call home'), findsNothing);

    await tester.tap(find.byKey(const Key('planner-upcoming')));
    await tester.pumpAndSettle();
    expect(find.text('Call home'), findsOneWidget);

    await tester.tap(find.byKey(const Key('planner-tasks')));
    await tester.pumpAndSettle();
    expect(find.text('No date  1'), findsOneWidget);
  });

  testWidgets('A task can be added, finished, deleted and restored', (tester) async {
    await open(tester);
    await tester.enterText(find.byKey(const Key('planner-quick-add')), 'Buy milk');
    await tester.testTextInput.receiveAction(TextInputAction.done);
    await tester.pumpAndSettle();
    expect(service.bodies.single, containsPair('all_day', true));
    expect(find.text('Buy milk'), findsOneWidget);

    await tester.tap(find.byType(Checkbox));
    await tester.pumpAndSettle();
    expect(find.text('Buy milk'), findsNothing);
    await tester.tap(find.text('Undo'));
    await tester.pumpAndSettle();
    expect(find.text('Buy milk'), findsOneWidget);

    await tester.tap(find.byTooltip('Delete'));
    await tester.pumpAndSettle();
    await tester.tap(find.byKey(const Key('planner-trash')));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Restore'));
    await tester.pumpAndSettle();
    expect(find.text('The trash is empty.'), findsOneWidget);
    expect(service.items['todos']!.single['status'], 'open');
  });

  testWidgets('Editing sends only what changed', (tester) async {
    service.todo('Pay bill', due: noon, more: {'subtasks': [{'id': 's1', 'title': 'Find card', 'done': false}]});
    await open(tester);
    await tester.tap(find.text('Find card'));
    await tester.pumpAndSettle();
    expect((service.bodies.last['subtasks'] as List).single, {'id': 's1', 'title': 'Find card', 'done': true});

    await tester.tap(find.text('Pay bill'));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('planner-title')), 'Pay gas bill');
    await tester.tap(find.text('Urgent'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(service.bodies.last, {'title': 'Pay gas bill', 'priority': 'urgent'});
  });

  testWidgets('A repeating reminder can be made and a refusal keeps the form open', (tester) async {
    await open(tester);
    await tester.tap(find.text('New reminder'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Add reminder'));
    await tester.pumpAndSettle();
    expect(find.text('Give it a title first.'), findsOneWidget);

    await tester.enterText(find.byKey(const Key('planner-title')), 'ওষুধ খাওয়া');
    await tester.tap(find.text('Tomorrow 9 AM'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Does not repeat'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Every day').last);
    await tester.pumpAndSettle();
    service.refusal = 'Not possible';
    await tester.tap(find.text('Add reminder'));
    await tester.pumpAndSettle();
    expect(find.text('Not possible'), findsOneWidget);

    service.refusal = null;
    await tester.tap(find.text('Add reminder'));
    await tester.pumpAndSettle();
    expect(find.text('Add reminder'), findsNothing);
    expect(service.bodies.last['repeat'], containsPair('frequency', 'daily'));
    expect(DateTime.parse(service.bodies.last['trigger_at'] as String).toLocal(), DateTime(now.year, now.month, now.day + 1, 9));
  });

  testWidgets('A due reminder stays on the screen until it is answered', (tester) async {
    var sounds = 0;
    tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, (call) async {
      if (call.method == 'SystemSound.play' && call.arguments == 'SystemSoundType.alert') sounds++;
      return null;
    });
    addTearDown(() => tester.binding.defaultBinaryMessenger.setMockMethodCallHandler(SystemChannels.platform, null));
    service
      ..todo('Call mum')
      ..reminder('Call mum now', now, status: 'due', more: {'metadata': {'todo_id': 'Call mum'}})
      ..reminder('Stretch', now, status: 'due');
    await open(tester, child: ReminderAlerts(planner: planner));
    expect(find.text('Done'), findsNothing);
    await planner.refresh();
    await tester.pump();
    expect(find.text('Call mum now'), findsOneWidget);
    expect(sounds, 1);
    await tester.pump(const Duration(seconds: 21));
    expect(sounds, 2);

    await tester.tap(find.text('10 min').last);
    await tester.pump();
    expect(service.calls.last, 'POST reminders/Stretch/snooze');
    expect(find.text('Stretch'), findsNothing);

    await tester.tap(find.text('Done'));
    await tester.pump();
    expect(service.calls.last, 'POST todos/Call mum/complete');

    planner.hideAlert(ReminderItem.fromJson(service.items['reminders']!.first));
    await tester.pump();
    expect(find.text('Call mum now'), findsNothing);
    await tester.pump(const Duration(minutes: 1));
    expect(sounds, 2, reason: 'nothing is ringing any more');
  });

  for (final size in const [Size(1000, 760), Size(640, 560), Size(420, 760)]) {
    testWidgets('The page and the form fit ${size.width.toInt()}x${size.height.toInt()}', (tester) async {
      await tester.runAsync(() async {
        for (final MapEntry(key: family, value: path) in fonts.entries) {
          await (FontLoader(family)..addFont(Future.value(ByteData.sublistView(File(path).readAsBytesSync())))).load();
        }
      });
      service
        ..todo('A long title that has to wrap when the window is narrow, because it does not fit', due: noon.subtract(const Duration(days: 1)), more: {
          'priority': 'urgent', 'list_name': 'A list with a long name', 'notes': 'Some notes', 'remind_at': noon.toUtc().toIso8601String(),
          'repeat': {'frequency': 'weekly', 'interval': 2, 'weekdays': [0, 1, 2, 3]},
          'subtasks': [{'id': '1', 'title': 'One', 'done': true}],
        })
        ..reminder('Due', noon.subtract(const Duration(days: 1)), status: 'due');
      await open(tester, size: size);
      expect(tester.takeException(), isNull);
      await tester.tap(find.textContaining('A long title'));
      await tester.pumpAndSettle();
      expect(find.text('Edit task'), findsOneWidget);
      expect(tester.takeException(), isNull);
    }, skip: !hasFonts);
  }
}
