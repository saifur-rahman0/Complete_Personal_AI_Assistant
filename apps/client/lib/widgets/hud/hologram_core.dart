import 'dart:math' as math;
import 'dart:ui' as ui;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_clock.dart';

enum HologramLook { figure, core }

/// The assistant itself: a figure or a sphere made of light that moves with its voice.
class HologramCore extends StatelessWidget {
  final HologramLook look;
  final bool isActive;
  final bool isSleeping;
  final bool isQuiet;
  final bool isOnline;

  /// Loudness from 0 to 1. Read on every frame, so the hologram follows the voice without rebuilding the page.
  final double Function() level;

  const HologramCore({
    super.key,
    required this.look,
    required this.level,
    this.isActive = false,
    this.isSleeping = false,
    this.isQuiet = false,
    this.isOnline = true,
  });

  @override
  Widget build(BuildContext context) {
    final color = isSleeping ? HudColors.steel : (isOnline ? HudColors.teal : HudColors.red);
    return HudClock(
      active: !isSleeping && !isQuiet,
      pace: isActive ? HudPace.lively : HudPace.calm,
      builder: (context, seconds) => CustomPaint(
        size: Size.infinite,
        painter: _HologramPainter(
          seconds: seconds,
          look: look,
          color: color,
          dim: isSleeping ? 0.4 : 1.0,
          isActive: isActive,
          level: level,
        ),
      ),
    );
  }
}

/// Points on a surface with their outward direction: x, y, z, nx, ny, nz for each point.
class _Cloud {
  final Float32List data;

  const _Cloud(this.data);

  int get length => data.length ~/ 6;

  static final _Cloud sphere = _buildSphere();
  static final _Cloud figure = _buildFigure();

  static _Cloud _buildSphere() {
    const count = 1100;
    final out = Float32List(count * 6);
    final golden = math.pi * (3 - math.sqrt(5));
    for (var i = 0; i < count; i++) {
      final y = 1 - 2 * (i + 0.5) / count;
      final r = math.sqrt(1 - y * y);
      final a = golden * i;
      out.setAll(i * 6, [r * math.cos(a), y, r * math.sin(a), r * math.cos(a), y, r * math.sin(a)]);
    }
    return _Cloud(out);
  }

  static _Cloud _buildFigure() {
    final random = math.Random(7);
    final out = <double>[];
    void add(double x, double y, double z, double nx, double ny, double nz) {
      final n = math.sqrt(nx * nx + ny * ny + nz * nz);
      out.addAll([x, y, z, nx / n, ny / n, nz / n]);
    }

    // Head: an egg shape that narrows towards the chin.
    final golden = math.pi * (3 - math.sqrt(5));
    const headPoints = 620;
    for (var i = 0; i < headPoints; i++) {
      final v = 1 - 2 * (i + 0.5) / headPoints; // -1 is the top of the head, 1 is the chin
      final r = math.sqrt(1 - v * v);
      final a = golden * i;
      final narrow = v > 0 ? 1 - 0.34 * v * v : 1.0;
      add(0.27 * r * math.cos(a) * narrow, -0.42 + 0.37 * v, 0.31 * r * math.sin(a) * narrow, r * math.cos(a), v * 0.8,
          r * math.sin(a));
    }

    // Neck.
    for (var i = 0; i < 130; i++) {
      final a = random.nextDouble() * 2 * math.pi;
      final v = random.nextDouble();
      final r = 0.125 + 0.05 * v * v;
      add(r * math.cos(a), -0.12 + 0.24 * v, r * math.sin(a), math.cos(a), 0, math.sin(a));
    }

    // Shoulders and chest: rings that widen quickly under the neck and then fall straight down.
    for (var i = 0; i < 900; i++) {
      final a = random.nextDouble() * 2 * math.pi;
      final v = math.pow(random.nextDouble(), 0.8).toDouble();
      final slope = 1 - math.pow(1 - v, 3.2).toDouble();
      final wide = 0.17 + 0.53 * slope;
      final deep = 0.15 + 0.13 * slope;
      final x = wide * math.cos(a);
      add(x, 0.10 + 0.62 * v + 0.03 * math.cos(a * 2), deep * math.sin(a), math.cos(a) * 0.9, -0.9 * (1 - slope), math.sin(a));
    }
    return _Cloud(Float32List.fromList(out));
  }
}

class _HologramPainter extends CustomPainter {
  static const _bands = 6;

  final ValueListenable<double> seconds;
  final HologramLook look;
  final Color color;
  final double dim;
  final bool isActive;
  final double Function() level;

  _HologramPainter({
    required this.seconds,
    required this.look,
    required this.color,
    required this.dim,
    required this.isActive,
    required this.level,
  }) : super(repaint: seconds);

  @override
  void paint(Canvas canvas, Size size) {
    final t = seconds.value;
    final loud = isActive ? level().clamp(0.0, 1.0) : 0.0;
    if (look == HologramLook.core) {
      _paintCore(canvas, size, t, loud);
    } else {
      _paintFigure(canvas, size, t, loud);
    }
  }

