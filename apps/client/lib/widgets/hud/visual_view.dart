import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/visual.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/visual_drawing.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/visual_layout.dart';

/// Draws a diagram as large as the space allows, building it up once when it appears.
class VisualView extends StatefulWidget {
  final VisualDiagram visual;
  final bool animate;
  final double maxScale;

  const VisualView({super.key, required this.visual, this.animate = true, this.maxScale = 1.1});

  @override
  State<VisualView> createState() => _VisualViewState();
}

class _VisualViewState extends State<VisualView> with SingleTickerProviderStateMixin {
  late final AnimationController _reveal =
      AnimationController(vsync: this, duration: const Duration(milliseconds: 1100), value: widget.animate ? 0 : 1);

  @override
  void initState() {
    super.initState();
    if (widget.animate) _reveal.forward();
  }

  @override
  void didUpdateWidget(covariant VisualView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.visual.id != widget.visual.id) widget.animate ? _reveal.forward(from: 0) : _reveal.value = 1;
  }

  @override
  void dispose() {
    _reveal.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final visual = widget.visual;
    if (visual.kind == VisualKind.drawing) return VisualDrawing(visual: visual, reveal: _reveal);
    if (visual.kind == VisualKind.bars) return _BarList(visual: visual, reveal: _reveal);
    return LayoutBuilder(
      builder: (context, box) {
        final area = box.biggest;
        if (area.isEmpty) return const SizedBox.shrink();
        final text = VisualTextStyles(DefaultTextStyle.of(context).style);
        final layout = layoutVisual(visual, area, text);
        final scale = math.min(widget.maxScale, layout.scaleIn(area));
        return Center(
          child: SizedBox.fromSize(
            size: layout.size * scale,
            child: FittedBox(
              child: SizedBox.fromSize(
                size: layout.size,
                child: MediaQuery.withNoTextScaling(
                  child: Stack(
                    children: [
                      Positioned.fill(child: CustomPaint(painter: _LinesPainter(layout.lines, _reveal))),
                      for (final (i, item) in layout.boxes.indexed)
                        Positioned.fromRect(
                          rect: item.rect,
                          child: FadeTransition(
                            opacity: CurvedAnimation(parent: _reveal, curve: _turn(i, layout.boxes.length)),
                            child: _Box(item, text),
                          ),
                        ),
                      for (final line in layout.lines)
                        if (line.label.isNotEmpty)
                          Positioned.fromRect(
                            rect: Rect.fromCenter(center: line.labelAt, width: VisualTextStyles.lineLabelWidth, height: 32),
                            child: Center(
                              child: Container(
                                padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 1),
                                color: HudColors.field,
                                child: Text(
                                  line.label,
                                  maxLines: 2,
                                  overflow: TextOverflow.ellipsis,
                                  textAlign: TextAlign.center,
                                  style: text.detail.copyWith(color: HudColors.amber, height: 1.1),
                                ),
                              ),
                            ),
                          ),
                    ],
                  ),
                ),
              ),
            ),
          ),
        );
      },
    );
  }
}

/// Boxes appear one after the other, in reading order.
Curve _turn(int index, int count) {
  final start = 0.6 * index / count;
  return Interval(start, start + 0.4, curve: Curves.easeOut);
}

class _Box extends StatelessWidget {
  final VisualBox box;
  final VisualTextStyles text;

  const _Box(this.box, this.text);

  @override
  Widget build(BuildContext context) {
    final style = box.style;
    final centred = style != VisualBoxStyle.item || box.detail.isEmpty && box.tag.isEmpty;
    final align = centred ? TextAlign.center : TextAlign.start;
    return CustomPaint(
      painter: _BoxPainter(style),
      child: Padding(
        padding: VisualTextStyles.boxPadding,
        child: Column(
          mainAxisAlignment: centred ? MainAxisAlignment.center : MainAxisAlignment.start,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            if (box.tag.isNotEmpty) ...[Text(box.tag, style: text.tag, textAlign: align), const SizedBox(height: 2)],
            Text(box.label, style: text.label, textAlign: align),
            if (box.detail.isNotEmpty) ...[const SizedBox(height: 3), Text(box.detail, style: text.detail, textAlign: align)],
          ],
        ),
      ),
    );
  }
}

class _BoxPainter extends CustomPainter {
  final VisualBoxStyle style;

  const _BoxPainter(this.style);

  @override
  void paint(Canvas canvas, Size size) {
    final outline = Path()..addRRect(RRect.fromRectAndRadius((Offset.zero & size).deflate(0.6), const Radius.circular(8)));
    final (fill, stroke) = switch (style) {
      VisualBoxStyle.root => (const Color(0xFF0F5E5B), HudColors.teal),
      VisualBoxStyle.branch => (const Color(0xFF0C3B41), HudColors.teal.withValues(alpha: 0.8)),
      VisualBoxStyle.item => (HudColors.raised, HudColors.teal.withValues(alpha: 0.45)),
    };
    canvas
      ..drawPath(outline, Paint()..color = fill)
      ..drawPath(
        outline,
        Paint()
          ..style = PaintingStyle.stroke
          ..strokeWidth = 1.2
          ..color = stroke,
      );
  }

  @override
  bool shouldRepaint(covariant _BoxPainter old) => old.style != style;
}

