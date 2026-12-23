import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_clock.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

class CircuitNode {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  const CircuitNode({required this.icon, required this.label, required this.color, required this.onTap});
}

/// Navigation nodes wired to the assistant's panel, which stands directly to the right of this widget.
class CircuitNav extends StatelessWidget {
  static const nodeHeight = 44.0;

  final List<CircuitNode> nodes;
  final bool active;

  const CircuitNav({super.key, required this.nodes, this.active = true});

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, box) {
        final nodeWidth = (box.maxWidth * 0.62).clamp(118.0, 190.0);
        final step = nodes.length < 2 ? 0.0 : ((box.maxHeight - nodeHeight) / (nodes.length - 1)).clamp(nodeHeight + 4, 74.0);
        final top = (box.maxHeight - nodeHeight - step * (nodes.length - 1)) / 2;
        return Stack(
          clipBehavior: Clip.none,
          children: [
            Positioned.fill(
              child: HudClock(
                active: active,
                builder: (context, seconds) => CustomPaint(
                  painter: _WirePainter(
                    seconds: seconds,
                    colors: [for (final node in nodes) node.color],
                    startX: nodeWidth,
                    firstY: top + nodeHeight / 2,
                    step: step,
                  ),
                ),
              ),
            ),
            for (final (i, node) in nodes.indexed)
              Positioned(left: 0, top: top + i * step, width: nodeWidth, height: nodeHeight, child: _NodeButton(node: node)),
          ],
        );
      },
    );
  }
}

class _NodeButton extends StatefulWidget {
  final CircuitNode node;

  const _NodeButton({required this.node});

  @override
  State<_NodeButton> createState() => _NodeButtonState();
}

class _NodeButtonState extends State<_NodeButton> {
  bool _highlighted = false;

  @override
  Widget build(BuildContext context) {
    final node = widget.node;
    return Semantics(
      button: true,
      child: CustomPaint(
        painter: _NodePainter(color: node.color, highlighted: _highlighted),
        child: Material(
          type: MaterialType.transparency,
          child: InkWell(
            onTap: node.onTap,
            onHover: (value) => setState(() => _highlighted = value),
            onFocusChange: (value) => setState(() => _highlighted = value),
            hoverColor: Colors.transparent,
            focusColor: Colors.transparent,
            child: Padding(
              padding: const EdgeInsets.only(left: 9, right: 14),
              child: Row(
                children: [
                  Container(
                    width: 27,
                    height: 27,
                    decoration: BoxDecoration(
                      color: node.color.withValues(alpha: 0.10),
                      borderRadius: BorderRadius.circular(5),
                      border: Border.all(color: node.color.withValues(alpha: 0.55)),
                    ),
                    child: Icon(node.icon, size: 15, color: node.color),
                  ),
                  const SizedBox(width: 9),
                  Expanded(
                    child: FittedBox(
                      fit: BoxFit.scaleDown,
                      alignment: Alignment.centerLeft,
                      child: Text(node.label, style: HudText.label(color: HudColors.text, size: 12.5, spacing: 1.2)),
                    ),
                  ),
                ],
              ),
            ),
          ),
        ),
      ),
    );
  }
}

class _NodePainter extends CustomPainter {
  final Color color;
  final bool highlighted;

  const _NodePainter({required this.color, required this.highlighted});

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final outline = chamferedPath(rect.deflate(0.5), topLeft: 8, bottomRight: 12);
    canvas.drawPath(
      outline,
      Paint()
        ..shader = LinearGradient(
          colors: [HudColors.panel, color.withValues(alpha: highlighted ? 0.55 : 0.32)],
          stops: const [0.35, 1],
        ).createShader(rect),
    );
    canvas.drawPath(
      outline,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = highlighted ? 1.6 : 1
        ..color = color.withValues(alpha: highlighted ? 0.95 : 0.4),
    );
  }

  @override
  bool shouldRepaint(covariant _NodePainter old) => old.color != color || old.highlighted != highlighted;
}

class _WirePainter extends CustomPainter {
  final ValueListenable<double> seconds;
  final List<Color> colors;
  final double startX;
  final double firstY;
  final double step;

  _WirePainter({
    required this.seconds,
    required this.colors,
    required this.startX,
    required this.firstY,
    required this.step,
  }) : super(repaint: seconds);

  @override
  void paint(Canvas canvas, Size size) {
    final span = size.width - startX;
    if (span < 12) return;
    final middle = (colors.length - 1) / 2;
    for (final (i, color) in colors.indexed) {
      final offset = i - middle;
      final from = Offset(startX, firstY + i * step);
      final end = Offset(size.width, size.height / 2 + offset * 9);
      // Outer wires bend later, so the wires never cross.
      final bendStart = startX + span * (0.24 + 0.10 * (middle - offset.abs()).abs());
      final bendEnd = startX + span * (0.62 + 0.14 * (offset.abs() - 0.5));
      final wire = Path()
        ..moveTo(from.dx, from.dy)
        ..lineTo(bendStart, from.dy)
        ..lineTo(bendEnd, end.dy)
        ..lineTo(end.dx, end.dy);
      Paint stroke(double width, double alpha) => Paint()
        ..style = PaintingStyle.stroke
        ..strokeJoin = StrokeJoin.round
        ..strokeWidth = width
        ..color = color.withValues(alpha: alpha);
      canvas
        ..drawPath(wire, stroke(6, 0.10))
        ..drawPath(wire, stroke(1.6, 0.85));
      final joint = Paint()..color = color;
      canvas
        ..drawCircle(from, 3, joint)
        ..drawCircle(Offset(bendStart, from.dy), 2, joint)
        ..drawCircle(Offset(bendEnd, end.dy), 2, joint);

      final metric = wire.computeMetrics().first;
      final tangent = metric.getTangentForOffset(metric.length * ((seconds.value * 0.32 + i * 0.27) % 1));
      if (tangent != null) {
        canvas
          ..drawCircle(tangent.position, 5, Paint()..color = color.withValues(alpha: 0.25))
          ..drawCircle(tangent.position, 2.2, Paint()..color = Color.lerp(color, Colors.white, 0.6)!);
      }
    }
  }

  @override
  bool shouldRepaint(covariant _WirePainter old) =>
      old.startX != startX ||
      old.firstY != firstY ||
      old.step != step ||
      old.seconds != seconds ||
      !listEquals(old.colors, colors);
}
