import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/main.dart';
import 'package:personal_ai_assistant_apps/models/approval.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/models/memory.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/models/today_item.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/command_hub.dart';
import 'package:personal_ai_assistant_apps/widgets/dynamic_chat_bubble.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_clock.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/land_outlines.dart';

/// The built-in test font is far wider than real text, so layout checks need the fonts the app really uses.
const _windowsFonts = {
  'Roboto': r'C:\Windows\Fonts\segoeui.ttf',
  'Cascadia Mono': r'C:\Windows\Fonts\CascadiaMono.ttf',
};

Future<void> _loadWindowsFonts() async {
  for (final MapEntry(key: family, value: path) in _windowsFonts.entries) {
    final bytes = File(path).readAsBytesSync();
    await (FontLoader(family)..addFont(Future.value(ByteData.sublistView(bytes)))).load();
  }
}

void main() {
  final hasFonts = _windowsFonts.values.every((path) => File(path).existsSync());
  final now = DateTime(2026, 5, 4, 10);

  ReminderItem reminder(String title, Duration after, {String status = 'pending'}) => ReminderItem(
        id: title,
        title: title,
        triggerAt: now.add(after),
        status: status,
        targetDevice: 'any',
        createdAt: now,
      );

  TaskItem task(String title, String status, {Duration age = Duration.zero}) => TaskItem(
        id: title,
        title: title,
        status: status,
        priority: 'normal',
        targetDevice: 'windows',
        createdAt: now.subtract(age),
        updatedAt: now.subtract(age),
      );

  MemoryEntryItem memory(String content, double importance) =>
      MemoryEntryItem(id: content, content: content, category: 'note', importance: importance, createdAt: now);

  test('The most urgent things come first and memories only fill the rest', () {
    final items = pickTodayItems(
      now: now,
      approvals: [
        ApprovalItem(id: 'a', taskId: 't', actionType: 'move', description: 'Move 3 files', status: 'pending', createdAt: now),
      ],
      reminders: [
        reminder('Later today', const Duration(hours: 5)),
        reminder('Soon', const Duration(minutes: 20)),
        reminder('Next week', const Duration(days: 7)),
        reminder('Dismissed', const Duration(hours: 1), status: 'dismissed'),
      ],
      tasks: [task('Running', 'running')],
      memories: [memory('Likes tea', 0.9)],
    );
    expect(items.map((i) => i.title), ['Move 3 files', 'Soon', 'Later today']);
  });

  test('Old failures and finished tasks are left out', () {
    final items = pickTodayItems(
      now: now,
      approvals: const [],
      reminders: const [],
      tasks: [task('Old', 'failed', age: const Duration(days: 3)), task('Done', 'completed'), task('Broken', 'failed')],
      memories: [memory('Less important', 0.2), memory('Important', 0.9)],
    );
    expect(items.map((i) => i.title), ['Broken', 'Important', 'Less important']);
  });

  test('The globe knows land from sea', () {
    expect(isLand(23.8, 90.4), isTrue, reason: 'Dhaka');
    expect(isLand(39, -98), isTrue, reason: 'Kansas');
    expect(isLand(-25, 134), isTrue, reason: 'Australia');
    expect(isLand(20, 5), isTrue, reason: 'Sahara');
    expect(isLand(0, -140), isFalse, reason: 'Pacific');
    expect(isLand(35, -40), isFalse, reason: 'Atlantic');
    expect(isLand(-20, 80), isFalse, reason: 'Indian Ocean');
  });

  testWidgets('The hub lists real agents and explains an empty list', (tester) async {
    Widget hub(List<AgentWorkerItem> workers) => MaterialApp(
          home: SizedBox(
            width: 640,
            height: 300,
            child: CommandHub(
              suggestions: const [],
              workers: workers,
              traces: const [],
              isOnline: true,
              animate: false,
              onOpenTasks: () {},
            ),
          ),
        );
    await tester.pumpWidget(hub(const []));
    await tester.tap(find.text('AGENTS'));
    await tester.pump();
    expect(find.textContaining('appear here when the services are running'), findsOneWidget);

    await tester.pumpWidget(hub(const [
      AgentWorkerItem(role: 'file_agent', label: 'File Agent', state: 'working', currentTaskTitle: 'Sorting PDFs'),
    ]));
    expect(find.text('WORKING'), findsOneWidget);
    expect(find.text('Sorting PDFs'), findsOneWidget);
  });

  testWidgets('The activity list says which agent did what', (tester) async {
    await tester.pumpWidget(
      MaterialApp(
        home: SizedBox(
          width: 640,
          height: 300,
          child: CommandHub(
            suggestions: const [],
            workers: const [AgentWorkerItem(role: 'screen_agent', label: 'Screen Agent', state: 'idle')],
            traces: [
              AgentTraceItem(
                id: 't1',
                ts: DateTime(2026, 12, 23, 23, 3),
                agentRole: 'screen_agent',
                kind: 'status',
                title: 'Completed',
                detail: 'Looked at the screen',
              ),
            ],
            isOnline: true,
            animate: false,
            onOpenTasks: () {},
          ),
        ),
      ),
    );
    await tester.tap(find.text('ACTIVITY'));
    await tester.pump();
    expect(find.textContaining('Screen Agent  Completed — Looked at the screen'), findsOneWidget);
  });

  test('Jarvis may turn on Screen himself unless the user forbids it', () {
    expect(CharacterProfileItem.fromJson(const {}).screenAutoEnabled, isTrue);
    expect(CharacterProfileItem.fromJson(const {'screen_auto_enabled': false}).screenAutoEnabled, isFalse);
  });

  testWidgets('Animations run while active and stop when paused', (tester) async {
    late ValueListenable<double> seconds;
    Widget clock(bool active) => MaterialApp(
          home: HudClock(
            active: active,
            builder: (context, value) {
              seconds = value;
              return const SizedBox();
            },
          ),
        );
    await tester.pumpWidget(clock(true));
    final start = seconds.value;
    await tester.pump(const Duration(seconds: 2));
    expect(seconds.value - start, closeTo(2, 0.3));

    await tester.pumpWidget(clock(false));
    final paused = seconds.value;
    await tester.pump(const Duration(seconds: 2));
    expect(seconds.value, paused);
  });

  testWidgets('A file result fits the narrow chat column', (tester) async {
    await tester.runAsync(_loadWindowsFonts);
    await tester.pumpWidget(
      const MaterialApp(
        home: Material(
          child: Center(
            child: SizedBox(
              width: 300,
              child: DynamicChatBubble(
                message: {'role': 'assistant', 'text': 'Found it. [report.pdf](file:///C:/Docs/report.pdf)'},
              ),
            ),
          ),
        ),
      ),
    );
    expect(tester.takeException(), isNull);
  }, skip: !hasFonts);

  testWidgets('A list of files keeps the names readable in the narrow chat column', (tester) async {
    await tester.runAsync(_loadWindowsFonts);
    final list = [
      'Files found in your **Documents and workspace folders**: 3 items',
      for (final name in ['Applicant_CV_final.pdf', 'Another person resume.docx', 'notes.txt'])
        '- 📄 [$name](file:///C:/Users/me/Documents/${Uri.encodeComponent(name)}) — `129,050 bytes • 2026-12-11`',
    ].join('\n');
    await tester.pumpWidget(
      MaterialApp(
        home: Material(
          child: Center(
            child: SizedBox(width: 300, child: DynamicChatBubble(message: {'role': 'assistant', 'text': list})),
          ),
        ),
      ),
    );
    expect(tester.takeException(), isNull);
    expect(find.byTooltip('Quick Actions'), findsNWidgets(3));
    expect(tester.getSize(find.text('Applicant_CV_final.pdf')).width, greaterThan(100));
  }, skip: !hasFonts);

  for (final size in const [Size(1920, 1000), Size(1280, 680), Size(1090, 560), Size(900, 640), Size(420, 760)]) {
    testWidgets('Every page fits a ${size.width.toInt()}x${size.height.toInt()} window', (tester) async {
      await tester.runAsync(_loadWindowsFonts);
      tester.view.physicalSize = size;
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(const JarvisAssistantApp());
      await tester.pump(const Duration(milliseconds: 100));
      expect(tester.takeException(), isNull);
      if (size.width < 750) return;

      for (final page in ['CHAT', 'TASKS', 'NOTES', 'AGENTS', 'FILES', 'SYSTEM', 'TOOLS', 'HOME']) {
        await tester.tap(find.text(page).first);
        await tester.pump(const Duration(milliseconds: 100));
        expect(tester.takeException(), isNull, reason: page);
      }
      for (final node in ['MEMORY', 'SKILLS', 'SETTINGS']) {
        await tester.tap(find.text(node));
        await tester.pump(const Duration(milliseconds: 100));
        expect(tester.takeException(), isNull, reason: node);
        await tester.tap(find.text('HOME'));
        await tester.pump(const Duration(milliseconds: 100));
      }
    }, skip: !hasFonts);
  }
}
