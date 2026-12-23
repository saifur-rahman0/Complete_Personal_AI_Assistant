import 'dart:math' as math;
import 'package:flutter/painting.dart';
import 'package:personal_ai_assistant_apps/models/visual.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

enum VisualBoxStyle { item, branch, root }

/// One box of a diagram, placed on the drawing area.
class VisualBox {
  final Rect rect;
  final String tag;
  final String label;
  final String detail;
  final VisualBoxStyle style;

  const VisualBox(this.rect, this.label, {this.tag = '', this.detail = '', this.style = VisualBoxStyle.item});

  VisualBox moved(Offset by) => VisualBox(rect.shift(by), label, tag: tag, detail: detail, style: style);
}

/// A connecting line, given as the points it runs through.
class VisualLine {
  final List<Offset> points;
  final bool arrow;
  final String label;
  final Offset labelAt;

  VisualLine(this.points, {this.arrow = false, this.label = '', Offset? labelAt})
      : labelAt = labelAt ?? points[points.length ~/ 2];

  VisualLine moved(Offset by) =>
      VisualLine([for (final p in points) p + by], arrow: arrow, label: label, labelAt: labelAt + by);
}

class VisualLayout {
  final Size size;
  final List<VisualBox> boxes;
  final List<VisualLine> lines;

  const VisualLayout(this.size, this.boxes, this.lines);

  double scaleIn(Size area) => math.min(area.width / size.width, area.height / size.height);
}

/// Text styles and box sizes. Measuring and drawing share them, so that text always fits its box.
class VisualTextStyles {
  static const boxPadding = EdgeInsets.symmetric(horizontal: 10, vertical: 8);
  static const lineLabelWidth = 84.0;

  final TextStyle label;
  final TextStyle detail;
  final TextStyle tag;

  VisualTextStyles(TextStyle base)
      : label = base.copyWith(color: HudColors.text, fontSize: 13.5, height: 1.25, letterSpacing: 0, fontWeight: FontWeight.w600),
        detail = base.copyWith(color: HudColors.textDim, fontSize: 11.5, height: 1.3, letterSpacing: 0, fontWeight: FontWeight.w400),
        tag = base.merge(HudText.label(color: HudColors.teal, size: 11, spacing: 0.4)).copyWith(height: 1.3);

  double heightOf(String text, TextStyle style, double width) {
    if (text.isEmpty) return 0;
    final painter = TextPainter(text: TextSpan(text: text, style: style), textDirection: TextDirection.ltr)
      ..layout(maxWidth: width);
    final height = painter.height;
    painter.dispose();
    return height;
  }

  double boxHeight(double width, {String tag = '', required String label, String detail = ''}) {
    final inner = width - boxPadding.horizontal;
    final gaps = (tag.isEmpty ? 0 : 2) + (detail.isEmpty ? 0 : 3);
    return (boxPadding.vertical + gaps + heightOf(tag, this.tag, inner) + heightOf(label, this.label, inner) + heightOf(detail, this.detail, inner))
            .ceilToDouble() +
        2;
  }
}

/// Places a diagram so that it is as large as possible in [area]. Bars are not placed here: they are plain rows.
VisualLayout layoutVisual(VisualDiagram visual, Size area, VisualTextStyles text) {
  final candidates = switch (visual.kind) {
    VisualKind.flow || VisualKind.bars || VisualKind.drawing => _flow(visual, text),
    VisualKind.cycle => [for (final stretch in const [1.0, 1.5, 2.2]) _cycle(visual, text, stretch)],
    VisualKind.mindmap => [_mindMap(visual, text)],
    VisualKind.timeline => [_timelineAcross(visual, text), _timelineDown(visual, text)],
    VisualKind.comparison => _comparison(visual, text),
  };
  return candidates.reduce((best, next) => next.scaleIn(area) > best.scaleIn(area) ? next : best);
}

/// Moves everything so that the drawing starts at the top left with a small margin.
VisualLayout _trimmed(List<VisualBox> boxes, List<VisualLine> lines) {
  var bounds = boxes.first.rect;
  for (final box in boxes) {
    bounds = bounds.expandToInclude(box.rect);
  }
  for (final line in lines) {
    for (final p in line.points) {
      bounds = bounds.expandToInclude(Rect.fromCircle(center: p, radius: 1));
    }
    if (line.label.isNotEmpty) {
      bounds = bounds.expandToInclude(
        Rect.fromCenter(center: line.labelAt, width: VisualTextStyles.lineLabelWidth, height: 32),
      );
    }
  }
  bounds = bounds.inflate(6);
  final by = -bounds.topLeft;
  return VisualLayout(bounds.size, [for (final b in boxes) b.moved(by)], [for (final l in lines) l.moved(by)]);
}

