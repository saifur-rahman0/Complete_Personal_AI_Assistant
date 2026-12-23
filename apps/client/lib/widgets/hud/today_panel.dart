import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/today_item.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/world_globe.dart';

/// Left column of the dashboard: the globe, what needs attention and the state of the PC.
class TodayPanel extends StatelessWidget {
  final DateTime now;
  final List<TodayItem> items;
  final bool isOnline;
  final bool animate;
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
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 9, 8, 0),
            child: HudHeading(
              title: 'YOUR WORLD',
              actions: [
                HudIconButton(icon: Icons.alarm_add_rounded, tooltip: 'Add reminder', onTap: onAddReminder),
                HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Refresh', onTap: onRefresh),
              ],
            ),
          ),
          Expanded(
            child: LayoutBuilder(
              builder: (context, box) => ListView(
                padding: const EdgeInsets.fromLTRB(14, 4, 14, 12),
                children: [
                  SizedBox(height: (box.maxHeight * 0.36).clamp(120.0, 230.0), child: WorldGlobe(now: now, active: animate)),
                  const SizedBox(height: 8),
                  Text(
                    '${_days[now.weekday - 1]}, ${now.day} ${_months[now.month - 1]}',
                    style: const TextStyle(color: HudColors.textDim, fontSize: 11.5),
                  ),
                  const SizedBox(height: 2),
                  Text(_greeting, style: const TextStyle(color: HudColors.text, fontSize: 17, fontWeight: FontWeight.w700)),
                  const SizedBox(height: 2),
                  Text(_summary, style: const TextStyle(color: HudColors.textDim, fontSize: 12)),
                  const SizedBox(height: 10),
                  for (final item in items)
                    Padding(
                      padding: const EdgeInsets.only(bottom: 8),
                      child: _TodayCard(item: item, onTap: () => onOpenItem(item.kind)),
                    ),
                ],
              ),
            ),
          ),
          Container(height: 1, color: HudColors.lineSoft),
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 10, 16, 14),
            child: Column(
              children: [
                _Meter(label: 'CPU', percent: cpuPercent),
                _Meter(label: 'RAM', percent: ramPercent),
                _Meter(label: 'BATTERY', percent: batteryPercent?.toDouble(), warnWhenLow: true),
                Row(
                  children: [
                    Text('CONNECTION', style: HudText.label(color: HudColors.textDim, size: 9.5, spacing: 1)),
                    const Spacer(),
                    Text(
                      latencyMs > 0 ? '$latencyMs ms' : '--',
                      style: HudText.label(color: HudColors.text, size: 10.5, spacing: 0),
                    ),
                  ],
                ),
              ],
            ),
          ),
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

  @override
  Widget build(BuildContext context) {
    return Material(
      color: HudColors.raised.withValues(alpha: 0.7),
      child: InkWell(
        onTap: onTap,
        child: Container(
          decoration: BoxDecoration(border: Border(left: BorderSide(color: _color, width: 2.5))),
          padding: const EdgeInsets.fromLTRB(10, 8, 8, 8),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                item.title,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(color: HudColors.text, fontSize: 12.5, fontWeight: FontWeight.w600, height: 1.3),
              ),
              const SizedBox(height: 3),
              Text(
                item.detail,
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: TextStyle(
                  color: item.kind == TodayItemKind.memory ? HudColors.textDim : _color,
                  fontSize: 11,
                ),
              ),
            ],
          ),
        ),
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
          SizedBox(width: 62, child: Text(label, style: HudText.label(color: HudColors.textDim, size: 9.5, spacing: 1))),
          Expanded(
            child: LinearProgressIndicator(
              value: ((value ?? 0) / 100).clamp(0.0, 1.0),
              minHeight: 3,
              color: alarming ? HudColors.red : HudColors.teal,
              backgroundColor: HudColors.raised,
            ),
          ),
          SizedBox(
            width: 40,
            child: Text(
              value == null ? '--' : '${value.round()}%',
              textAlign: TextAlign.right,
              style: HudText.label(color: alarming ? HudColors.red : HudColors.text, size: 10.5, spacing: 0),
            ),
          ),
        ],
      ),
    );
  }
}