  Paint _glow(Offset center, double radius, double alpha) => Paint()
    ..shader = ui.Gradient.radial(center, radius, [
      color.withValues(alpha: alpha * dim),
      color.withValues(alpha: alpha * 0.28 * dim),
      color.withValues(alpha: 0),
    ], const [0, 0.45, 1]);

  /// Draws all points in a few brightness bands, which is far cheaper than drawing them one by one.
  void _drawCloud(Canvas canvas, List<List<double>> bands, double dot) {
    for (var b = 0; b < _bands; b++) {
      if (bands[b].isEmpty) continue;
      final strength = (b + 1) / _bands;
      canvas.drawRawPoints(
        ui.PointMode.points,
        Float32List.fromList(bands[b]),
        Paint()
          ..blendMode = BlendMode.plus
          ..strokeCap = StrokeCap.round
          ..strokeWidth = dot * (0.7 + 0.6 * strength)
          ..color = Color.lerp(color, HudColors.text, 0.45 * strength * strength)!
              .withValues(alpha: (0.10 + 0.85 * strength * strength) * dim),
      );
    }
  }

  void _paintCore(Canvas canvas, Size size, double t, double loud) {
    final center = size.center(Offset.zero);
    final radius = size.shortestSide * 0.33 * (1 + 0.07 * loud);
    canvas.drawCircle(center, radius * 1.55, _glow(center, radius * 1.55, 0.26 + 0.2 * loud));

    final cloud = _Cloud.sphere;
    final bands = List.generate(_bands, (_) => <double>[]);
    final spin = t * 0.35;
    final cosY = math.cos(spin), sinY = math.sin(spin);
    const tilt = 0.42;
    final cosX = math.cos(tilt), sinX = math.sin(tilt);
    for (var i = 0; i < cloud.length; i++) {
      final o = i * 6;
      final x = cloud.data[o], y = cloud.data[o + 1], z = cloud.data[o + 2];
      final wave = math.sin(x * 5 + t * 1.6) * math.cos(y * 6 - t * 1.1);
      final r = 1 + wave * (0.035 + 0.13 * loud);
      final x1 = x * cosY + z * sinY;
      final z1 = z * cosY - x * sinY;
      final y1 = y * cosX - z1 * sinX;
      final z2 = z1 * cosX + y * sinX;
      final light = (0.18 + 0.55 * (z2 + 1) / 2 + 0.3 * wave.abs()).clamp(0.0, 0.999);
      bands[(light * _bands).floor()].addAll([center.dx + x1 * r * radius, center.dy + y1 * r * radius]);
    }
    _drawCloud(canvas, bands, math.max(1.3, radius * 0.017));
    canvas.drawCircle(center, radius * 0.55, _glow(center, radius * 0.55, 0.85));

    final ring = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.2
      ..color = color.withValues(alpha: 0.55 * dim);
    for (var i = 0; i < 3; i++) {
      final start = t * (i.isEven ? 0.5 : -0.35) + i * 2.1;
      canvas.drawArc(Rect.fromCircle(center: center, radius: radius * (1.2 + 0.05 * i)), start, 0.9, false, ring);
    }
    final ticks = Path();
    for (var i = 0; i < 60; i++) {
      final a = i * math.pi / 30;
      final direction = Offset(math.cos(a), math.sin(a));
      final from = center + direction * (radius * 1.38);
      final to = center + direction * (radius * (i % 5 == 0 ? 1.44 : 1.41));
      ticks
        ..moveTo(from.dx, from.dy)
        ..lineTo(to.dx, to.dy);
    }
    canvas.drawPath(ticks, ring..color = color.withValues(alpha: 0.3 * dim));
  }

