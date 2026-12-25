import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/today_item.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/world_globe.dart';

/// What needs attention now, and the state of the PC.
class TodayPanel extends StatelessWidget {
  final DateTime now;
  final List<TodayItem> items;
  final bool isOnline;
  final bool animate;

  /// Leaves out the globe where there is little room.
  final bool compact;
  final double? cpuPercent;
  final double? ramPercent;
  final int? batteryPercent;
  final int latencyMs;
  final ValueChanged<TodayItemKind> onOpenItem;
  final VoidCallback onRefresh;
  final VoidCallback onAddReminder;

  const TodayPanel({
    super.key,
    required this.now,
    required this.items,
    required this.isOnline,
    required this.animate,
    this.compact = false,
    this.cpuPercent,
    this.ramPercent,
    this.batteryPercent,
    this.latencyMs = 0,
    required this.onOpenItem,
    required this.onRefresh,
    required this.onAddReminder,
  });

  static const _days = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  static const _months = [
    'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December', //
  ];

  String get _greeting => now.hour < 12 ? 'Good morning' : (now.hour < 17 ? 'Good afternoon' : 'Good evening');

  String get _clock {
    final hour = now.hour % 12 == 0 ? 12 : now.hour % 12;
    return '$hour:${now.minute.toString().padLeft(2, '0')} ${now.hour < 12 ? 'AM' : 'PM'}';
  }

  String get _summary {
    if (!isOnline) return 'The services are not running, so nothing can be loaded.';
    if (items.isEmpty) return 'Nothing needs you right now.';
    return items.length == 1 ? 'One thing for you' : '${items.length} things for you';
  }

  @override
  Widget build(BuildContext context) {
    return HudPanel(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Expanded(
            child: LayoutBuilder(
              builder: (context, box) => ListView(
                padding: const EdgeInsets.fromLTRB(16, 14, 16, 12),
                children: [
                  Row(
                    children: [
                      Expanded(
                        child: Text('${_days[now.weekday - 1]}, ${now.day} ${_months[now.month - 1]}, $_clock', style: HudText.dim),
                      ),
                      HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Refresh', onTap: onRefresh),
                    ],
                  ),
                  Text(_greeting, style: HudText.page),
                  const SizedBox(height: 2),
                  Text(_summary, style: HudText.dim),
                  if (!compact)
                    Padding(
                      padding: const EdgeInsets.symmetric(vertical: 10),
                      child: SizedBox(height: (box.maxHeight * 0.3).clamp(110.0, 190.0), child: WorldGlobe(now: now, active: animate)),
                    )
                  else
                    const SizedBox(height: 10),
                  for (final item in items)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: _TodayCard(item: item, onTap: () => onOpenItem(item.kind)),
                    ),
                  Align(
                    alignment: Alignment.centerLeft,
                    child: TextButton.icon(
                      onPressed: onAddReminder,
                      icon: const Icon(Icons.add_rounded, size: 18),
                      label: const Text('Add reminder'),
                    ),
                  ),
                ],
              ),
            ),
          ),
          if (!compact) ...[
            const Divider(),
            Padding(
              padding: const EdgeInsets.fromLTRB(16, 12, 16, 14),
              child: Column(
                children: [
                  _Meter(label: 'CPU', percent: cpuPercent),
                  _Meter(label: 'Memory', percent: ramPercent),
                  _Meter(label: 'Battery', percent: batteryPercent?.toDouble(), warnWhenLow: true),
                  Row(
                    children: [
                      const Expanded(child: Text('Answer time', style: HudText.dim)),
                      Text(latencyMs > 0 ? '$latencyMs ms' : '–', style: HudText.number()),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ],
      ),
    );
  }
}

class _TodayCard extends StatelessWidget {
  final TodayItem item;
  final VoidCallback onTap;

  const _TodayCard({required this.item, required this.onTap});

  Color get _color {
    switch (item.kind) {
      case TodayItemKind.approval:
        return HudColors.amber;
      case TodayItemKind.failedTask:
        return HudColors.red;
      case TodayItemKind.runningTask:
        return HudColors.green;
      case TodayItemKind.reminder:
      case TodayItemKind.todo:
        return HudColors.teal;
      case TodayItemKind.memory:
        return HudColors.steel;
    }
  }

  IconData get _icon => switch (item.kind) {
        TodayItemKind.approval => Icons.shield_outlined,
        TodayItemKind.failedTask => Icons.error_outline_rounded,
        TodayItemKind.runningTask => Icons.autorenew_rounded,
        TodayItemKind.reminder => Icons.alarm_rounded,
        TodayItemKind.todo => Icons.check_circle_outline_rounded,
        TodayItemKind.memory => Icons.psychology_outlined,
      };

  @override
  Widget build(BuildContext context) {
    return HudCard(
      onTap: onTap,
      padding: const EdgeInsets.all(10),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(_icon, size: 18, color: _color),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(item.title, maxLines: 2, overflow: TextOverflow.ellipsis, style: HudText.strong),
                const SizedBox(height: 2),
                Text(item.detail, maxLines: 2, overflow: TextOverflow.ellipsis, style: HudText.dim),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _Meter extends StatelessWidget {
  final String label;
  final double? percent;
  final bool warnWhenLow;

  const _Meter({required this.label, required this.percent, this.warnWhenLow = false});

  @override
  Widget build(BuildContext context) {
    final value = percent;
    final alarming = value != null && (warnWhenLow ? value < 20 : value > 88);
    return Padding(
      padding: const EdgeInsets.only(bottom: 7),
      child: Row(
        children: [
          SizedBox(width: 62, child: Text(label, style: HudText.dim)),
          Expanded(
            child: LinearProgressIndicator(
              value: ((value ?? 0) / 100).clamp(0.0, 1.0),
              minHeight: 4,
              borderRadius: HudRadius.pill,
              color: alarming ? HudColors.red : HudColors.teal,
              backgroundColor: HudColors.raised,
            ),
          ),
          SizedBox(
            width: 44,
            child: Text(
              value == null ? '–' : '${value.round()}%',
              textAlign: TextAlign.right,
              style: HudText.number(color: alarming ? HudColors.red : HudColors.text),
            ),
          ),
        ],
      ),
    );
  }
}
