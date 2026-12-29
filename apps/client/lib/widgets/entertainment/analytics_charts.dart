import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/entertainment.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

/// Native `CustomPaint` vertical bar chart (zero extra chart packages).
class ActivityBarChart extends StatelessWidget {
  final List<ActivityPointModel> points;

  const ActivityBarChart({super.key, required this.points});

  @override
  Widget build(BuildContext context) {
    if (points.isEmpty) {
      return const Padding(
        padding: EdgeInsets.symmetric(vertical: 20),
        child: Center(child: Text('No watch activity logged yet.', style: HudText.dim)),
      );
    }
    return SizedBox(
      height: 150,
      child: CustomPaint(
        painter: _BarChartPainter(points),
        size: Size.infinite,
      ),
    );
  }
}

class _BarChartPainter extends CustomPainter {
  final List<ActivityPointModel> points;

  _BarChartPainter(this.points);

  @override
  void paint(Canvas canvas, Size size) {
    final maxVal = points.map((p) => p.total).fold<int>(1, math.max);
    final count = points.length;
    final slotW = size.width / math.max(1, count);
    final barW = (slotW * 0.56).clamp(8.0, 32.0);
    final usableH = size.height - 26;
    final barPaint = Paint()..color = HudColors.teal;
    final epPaint = Paint()..color = HudColors.sky;
    final basePaint = Paint()
      ..color = HudColors.line
      ..strokeWidth = 1;

    canvas.drawLine(Offset(0, usableH), Offset(size.width, usableH), basePaint);

    for (var i = 0; i < count; i++) {
      final p = points[i];
      final cx = slotW * i + slotW / 2;
      final totalH = (p.total / maxVal) * (usableH - 12);
      final epH = p.total > 0 ? totalH * (p.episodesWatched / p.total) : 0.0;
      final movH = totalH - epH;
      final left = cx - barW / 2;

      if (movH > 0) {
        canvas.drawRRect(
          RRect.fromRectAndRadius(Rect.fromLTWH(left, usableH - totalH, barW, movH), const Radius.circular(3)),
          barPaint,
        );
      }
      if (epH > 0) {
        canvas.drawRRect(
          RRect.fromRectAndRadius(Rect.fromLTWH(left, usableH - epH, barW, epH), const Radius.circular(3)),
          epPaint,
        );
      }
      final label = p.period.length >= 7 ? p.period.substring(5) : p.period;
      final tp = TextPainter(
        text: TextSpan(text: label, style: const TextStyle(color: HudColors.textDim, fontSize: 10)),
        textDirection: TextDirection.ltr,
      )..layout();
      tp.paint(canvas, Offset(cx - tp.width / 2, usableH + 6));
    }
  }

  @override
  bool shouldRepaint(covariant _BarChartPainter oldDelegate) => oldDelegate.points != points;
}

/// Horizontal proportional breakdown bars for industry, genre, country, language, or ratings.
class DistributionBars extends StatelessWidget {
  final List<DistributionBucketModel> buckets;
  final Color color;
  final int maxRows;

  const DistributionBars({
    super.key,
    required this.buckets,
    this.color = HudColors.teal,
    this.maxRows = 8,
  });

  @override
  Widget build(BuildContext context) {
    final shown = buckets.where((b) => b.count > 0).take(maxRows).toList();
    if (shown.isEmpty) {
      return const Text('No data yet.', style: HudText.dim);
    }
    final maxVal = shown.map((b) => b.count).fold<int>(1, math.max);
    return Column(
      children: [
        for (final b in shown)
          Padding(
            padding: const EdgeInsets.only(bottom: 8),
            child: Row(
              children: [
                SizedBox(
                  width: 96,
                  child: Text(b.label, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.dim),
                ),
                const SizedBox(width: 8),
                Expanded(
                  child: ClipRRect(
                    borderRadius: HudRadius.pill,
                    child: LinearProgressIndicator(
                      value: b.count / maxVal,
                      minHeight: 8,
                      color: color,
                      backgroundColor: HudColors.raised,
                    ),
                  ),
                ),
                const SizedBox(width: 8),
                SizedBox(
                  width: 28,
                  child: Text('${b.count}', textAlign: TextAlign.right, style: HudText.number(size: 12)),
                ),
              ],
            ),
          ),
      ],
    );
  }
}