  void _paintFigure(Canvas canvas, Size size, double t, double loud) {
    final scale = math.min(size.height * 0.60, size.width * 0.64);
    final breath = 1 + 0.008 * math.sin(t * 1.5);
    final center = Offset(size.width / 2, size.height * 0.60);
    final headCenter = center + Offset(0, -0.42 * scale);
    canvas.drawCircle(headCenter, scale * 0.75, _glow(headCenter, scale * 0.75, 0.16 + 0.22 * loud));

    final turn = 0.42 * math.sin(t * 0.32) + 0.1 * math.sin(t * 0.9);
    final cosY = math.cos(turn), sinY = math.sin(turn);
    Offset project(double x, double y, double z) {
      final x1 = x * cosY + z * sinY;
      final z1 = z * cosY - x * sinY;
      final perspective = 1 + z1 * 0.16;
      return Offset(center.dx + x1 * scale * perspective, center.dy + y * scale * breath * perspective);
    }

    // The edge of the body glows and the middle stays dark, which is what makes it read as a hologram.
    final cloud = _Cloud.figure;
    final bands = List.generate(_bands, (_) => <double>[]);
    final scan = ((t * 0.22) % 1.4) * 1.6 - 0.95;
    for (var i = 0; i < cloud.length; i++) {
      final o = i * 6;
      final x = cloud.data[o], y = cloud.data[o + 1], z = cloud.data[o + 2];
      final nx = cloud.data[o + 3], ny = cloud.data[o + 4], nz = cloud.data[o + 5];
      final viewZ = nz * cosY - nx * sinY;
      if (viewZ < -0.35) continue;
      final viewX = nx * cosY + nz * sinY;
      final rim = math.pow(1 - viewZ.abs(), 2.0).toDouble();
      final key = math.max(0.0, viewX * 0.55 - ny * 0.45 + viewZ * 0.25);
      final sweep = math.max(0.0, 1 - (y - scan).abs() * 14) * 0.45;
      final fade = y > 0.42 ? (1 - (y - 0.42) / 0.34).clamp(0.0, 1.0) : 1.0;
      final light = ((0.10 + 0.62 * rim + 0.38 * key + sweep + 0.25 * loud) * fade).clamp(0.0, 0.999);
      if (light < 0.05) continue;
      final p = project(x, y, z);
      bands[(light * _bands).floor()].addAll([p.dx, p.dy]);
    }
    _drawCloud(canvas, bands, math.max(1.4, scale * 0.0095));
    _paintStrands(canvas, project, scale, t, loud);
  }

  /// Hair and cloth: long strands of light that lie around the head, fall past the shoulders and drift slowly.
  void _paintStrands(Canvas canvas, Offset Function(double, double, double) project, double scale, double t, double loud) {
    final soft = Path(), sharp = Path();
    void strand(Path path, List<Offset> p) {
      path.moveTo(p[0].dx, p[0].dy);
      for (var i = 1; i < p.length - 1; i++) {
        final mid = (p[i] + p[i + 1]) / 2;
        path.quadraticBezierTo(p[i].dx, p[i].dy, mid.dx, mid.dy);
      }
    }

    const perSide = 26;
    const steps = 16;
    for (var i = 0; i < perSide * 2; i++) {
      final side = i.isEven ? 1.0 : -1.0;
      final f = (i ~/ 2) / (perSide - 1); // 0 lies close to the face, 1 is the outermost hair
      final jitter = math.sin(i * 12.9898) * 0.5 + 0.5;
      final puff = 1.03 + 0.24 * f;
      final fall = (side < 0 ? 0.62 : 0.46) + 0.24 * jitter;
      final depth = 0.13 - 0.40 * f;
      final points = <Offset>[];
      for (var s = 0; s <= steps; s++) {
        final v = s / steps;
        final overHead = math.min(v / 0.42, 1.0);
        final angle = overHead * (1.62 + 0.18 * f);
        var x = 0.275 * puff * math.sin(angle);
        var y = -0.42 - 0.385 * (0.94 + 0.12 * f) * math.cos(angle);
        if (v > 0.42) {
          final down = (v - 0.42) / 0.58;
          y += fall * down;
          x += 0.05 * math.sin(down * math.pi * 1.5 + jitter * 1.2) + (0.03 + 0.17 * f) * down * down;
        }
        final sway = (0.016 + 0.05 * loud) * v * math.sin(t * 1.2 + i * 0.35 + v * 6.0);
        points.add(project(side * x + sway, y, depth * math.sin(angle)));
      }
      strand(i % 5 < 2 ? sharp : soft, points);
    }
    // A loose wrap across the shoulders.
    for (var i = 0; i < 9; i++) {
      final points = <Offset>[];
      for (var s = 0; s <= 12; s++) {
        final u = s / 6 - 1;
        final sag = 0.17 + 0.030 * i + (0.11 + 0.012 * i) * (1 - u * u) + 0.035 * u;
        points.add(
          project(u * (0.44 + 0.028 * i), sag + 0.014 * math.sin(t * 1.0 + u * 4 + i * 0.8), 0.24 * (1 - u * u) + 0.03),
        );
      }
      strand(i.isEven ? soft : sharp, points);
    }

    Paint stroke(double width, double alpha, Color c) => Paint()
      ..style = PaintingStyle.stroke
      ..strokeCap = StrokeCap.round
      ..strokeWidth = width
      ..blendMode = BlendMode.plus
      ..color = c.withValues(alpha: alpha * dim);
    canvas
      ..drawPath(soft, stroke(scale * 0.05, 0.035, color))
      ..drawPath(sharp, stroke(scale * 0.018, 0.10, color))
      ..drawPath(soft, stroke(1, 0.30, color))
      ..drawPath(sharp, stroke(1.2, 0.60, Color.lerp(color, HudColors.text, 0.35)!));
  }

  @override
  bool shouldRepaint(covariant _HologramPainter old) =>
      old.look != look || old.color != color || old.dim != dim || old.isActive != isActive || old.seconds != seconds;
}