List<Offset> _curve(Offset a, Offset b, {required bool horizontal}) {
  final mid = Offset((a.dx + b.dx) / 2, (a.dy + b.dy) / 2);
  final c1 = horizontal ? Offset(mid.dx, a.dy) : Offset(a.dx, mid.dy);
  final c2 = horizontal ? Offset(mid.dx, b.dy) : Offset(b.dx, mid.dy);
  return [
    for (var i = 0; i <= 16; i++)
      () {
        final t = i / 16, u = 1 - t;
        return a * (u * u * u) + c1 * (3 * u * u * t) + c2 * (3 * u * t * t) + b * (t * t * t);
      }(),
  ];
}

double _tallest(VisualDiagram visual, VisualTextStyles text, double width, {bool withGroup = false}) => visual.items
    .map((i) => text.boxHeight(width, tag: withGroup ? i.group : '', label: i.label, detail: i.detail))
    .reduce(math.max);

// ---- Flow ----

const _flowWidth = 150.0;

List<VisualLayout> _flow(VisualDiagram visual, VisualTextStyles text) {
  final n = visual.items.length;
  final links = visual.links.isEmpty ? [for (var i = 0; i + 1 < n; i++) VisualLink(i, i + 1)] : visual.links;
  final isSteps = [for (var i = 0; i + 1 < n; i++) i].every((i) => links.any((l) => l.source == i && l.target == i + 1));
  if (isSteps) return [for (var columns = 1; columns <= n; columns++) _snake(visual, links, text, columns)];
  return [for (final horizontal in const [true, false]) _layered(visual, links, text, horizontal: horizontal)];
}

/// Steps in rows. Every second row runs backwards, so the next step is always a neighbour. Arrows between other steps
/// run through the gaps between the boxes.
VisualLayout _snake(VisualDiagram visual, List<VisualLink> links, VisualTextStyles text, int columns) {
  final height = _tallest(visual, text, _flowWidth);
  final hasLabels = links.any((l) => l.label.isNotEmpty);
  final gapX = hasLabels ? VisualTextStyles.lineLabelWidth + 24 : 40.0;
  final gapY = hasLabels || links.length >= visual.items.length ? 60.0 : 34.0;
  final boxes = [
    for (final (i, item) in visual.items.indexed)
      () {
        final row = i ~/ columns;
        final column = row.isEven ? i % columns : columns - 1 - i % columns;
        return VisualBox(
          Rect.fromLTWH(column * (_flowWidth + gapX), row * (height + gapY), _flowWidth, height),
          item.label,
          detail: item.detail,
        );
      }(),
  ];
  var detours = 0;
  final lines = <VisualLine>[];
  for (final link in links) {
    final a = boxes[link.source].rect, b = boxes[link.target].rect;
    if (link.target == link.source + 1) {
      final points = a.top != b.top
          ? [a.bottomCenter, b.topCenter]
          : (b.left > a.left ? [a.centerRight, b.centerLeft] : [a.centerLeft, b.centerRight]);
      lines.add(VisualLine(points, arrow: true, label: link.label, labelAt: (points.first + points.last) / 2));
      continue;
    }
    final shift = (detours++ % 3 - 1) * 9.0;
    final down = b.top >= a.top;
    // Leaves and enters beside the middle, where the arrows to the next row are.
    final out = Offset(a.center.dx + 32 + shift, down ? a.bottom : a.top);
    final into = Offset(b.center.dx - 32 + shift, a.top == b.top || !down ? b.bottom : b.top);
    final lane = down ? a.bottom + gapY / 2 + shift : a.top - gapY / 2 + shift;
    final lastLane = a.top == b.top || !down ? b.bottom + gapY / 2 + shift : b.top - gapY / 2 + shift;
    final gutter = b.left - gapX / 2 + shift;
    lines.add(VisualLine(
      [
        out,
        Offset(out.dx, lane),
        if (lane != lastLane) ...[Offset(gutter, lane), Offset(gutter, lastLane)],
        Offset(into.dx, lastLane),
        into,
      ],
      arrow: true,
      label: link.label,
      labelAt: Offset((out.dx + (lane != lastLane ? gutter : into.dx)) / 2, lane),
    ));
  }
  return _trimmed(boxes, lines);
}

