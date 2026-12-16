import 'dart:math' as math;
import 'package:flutter/material.dart';

class AiOrbWidget extends StatefulWidget {
  final bool isThinking;
  final bool isSleeping;
  final bool isQuiet;
  final bool isOnline;
  final double size;
  final VoidCallback? onTap;

  const AiOrbWidget({
    super.key,
    this.isThinking = false,
    this.isSleeping = false,
    this.isQuiet = false,
    this.isOnline = true,
    this.size = 180,
    this.onTap,
  });

  @override
  State<AiOrbWidget> createState() => _AiOrbWidgetState();
}

class _AiOrbWidgetState extends State<AiOrbWidget> with SingleTickerProviderStateMixin {
  late final AnimationController _controller;

  @override
  void initState() {
    super.initState();
    _controller = AnimationController(
      vsync: this,
      duration: const Duration(seconds: 6),
    );
    _syncAnimationState();
  }

  void _syncAnimationState() {
    final shouldAnimate = !widget.isSleeping && !widget.isQuiet;
    if (shouldAnimate && !_controller.isAnimating) {
      _controller.repeat();
    } else if (!shouldAnimate && _controller.isAnimating) {
      _controller.stop();
    }
  }

  @override
  void didUpdateWidget(covariant AiOrbWidget oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.isSleeping != widget.isSleeping || oldWidget.isQuiet != widget.isQuiet) {
      _syncAnimationState();
    }
  }

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    return GestureDetector(
      onTap: widget.onTap,
      child: SizedBox(
        height: widget.size + 28,
        width: double.infinity,
        child: AnimatedBuilder(
          animation: _controller,
          builder: (context, _) {
            return CustomPaint(
              painter: _AiOrbPainter(
                phase: _controller.value * 2 * math.pi,
                orbSize: widget.size,
                isThinking: widget.isThinking,
                isSleeping: widget.isSleeping,
                isQuiet: widget.isQuiet,
                isOnline: widget.isOnline,
              ),
            );
          },
        ),
      ),
    );
  }
}

class _AiOrbPainter extends CustomPainter {
  final double phase;
  final double orbSize;
  final bool isThinking;
  final bool isSleeping;
  final bool isQuiet;
  final bool isOnline;

  _AiOrbPainter({
    required this.phase,
    required this.orbSize,
    required this.isThinking,
    required this.isSleeping,
    required this.isQuiet,
    required this.isOnline,
  });

