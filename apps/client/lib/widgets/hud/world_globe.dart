import 'dart:math' as math;
import 'dart:ui' as ui;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_clock.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/land_outlines.dart';

/// Slowly turning dotted Earth. The bright side is where it is daytime at [now].
class WorldGlobe extends StatelessWidget {
  final DateTime now;
  final bool active;

  const WorldGlobe({super.key, required this.now, this.active = true});

  @override
  Widget build(BuildContext context) {
    final utc = now.toUtc();
    // The sun is overhead near the longitude where it is noon.
    final sunLongitude = (12 - utc.hour - utc.minute / 60) * 15;
    // Starts on the user's own side of the world, judged by the PC's time zone.
    final homeLongitude = now.timeZoneOffset.inMinutes / 4;
    return HudClock(
      active: active,
      builder: (context, seconds) => CustomPaint(
        size: Size.infinite,
        painter: _GlobePainter(seconds: seconds, sunLongitude: sunLongitude, homeLongitude: homeLongitude),
      ),
    );
  }
}

class _GlobePainter extends CustomPainter {
  static final Float32List _land = _buildLand();

  final ValueListenable<double> seconds;
  final double sunLongitude;
  final double homeLongitude;

  _GlobePainter({required this.seconds, required this.sunLongitude, required this.homeLongitude}) : super(repaint: seconds);

  static Float32List _buildLand() {
    const count = 5200;
    final golden = math.pi * (3 - math.sqrt(5));
    final out = <double>[];
    for (var i = 0; i < count; i++) {
      final y = 1 - 2 * (i + 0.5) / count;
      final latitude = math.asin(y) * 180 / math.pi;
      final longitude = ((golden * i * 180 / math.pi) % 360) - 180;
      if (!isLand(latitude, longitude)) continue;
      final r = math.sqrt(1 - y * y);
      final a = longitude * math.pi / 180;
      out.addAll([r * math.sin(a), -y, r * math.cos(a)]);
    }
    return Float32List.fromList(out);
  }

  @override
  void paint(Canvas canvas, Size size) {
    final center = size.center(Offset.zero);
    final radius = size.shortestSide * 0.44;
    final turn = -(homeLongitude + (seconds.value - 4) * 2) * math.pi / 180;
    final sun = sunLongitude * math.pi / 180 + turn;
    final sunDirection = Offset(math.sin(sun), math.cos(sun)); // x and z of the light

    canvas.drawCircle(
      center,
      radius * 1.18,
      Paint()
        ..shader = ui.Gradient.radial(center, radius * 1.18, [
          HudColors.teal.withValues(alpha: 0),
          HudColors.teal.withValues(alpha: 0.30),
          HudColors.teal.withValues(alpha: 0),
        ], const [0.76, 0.85, 1]),
    );
    final lit = center + Offset(sunDirection.dx * radius * 0.7, -radius * 0.2);
    canvas.drawCircle(
      center,
      radius,
      Paint()
        ..shader = ui.Gradient.radial(lit, radius * 1.7, const [Color(0xFF0E3A44), Color(0xFF061219), Color(0xFF03090E)],
            const [0, 0.55, 1]),
    );

    final cosT = math.cos(turn), sinT = math.sin(turn);
    const tilt = 0.32;
    final cosX = math.cos(tilt), sinX = math.sin(tilt);
    final day = <double>[], dusk = <double>[], night = <double>[];
    for (var i = 0; i < _land.length; i += 3) {
      final x = _land[i] * cosT + _land[i + 2] * sinT;
      final z = _land[i + 2] * cosT - _land[i] * sinT;
      final y = _land[i + 1];
      final y1 = y * cosX + z * sinX;
      final z1 = z * cosX - y * sinX;
      if (z1 < 0.04) continue;
      final light = x * sunDirection.dx + z * sunDirection.dy;
      (light > 0.2 ? day : (light > -0.1 ? dusk : night)).addAll([center.dx + x * radius, center.dy + y1 * radius]);
    }
    void dots(List<double> points, Color c, double alpha) {
      canvas.drawRawPoints(
        ui.PointMode.points,
        Float32List.fromList(points),
        Paint()
          ..strokeCap = StrokeCap.round
          ..strokeWidth = math.max(1.4, radius * 0.026)
          ..color = c.withValues(alpha: alpha),
      );
    }

    dots(night, HudColors.teal, 0.30);
    dots(dusk, HudColors.teal, 0.60);
    dots(day, HudColors.tealSoft, 0.95);
    canvas.drawCircle(
      center,
      radius,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.2
        ..color = HudColors.teal.withValues(alpha: 0.65),
    );

    canvas.save();
    canvas.translate(center.dx, center.dy);
    canvas.rotate(-0.3);
    final orbit = Rect.fromCenter(center: Offset.zero, width: radius * 2.32, height: radius * 0.62);
    final a = seconds.value * 0.5;
    canvas.drawArc(
      orbit,
      -0.12,
      math.pi + 0.24,
      false,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1
        ..color = HudColors.teal.withValues(alpha: 0.35),
    );
    if (math.sin(a) > -0.1) {
      canvas.drawCircle(
        Offset(orbit.width / 2 * math.cos(a), orbit.height / 2 * math.sin(a)),
        2.4,
        Paint()..color = HudColors.tealSoft,
      );
    }
    canvas.restore();
  }

  @override
  bool shouldRepaint(covariant _GlobePainter old) =>
      old.sunLongitude != sunLongitude || old.homeLongitude != homeLongitude || old.seconds != seconds;
}