/// Steps with branches: every arrow leads to a later layer where possible. Arrows that go back or jump over a layer
/// run through the gaps between the layers and along the edge, so that they never cross a box.
VisualLayout _layered(VisualDiagram visual, List<VisualLink> links, VisualTextStyles text, {required bool horizontal}) {
  final n = visual.items.length;
  final forward = _withoutLoops(n, links);
  final layerOf = List.filled(n, 0);
  for (var pass = 0; pass < n; pass++) {
    for (final link in forward) {
      layerOf[link.target] = math.max(layerOf[link.target], layerOf[link.source] + 1);
    }
  }
  final layers = List.generate(layerOf.reduce(math.max) + 1, (_) => <int>[]);
  for (var i = 0; i < n; i++) {
    layers[layerOf[i]].add(i);
  }

  final height = _tallest(visual, text, _flowWidth);
  final along = horizontal ? _flowWidth : height; // box size in the direction of the arrows
  final across = horizontal ? height : _flowWidth;
  final hasLabels = links.any((l) => l.label.isNotEmpty);
  final gap = hasLabels ? (horizontal ? VisualTextStyles.lineLabelWidth + 24 : 64.0) : 50.0;
  const gapAcross = 22.0;

  // Within a layer, boxes follow the order of the boxes that lead to them.
  final position = List.filled(n, 0.0);
  for (final layer in layers) {
    double rank(int i) {
      final from = [for (final l in forward) if (l.target == i) position[l.source]];
      return from.isEmpty ? 0 : from.reduce((a, b) => a + b) / from.length;
    }

    final ranks = {for (final i in layer) i: rank(i)};
    layer.sort((a, b) => ranks[a] == ranks[b] ? a.compareTo(b) : ranks[a]!.compareTo(ranks[b]!));
    for (final (k, i) in layer.indexed) {
      position[i] = (k - (layer.length - 1) / 2) * (across + gapAcross);
    }
  }

  Offset at(double main, double cross) => horizontal ? Offset(main, cross) : Offset(cross, main);
  double start(int i) => layerOf[i] * (along + gap);
  final edge = position.reduce(math.max) + across / 2;
  final boxes = [
    for (final (i, item) in visual.items.indexed)
      VisualBox(
        Rect.fromCenter(center: at(start(i) + along / 2, position[i]), width: _flowWidth, height: height),
        item.label,
        detail: item.detail,
      ),
  ];

  var detours = 0;
  final lines = <VisualLine>[];
  for (final link in links) {
    final from = at(start(link.source) + along, position[link.source]);
    final to = at(start(link.target), position[link.target]);
    if (layerOf[link.target] == layerOf[link.source] + 1) {
      final points = _curve(from, to, horizontal: horizontal);
      // Labels sit near the target, where arrows from the same box have already spread out.
      lines.add(VisualLine(points, arrow: true, label: link.label, labelAt: points[10]));
    } else {
      final shift = 8.0 + (detours % 3) * 5;
      final lane = edge + 20 + detours * (hasLabels ? 24 : 14);
      final out = start(link.source) + along + shift, back = start(link.target) - shift - 6;
      lines.add(VisualLine(
        [from, at(out, position[link.source]), at(out, lane), at(back, lane), at(back, position[link.target]), to],
        arrow: true,
        label: link.label,
        labelAt: at((out + back) / 2, lane),
      ));
      detours++;
    }
  }
  return _trimmed(boxes, lines);
}

/// The links that remain when those closing a loop are left out.
List<VisualLink> _withoutLoops(int n, List<VisualLink> links) {
  final kept = <VisualLink>[];
  bool leads(int from, int to, Set<int> seen) {
    if (from == to) return true;
    if (!seen.add(from)) return false;
    return kept.any((l) => l.source == from && leads(l.target, to, seen));
  }

  // Arrows in reading order first: an arrow back to an earlier step is the one that closes the loop.
  final ordered = [...links.where((l) => l.target > l.source), ...links.where((l) => l.target < l.source)];
  for (final link in ordered) {
    if (!leads(link.target, link.source, {})) kept.add(link);
  }
  return kept;
}

// ---- Cycle ----