  @override
  void paint(Canvas canvas, Size size) {
    final center = Offset(size.width / 2, size.height / 2);
    final radius = orbSize / 2;

    final primaryAccent = isSleeping
        ? const Color(0xFF475569)
        : (isOnline ? const Color(0xFF8B5CF6) : const Color(0xFFEF4444));
    final secondaryAccent = isSleeping
        ? const Color(0xFF334155)
        : (isOnline ? const Color(0xFF22D3EE) : const Color(0xFFF97316));
    const pinkAccent = Color(0xFFEC4899);

    // 1. Ambient outer halo
    final haloPaint = Paint()
      ..shader = RadialGradient(
        colors: [
          primaryAccent.withValues(alpha: isThinking ? 0.38 : (isSleeping ? 0.12 : 0.25)),
          secondaryAccent.withValues(alpha: isSleeping ? 0.04 : 0.10),
          Colors.transparent,
        ],
        stops: const [0.25, 0.65, 1.0],
      ).createShader(Rect.fromCircle(center: center, radius: radius * 1.9));
    canvas.drawCircle(center, radius * 1.9, haloPaint);

    // 2. Side symmetric waveform bars
    final waveAreaWidth = (size.width / 2) - radius - 26;
    if (waveAreaWidth > 28 && !isSleeping) {
      const int barCount = 22;
      final spacing = waveAreaWidth / barCount;
      final ampMultiplier = isThinking ? 1.35 : (isQuiet ? 0.35 : 0.85);

      for (int i = 0; i < barCount; i++) {
        final progress = i / barCount;
        final envelope = math.sin(progress * math.pi);
        final waveVal = (0.28 +
                0.72 *
                    ((math.sin(phase * (isThinking ? 3 : 1.5) + i * 0.55) + 1) / 2)) *
            envelope *
            ampMultiplier;
        final barHeight = (4.0 + waveVal * (radius * 0.62)).clamp(3.0, radius * 0.72);
        final tColor = Color.lerp(secondaryAccent, pinkAccent, progress) ?? secondaryAccent;

        final barPaint = Paint()
          ..color = tColor.withValues(alpha: 0.45 + 0.4 * envelope)
          ..strokeWidth = 2.2
          ..strokeCap = StrokeCap.round;

        final leftX = center.dx - radius - 14 - i * spacing;
        final rightX = center.dx + radius + 14 + i * spacing;

        canvas.drawLine(
          Offset(leftX, center.dy - barHeight / 2),
          Offset(leftX, center.dy + barHeight / 2),
          barPaint,
        );
        canvas.drawLine(
          Offset(rightX, center.dy - barHeight / 2),
          Offset(rightX, center.dy + barHeight / 2),
          barPaint,
        );
      }
    }

    // 3. Concentric outer dashed/thin orbit rings
    final outerRingPaint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.0
      ..color = secondaryAccent.withValues(alpha: isSleeping ? 0.14 : 0.24);
    canvas.drawCircle(center, radius * 1.24, outerRingPaint);
    canvas.drawCircle(
      center,
      radius * 1.44,
      outerRingPaint..color = primaryAccent.withValues(alpha: isSleeping ? 0.08 : 0.14),
    );

    // 4. Tilted elliptical orbital arcs + glowing nodes
    for (int r = 0; r < 2; r++) {
      canvas.save();
      canvas.translate(center.dx, center.dy);
      canvas.rotate((r == 0 ? 0.38 : -0.45) + phase * (r == 0 ? 0.18 : -0.15));
      final orbitRect = Rect.fromCenter(
        center: Offset.zero,
        width: radius * 2.45,
        height: radius * 0.92,
      );
      final orbitPaint = Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.2
        ..shader = LinearGradient(
          colors: [
            secondaryAccent.withValues(alpha: 0.55),
            pinkAccent.withValues(alpha: 0.35),
            primaryAccent.withValues(alpha: 0.55),
          ],
        ).createShader(orbitRect);
      canvas.drawOval(orbitRect, orbitPaint);

      // Orbiting particle
      final angle = phase * (r == 0 ? 1.0 : -1.2) + r * 2.0;
      final px = (orbitRect.width / 2) * math.cos(angle);
      final py = (orbitRect.height / 2) * math.sin(angle);
      canvas.drawCircle(
        Offset(px, py),
        3.5,
        Paint()..color = (r == 0 ? secondaryAccent : pinkAccent).withValues(alpha: 0.9),
      );
      canvas.restore();
    }

    // 5. Core iridescent sphere
    final pulse = isThinking ? math.sin(phase * 3) * 3.5 : math.sin(phase) * 1.5;
    final coreRadius = radius + pulse;
    final coreRect = Rect.fromCircle(center: center, radius: coreRadius);

    final sphereBasePaint = Paint()
      ..shader = RadialGradient(
        center: Alignment(math.cos(phase) * 0.25, math.sin(phase) * 0.25 - 0.2),
        colors: isSleeping
            ? [const Color(0xFF475569), const Color(0xFF1E293B), const Color(0xFF0F172A)]
            : [
                const Color(0xFFE0F2FE).withValues(alpha: 0.95),
                secondaryAccent.withValues(alpha: 0.85),
                primaryAccent.withValues(alpha: 0.88),
                pinkAccent.withValues(alpha: 0.72),
                const Color(0xFF1E1B4B),
              ],
        stops: isSleeping ? const [0.0, 0.6, 1.0] : const [0.0, 0.28, 0.58, 0.82, 1.0],
      ).createShader(coreRect);
    canvas.drawCircle(center, coreRadius, sphereBasePaint);

    // 6. Inner swirling highlights inside sphere
    canvas.save();
    canvas.clipPath(Path()..addOval(coreRect));
    final swirlPaint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 2.0
      ..color = Colors.white.withValues(alpha: isSleeping ? 0.08 : 0.30);

    for (int s = 0; s < 3; s++) {
      canvas.save();
      canvas.translate(center.dx, center.dy);
      canvas.rotate(phase * (0.4 + s * 0.2) + s * 1.05);
      canvas.drawOval(
        Rect.fromCenter(center: Offset.zero, width: coreRadius * 1.8, height: coreRadius * 0.72),
        swirlPaint,
      );
      canvas.restore();
    }
    canvas.restore();

    // 7. Rim glass highlight
    final rimPaint = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.6
      ..shader = LinearGradient(
        begin: Alignment.topLeft,
        end: Alignment.bottomRight,
        colors: [
          Colors.white.withValues(alpha: 0.55),
          secondaryAccent.withValues(alpha: 0.35),
          pinkAccent.withValues(alpha: 0.35),
        ],
      ).createShader(coreRect);
    canvas.drawCircle(center, coreRadius, rimPaint);
  }

  @override
  bool shouldRepaint(covariant _AiOrbPainter oldDelegate) =>
      oldDelegate.phase != phase ||
      oldDelegate.isThinking != isThinking ||
      oldDelegate.isSleeping != isSleeping ||
      oldDelegate.isQuiet != isQuiet ||
      oldDelegate.isOnline != isOnline;
}