class _LinesPainter extends CustomPainter {
  final List<VisualLine> lines;
  final Animation<double> reveal;

  _LinesPainter(this.lines, this.reveal) : super(repaint: reveal);

  @override
  void paint(Canvas canvas, Size size) {
    final stroke = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.6
      ..strokeJoin = StrokeJoin.round
      ..color = HudColors.teal.withValues(alpha: 0.8);
    final fill = Paint()..color = HudColors.teal;
    for (final (i, line) in lines.indexed) {
      final shown = _turn(i, lines.length).transform(reveal.value);
      if (shown == 0) continue;
      final path = Path()..addPolygon(line.points, false);
      if (shown < 1) {
        for (final part in path.computeMetrics()) {
          canvas.drawPath(part.extractPath(0, part.length * shown), stroke);
        }
        continue;
      }
      canvas.drawPath(path, stroke);
      if (!line.arrow) {
        canvas.drawCircle(line.points.first, 3, fill);
        continue;
      }
      final tip = line.points.last;
      final before = line.points.lastWhere((p) => (p - tip).distance > 4, orElse: () => line.points.first);
      final angle = (tip - before).direction;
      canvas.drawPath(
        Path()..addPolygon([
          tip,
          tip - Offset.fromDirection(angle - 0.45, 9),
          tip - Offset.fromDirection(angle + 0.45, 9),
        ], true),
        fill,
      );
    }
  }

  @override
  bool shouldRepaint(covariant _LinesPainter old) => old.lines != lines;
}

String formatVisualValue(double value) {
  final text = value == value.roundToDouble() ? value.toStringAsFixed(0) : value.toStringAsFixed(value.abs() < 10 ? 2 : 1);
  final parts = text.split('.');
  final whole = parts.first.replaceAllMapped(RegExp(r'(\d)(?=(\d{3})+$)'), (m) => '${m[1]},');
  final decimals = parts.length > 1 ? parts[1].replaceFirst(RegExp(r'0+$'), '') : '';
  return decimals.isEmpty ? whole : '$whole.$decimals';
}

class _BarList extends StatelessWidget {
  final VisualDiagram visual;
  final Animation<double> reveal;

  const _BarList({required this.visual, required this.reveal});

  @override
  Widget build(BuildContext context) {
    final largest = visual.items.map((i) => i.value).reduce(math.max);
    return Center(
      child: ConstrainedBox(
        constraints: const BoxConstraints(maxWidth: 760),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              for (final item in visual.items)
                Tooltip(
                  message: item.detail,
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    child: Row(
                      children: [
                        Expanded(
                          flex: 3,
                          child: Text(
                            item.label,
                            maxLines: 2,
                            overflow: TextOverflow.ellipsis,
                            textAlign: TextAlign.end,
                            style: const TextStyle(color: HudColors.text, fontSize: 12.5, height: 1.2),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          flex: 6,
                          child: AnimatedBuilder(
                            animation: reveal,
                            builder: (context, _) => FractionallySizedBox(
                              alignment: Alignment.centerLeft,
                              widthFactor: largest == 0 ? 0 : item.value / largest * Curves.easeOut.transform(reveal.value),
                              child: Container(
                                height: 12,
                                decoration: const BoxDecoration(
                                  color: HudColors.teal,
                                  borderRadius: BorderRadius.horizontal(right: Radius.circular(4)),
                                ),
                              ),
                            ),
                          ),
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          flex: 2,
                          child: Text(
                            visual.unit == '%'
                                ? '${formatVisualValue(item.value)}%'
                                : '${formatVisualValue(item.value)} ${visual.unit}'.trim(),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: const TextStyle(color: HudColors.text, fontSize: 12.5, fontWeight: FontWeight.w600),
                          ),
                        ),
                      ],
                    ),
                  ),
                ),
            ],
          ),
        ),
      ),
    );
  }
}

/// Opens a diagram over the whole window, where it can be zoomed and moved.
Future<void> showVisualDialog(BuildContext context, VisualDiagram visual) {
  return showDialog<void>(
    context: context,
    builder: (context) => Dialog(
      insetPadding: const EdgeInsets.all(24),
      backgroundColor: Colors.transparent,
      child: HudPanel(
        child: SizedBox.expand(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Padding(
                padding: const EdgeInsets.fromLTRB(18, 12, 10, 4),
                child: Row(
                  children: [
                    Expanded(
                      child: Text(
                        visual.title,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(color: HudColors.text, fontSize: 18, fontWeight: FontWeight.w600),
                      ),
                    ),
                    HudIconButton(
                      icon: Icons.close_rounded,
                      tooltip: 'Close',
                      onTap: () => Navigator.of(context).pop(),
                    ),
                  ],
                ),
              ),
              Expanded(
                child: InteractiveViewer(
                  maxScale: 4,
                  child: Padding(
                    padding: const EdgeInsets.all(14),
                    child: VisualView(visual: visual, animate: false, maxScale: 1.7),
                  ),
                ),
              ),
              if (visual.summary.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.fromLTRB(18, 4, 18, 14),
                  child: Text(visual.summary, style: const TextStyle(color: HudColors.textDim, fontSize: 13)),
                ),
            ],
          ),
        ),
      ),
    ),
  );
}