VisualLayout _cycle(VisualDiagram visual, VisualTextStyles text, double stretch) {
  const width = 150.0;
  final n = visual.items.length;
  final height = _tallest(visual, text, width);
  Offset on(double turn, double radius) {
    final angle = turn * 2 * math.pi - math.pi / 2;
    return Offset(math.cos(angle) * radius * stretch, math.sin(angle) * radius);
  }

  var radius = 70.0;
  late List<Rect> rects;
  bool tooClose() {
    rects = [for (var i = 0; i < n; i++) Rect.fromCenter(center: on(i / n, radius), width: width, height: height)];
    for (var i = 0; i < n; i++) {
      for (var j = i + 1; j < n; j++) {
        if (rects[i].inflate(15).overlaps(rects[j].inflate(15))) return true;
      }
    }
    return false;
  }

  while (tooClose()) {
    radius += 8;
  }

  final lines = <VisualLine>[];
  for (var i = 0; i < n; i++) {
    final from = rects[i].inflate(2), to = rects[(i + 1) % n].inflate(3);
    final points = [
      for (var s = 0; s <= 120; s++) on((i + s / 120) / n, radius),
    ].where((p) => !from.contains(p) && !to.contains(p)).toList();
    if (points.length > 1) lines.add(VisualLine(points, arrow: true));
  }
  return _trimmed([
    for (final (i, item) in visual.items.indexed) VisualBox(rects[i], item.label, detail: item.detail),
  ], lines);
}

// ---- Mind map ----

typedef _Branch = ({String label, String detail, List<VisualItem> leaves});

VisualLayout _mindMap(VisualDiagram visual, VisualTextStyles text) {
  const rootWidth = 170.0, branchWidth = 140.0, leafWidth = 165.0, gapX = 46.0, gapY = 12.0;

  final sizes = <String, int>{};
  for (final item in visual.items) {
    sizes.update(item.group, (count) => count + 1, ifAbsent: () => 1);
  }
  // A branch with a single idea says the same thing twice, so branches only count when at least one holds several.
  final useGroups = sizes.entries.any((e) => e.key.isNotEmpty && e.value > 1);
  final branches = <_Branch>[];
  for (final item in visual.items) {
    if (!useGroups || item.group.isEmpty) {
      branches.add((label: item.label, detail: item.detail, leaves: const []));
    } else if (!branches.any((b) => b.label == item.group && b.leaves.isNotEmpty)) {
      branches.add((
        label: item.group,
        detail: '',
        leaves: [for (final other in visual.items) if (other.group == item.group) other],
      ));
    }
  }

  double leafHeight(VisualItem i) => text.boxHeight(leafWidth, label: i.label, detail: i.detail);
  double ownHeight(_Branch b) => text.boxHeight(branchWidth, label: b.label, detail: b.detail);
  double leavesHeight(_Branch b) => b.leaves.fold(-gapY, (sum, leaf) => sum + leafHeight(leaf) + gapY);
  double fullHeight(_Branch b) => math.max(ownHeight(b), leavesHeight(b));

  final total = branches.fold(0.0, (sum, b) => sum + fullHeight(b) + gapY);
  final right = <_Branch>[], left = <_Branch>[];
  var used = 0.0;
  for (final branch in branches) {
    (used < total / 2 ? right : left).add(branch);
    used += fullHeight(branch) + gapY;
  }

  final rootHeight = text.boxHeight(rootWidth, label: visual.title);
  final root = Rect.fromCenter(center: Offset.zero, width: rootWidth, height: rootHeight);
  final boxes = [VisualBox(root, visual.title, style: VisualBoxStyle.root)];
  final lines = <VisualLine>[];
  for (final (side, list) in [(1, right), (-1, left)]) {
    Rect place(double inner, double width, double top, double height) =>
        side == 1 ? Rect.fromLTWH(inner, top, width, height) : Rect.fromLTWH(-inner - width, top, width, height);
    Offset near(Rect r) => side == 1 ? r.centerLeft : r.centerRight;
    Offset far(Rect r) => side == 1 ? r.centerRight : r.centerLeft;

    var top = -list.fold(-gapY, (sum, b) => sum + fullHeight(b) + gapY) / 2;
    for (final branch in list) {
      final full = fullHeight(branch), own = ownHeight(branch);
      final rect = place(rootWidth / 2 + gapX, branchWidth, top + (full - own) / 2, own);
      boxes.add(VisualBox(
        rect,
        branch.label,
        detail: branch.detail,
        style: branch.leaves.isEmpty ? VisualBoxStyle.item : VisualBoxStyle.branch,
      ));
      lines.add(VisualLine(_curve(far(root), near(rect), horizontal: true)));
      var leafTop = top + (full - leavesHeight(branch)) / 2;
      for (final leaf in branch.leaves) {
        final leafRect = place(rootWidth / 2 + gapX * 2 + branchWidth, leafWidth, leafTop, leafHeight(leaf));
        boxes.add(VisualBox(leafRect, leaf.label, detail: leaf.detail));
        lines.add(VisualLine(_curve(far(rect), near(leafRect), horizontal: true)));
        leafTop += leafRect.height + gapY;
      }
      top += full + gapY;
    }
  }
  return _trimmed(boxes, lines);
}

