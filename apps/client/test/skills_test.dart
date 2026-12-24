import 'dart:io';

import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/skills/skills_panel.dart';

void main() {
  testWidgets('The user can add, change, remove and bring back a skill', (tester) async {
    tester.view.physicalSize = const Size(1000, 760);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final calls = <(String, String, Map<String, dynamic>?)>[];
    var refused = false;
    var loads = 0;
    Future<dynamic> service(String method, String path, {Map<String, dynamic>? body}) async {
      calls.add((method, path, body));
      if (refused) throw const HttpException('HTTP 422: {"detail": "The name is taken."}');
      return {'instructions_markdown': '1. Open it.'};
    }

    await tester.pumpWidget(MaterialApp(
      theme: buildHudTheme(),
      home: Scaffold(
        body: SkillsPanel(
          request: service,
          skills: const [
            {'name': 'play_youtube', 'description': 'Play a song', 'metadata': {'changed_by': 'jarvis'}},
          ],
          onChanged: () async => loads++,
        ),
      ),
    ));
    expect(find.text('Play youtube'), findsOneWidget);
    expect(find.text('Changed by Jarvis'), findsOneWidget);

    await tester.tap(find.byKey(const Key('skill-play_youtube')));
    await tester.pumpAndSettle();
    expect(find.text('1. Open it.'), findsOneWidget);
    await tester.enterText(find.byKey(const Key('skill-instructions')), '1. Open YouTube.');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(calls.last.$1, 'PATCH');
    expect(calls.last.$3, {'description': 'Play a song', 'instructions_markdown': '1. Open YouTube.'});

    await tester.tap(find.byTooltip('Remove this skill'));
    await tester.pumpAndSettle();
    expect(calls.last.$1, 'DELETE');
    await tester.tap(find.text('Undo'));
    await tester.pumpAndSettle();
    expect(calls.last.$2, 'skills/play_youtube/undo');
    expect(loads, 3);

    refused = true;
    await tester.tap(find.byKey(const Key('skill-new')));
    await tester.pumpAndSettle();
    await tester.enterText(find.byKey(const Key('skill-name')), 'Play YouTube');
    await tester.tap(find.text('Add skill'));
    await tester.pumpAndSettle();
    expect(find.text('The name is taken.'), findsOneWidget);
    expect(loads, 3);
    expect(tester.takeException(), isNull);
  });
}
