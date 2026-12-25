import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/models/visual.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/command_hub.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/visual_drawing.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/visual_layout.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/visual_view.dart';

VisualDiagram _diagram(
  VisualKind kind,
  int count, {
  String id = 'v',
  List<VisualLink> links = const [],
  String Function(int i)? label,
  String Function(int i)? group,
}) =>
    VisualDiagram(
      id: id,
      kind: kind,
      title: 'Title of $id',
      links: links,
      items: [
        for (var i = 0; i < count; i++)
          VisualItem(
            label: label?.call(i) ?? 'Step number $i',
            detail: i.isEven ? 'A longer explanation that needs more than one line of text' : '',
            group: group?.call(i) ?? '',
            value: i * 10.0,
          ),
      ],
    );

void main() {
  final text = VisualTextStyles(const TextStyle());
  const areas = [Size(560, 250), Size(300, 420), Size(1500, 800)];
  const tea = [VisualLink(0, 1), VisualLink(1, 2, label: 'Yes'), VisualLink(1, 0, label: 'No'), VisualLink(0, 3), VisualLink(3, 4), VisualLink(2, 4)];

  final diagrams = {
    for (final kind in VisualKind.values.where((k) => k != VisualKind.bars && k != VisualKind.drawing))
      for (final count in const [2, 3, 7, 12]) '${kind.name} with $count items': _diagram(kind, count),
    'long flow with jumps': _diagram(
      VisualKind.flow,
      9,
      links: [
        for (var i = 0; i < 8; i++) VisualLink(i, i + 1),
        const VisualLink(2, 1, label: 'No'),
        const VisualLink(7, 0),
        const VisualLink(1, 6),
        const VisualLink(3, 5),
      ],
    ),
    'branching flow': _diagram(VisualKind.flow, 5, links: tea),
    'flow with a skipped layer and a box without arrows':
        _diagram(VisualKind.flow, 5, links: const [VisualLink(0, 1), VisualLink(1, 2), VisualLink(0, 2), VisualLink(2, 0)]),
    'flow that is one closed loop':
        _diagram(VisualKind.flow, 3, links: const [VisualLink(0, 1), VisualLink(1, 2), VisualLink(2, 0)]),
    'mind map with branches': _diagram(VisualKind.mindmap, 11, group: (i) => i == 10 ? '' : 'Branch ${i % 3}'),
    'comparison with shared rows':
        _diagram(VisualKind.comparison, 8, label: (i) => 'Property ${i ~/ 2}', group: (i) => i.isEven ? 'SSD' : 'HDD'),
    'comparison with uneven columns': _diagram(VisualKind.comparison, 7, group: (i) => i < 5 ? 'A' : 'B'),
    'comparison that repeats a box': _diagram(VisualKind.comparison, 4, label: (i) => 'Same', group: (i) => i < 3 ? 'A' : 'B'),
    'timeline with dates': _diagram(VisualKind.timeline, 8, group: (i) => '19$i'),
  };
  for (final MapEntry(key: name, value: diagram) in diagrams.entries) {
    test('Layout of a $name has no overlaps', () {
      for (final area in areas) {
        final layout = layoutVisual(diagram, area, text);
        final page = Offset.zero & layout.size;
        final labels = [for (final b in layout.boxes) b.label];
        expect(diagram.items.every((i) => labels.contains(i.label)), isTrue);
        for (final (i, a) in layout.boxes.indexed) {
          expect(page.contains(a.rect.topLeft) && page.contains(a.rect.bottomRight), isTrue, reason: '${a.label} is outside');
          for (final b in layout.boxes.skip(i + 1)) {
            expect(a.rect.overlaps(b.rect), isFalse, reason: '${a.label} covers ${b.label}');
          }
          for (final line in layout.lines) {
            final inner = a.rect.deflate(3);
            for (var p = 0; p + 1 < line.points.length; p++) {
              for (var s = 0; s <= 20; s++) {
                final point = Offset.lerp(line.points[p], line.points[p + 1], s / 20)!;
                expect(inner.contains(point), isFalse, reason: 'A line crosses ${a.label}');
              }
            }
          }
        }
        expect(layout.lines.every((l) => l.points.every((p) => page.contains(p))), isTrue);
      }
    });
  }

  test('Arrows of a branching flow join the right boxes', () {
    final layout = layoutVisual(diagrams['branching flow']!, areas.last, text);
    for (final (i, link) in tea.indexed) {
      final points = layout.lines[i].points;
      expect(layout.boxes[link.source].rect.inflate(1).contains(points.first), isTrue);
      expect(layout.boxes[link.target].rect.inflate(1).contains(points.last), isTrue);
      expect(layout.lines[i].label, link.label);
    }
  });

  test('Damaged or unknown drawings are skipped, not shown wrong', () {
    final good = {
      'id': 'vis_1',
      'kind': 'flow',
      'title': 'চা',
      'items': [
        {'label': 'a'},
        {'label': 'b', 'value': 2},
      ],
      'links': [
        {'source': 0, 'target': 1, 'label': 'হ্যাঁ'},
        {'source': 0, 'target': 7},
        'junk',
      ],
    };
    final parsed = VisualDiagram.tryParse(good)!;
    expect(parsed.title, 'চা');
    expect(parsed.links.map((l) => (l.source, l.target, l.label)), [(0, 1, 'হ্যাঁ')]);
    expect(VisualDiagram.tryParse({...good, 'kind': 'hologram'}), isNull);
    expect(VisualDiagram.tryParse({...good, 'items': []}), isNull);
    expect(VisualDiagram.tryParse({...good, 'items': ['x', 'y']}), isNull);
    expect(VisualDiagram.tryParse('text'), isNull);
  });

  test('A picture is read as shapes', () {
    final picture = {
      'id': 'vis_2',
      'kind': 'drawing',
      'title': 'Cake',
      'items': [],
      'shapes': [
        {'path': 'M10 20L30 20C30 30 10 30 10 20Z', 'fill': '#ff8800', 'fill_opacity': 0.5},
        {'text': 'Happy Birthday', 'x': 160, 'y': 40, 'anchor': 'middle', 'fill': 'red; drop'},
      ],
    };
    final cake = VisualDiagram.tryParse(picture)!;
    expect(cake.shapes.first.fill, const Color(0xFFFF8800));
    expect(cake.shapes.last.fill, isNull);
    expect(parseVisualPath(cake.shapes.first.path).getBounds().left, 10);
    expect(parseVisualPath('M1 1L5').getBounds().width, 0);
    expect(parseVisualPath('nonsense 1 2').getBounds(), Rect.zero);
    expect(VisualDiagram.tryParse({...picture, 'shapes': []}), isNull);
  });

  testWidgets('A picture is painted and keeps its proportions', (tester) async {
    const cake = VisualDiagram(
      id: 'c',
      kind: VisualKind.drawing,
      title: 'Cake',
      shapes: [
        VisualShape(path: 'M100 100L220 100L220 180L100 180Z', fill: Color(0xFFFF0000), stroke: Color(0xFFFFFFFF), strokeWidth: 2),
        VisualShape(text: 'শুভ জন্মদিন', x: 160, y: 60, anchor: 'middle', fill: Color(0xFFFFFFFF)),
      ],
    );
    await tester.pumpWidget(
      const MaterialApp(home: Material(child: Center(child: SizedBox(width: 560, height: 220, child: VisualView(visual: cake))))),
    );
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
    final drawn = tester.getSize(find.descendant(of: find.byType(AspectRatio), matching: find.byType(CustomPaint)));
    expect(drawn.height, 220);
    expect(drawn.width, closeTo(352, 0.5));
    expect(find.descendant(of: find.byType(AspectRatio), matching: find.byType(CustomPaint)), paints..path(color: const Color(0xFFFF0000)));
  });

  test('Numbers are easy to read', () {
    expect(formatVisualValue(12000), '12,000');
    expect(formatVisualValue(1234567.25), '1,234,567.3');
    expect(formatVisualValue(0.5), '0.5');
    expect(formatVisualValue(999), '999');
  });

  testWidgets('A new drawing opens by itself, and older ones stay reachable', (tester) async {
    final deleted = <String>[];
    Widget hub(List<VisualDiagram> visuals, String? fresh) => MaterialApp(
          home: SizedBox(
            width: 620,
            height: 330,
            child: CommandHub(
              suggestions: const [],
              workers: const [],
              traces: const [],
              isOnline: true,
              animate: true,
              onOpenTasks: () {},
              visuals: visuals,
              freshVisualId: fresh,
              visualSuggestions: [HubSuggestion(label: 'Draw something', onTap: () {})],
              onDeleteVisual: (v) => deleted.add(v.id),
            ),
          ),
        );
    final old = _diagram(VisualKind.cycle, 4, id: 'old');
    final bars = _diagram(VisualKind.bars, 3, id: 'bars');

    await tester.pumpWidget(hub(const [], null));
    await tester.tap(find.text('Drawings'));
    await tester.pump();
    expect(find.text('Draw something'), findsOneWidget);
    await tester.tap(find.text('Ideas'));
    await tester.pump();

    // Drawings loaded from earlier do not take over the hub.
    await tester.pumpWidget(hub([old], null));
    expect(find.text('Title of old'), findsNothing);

    await tester.pumpWidget(hub([bars, old], 'bars'));
    await tester.pumpAndSettle();
    expect(find.text('Title of bars'), findsOneWidget);
    expect(find.text('20'), findsOneWidget);
    expect(find.text('2/2'), findsOneWidget);

    await tester.tap(find.byTooltip('Older'));
    await tester.pumpAndSettle();
    expect(find.text('Title of old'), findsOneWidget);
    await tester.tap(find.byTooltip('Delete this drawing'));
    expect(deleted, ['old']);

    await tester.tap(find.byTooltip('Show large'));
    await tester.pumpAndSettle();
    expect(find.text('Title of old'), findsNWidgets(2));
    await tester.tap(find.byTooltip('Close'));
    await tester.pumpAndSettle();
    expect(find.text('Title of old'), findsOneWidget);
    expect(tester.takeException(), isNull);
  });

  testWidgets('Every kind of drawing fits its panel', (tester) async {
    for (final diagram in [...diagrams.values, _diagram(VisualKind.bars, 12)]) {
      await tester.pumpWidget(
        MaterialApp(home: Material(child: Center(child: SizedBox(width: 560, height: 220, child: VisualView(visual: diagram, animate: false))))),
      );
      expect(tester.takeException(), isNull, reason: diagram.kind.name);
      final drawn = tester.getSize(find.byType(VisualView));
      expect(math.max(drawn.width - 560, drawn.height - 220), lessThanOrEqualTo(0));
    }
  });
}