// ---- Timeline ----

VisualLayout _timelineAcross(VisualDiagram visual, VisualTextStyles text) {
  const width = 150.0, step = width / 2 + 10, stem = 20.0;
  final boxes = <VisualBox>[];
  final lines = [
    VisualLine([const Offset(-width / 2, 0), Offset((visual.items.length - 1) * step + width / 2, 0)], arrow: true),
  ];
  for (final (i, item) in visual.items.indexed) {
    final height = text.boxHeight(width, tag: item.group, label: item.label, detail: item.detail);
    final x = i * step;
    final top = i.isEven ? -stem - height : stem;
    boxes.add(VisualBox(Rect.fromLTWH(x - width / 2, top, width, height), item.label, tag: item.group, detail: item.detail));
    lines.add(VisualLine([Offset(x, 0), Offset(x, i.isEven ? -stem : stem)]));
  }
  return _trimmed(boxes, lines);
}

VisualLayout _timelineDown(VisualDiagram visual, VisualTextStyles text) {
  const width = 260.0, stem = 22.0, gap = 10.0;
  final boxes = <VisualBox>[];
  final stems = <VisualLine>[];
  var top = 0.0;
  for (final item in visual.items) {
    final height = text.boxHeight(width, tag: item.group, label: item.label, detail: item.detail);
    boxes.add(VisualBox(Rect.fromLTWH(stem, top, width, height), item.label, tag: item.group, detail: item.detail));
    stems.add(VisualLine([Offset(0, top + height / 2), Offset(stem, top + height / 2)]));
    top += height + gap;
  }
  return _trimmed(boxes, [VisualLine([Offset.zero, Offset(0, top - gap)], arrow: true), ...stems]);
}

// ---- Comparison ----

List<VisualLayout> _comparison(VisualDiagram visual, VisualTextStyles text) {
  // Wider boxes need fewer lines of text, which suits a low panel.
  return [for (final width in const [175.0, 240.0, 320.0]) ..._comparisonOf(visual, text, width)];
}

List<VisualLayout> _comparisonOf(VisualDiagram visual, VisualTextStyles text, double width) {
  const gapX = 14.0, gapY = 8.0;
  final columns = <String>{for (final item in visual.items) item.group}.toList();

  if (columns.length < 2) {
    // No columns were given, so every item is an option of its own.
    final height = _tallest(visual, text, width);
    return [
      for (var perRow = 1; perRow <= visual.items.length; perRow++)
        _trimmed([
          for (final (i, item) in visual.items.indexed)
            VisualBox(
              Rect.fromLTWH(i % perRow * (width + gapX), i ~/ perRow * (height + gapY), width, height),
              item.label,
              detail: item.detail,
            ),
        ], const []),
    ];
  }

  // The same label in several columns is one property of each option, so those boxes share a row.
  final rowOf = List.filled(visual.items.length, 0);
  final labels = <String>[for (final item in visual.items) item.label];
  final sharesRows = labels.toSet().length < labels.length;
  final rowLabels = labels.toSet().toList();
  final taken = <(String, int)>{};
  final fill = <String, int>{};
  for (final (i, item) in visual.items.indexed) {
    var row = sharesRows ? rowLabels.indexOf(item.label) : fill.update(item.group, (r) => r + 1, ifAbsent: () => 0);
    while (!taken.add((item.group, row))) {
      row++;
    }
    rowOf[i] = row;
  }

  final heights = List.filled(rowOf.reduce(math.max) + 1, 0.0);
  for (final (i, item) in visual.items.indexed) {
    heights[rowOf[i]] = math.max(heights[rowOf[i]], text.boxHeight(width, label: item.label, detail: item.detail));
  }
  final headHeight = columns.map((c) => text.boxHeight(width, label: c)).reduce(math.max);
  double top(int row) => headHeight + gapY + heights.take(row).fold(0.0, (sum, h) => sum + (h == 0 ? 0 : h + gapY));
  return [
    _trimmed([
      for (final (c, name) in columns.indexed)
        if (name.isNotEmpty)
          VisualBox(Rect.fromLTWH(c * (width + gapX), 0, width, headHeight), name, style: VisualBoxStyle.branch),
      for (final (i, item) in visual.items.indexed)
        VisualBox(
          Rect.fromLTWH(columns.indexOf(item.group) * (width + gapX), top(rowOf[i]), width, heights[rowOf[i]]),
          item.label,
          detail: item.detail,
        ),
    ], const []),
  ];
}
