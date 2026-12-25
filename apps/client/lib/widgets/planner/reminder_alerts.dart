import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_dates.dart';

/// Cards for ringing reminders. They stay until the user answers, whatever page is open.
class ReminderAlerts extends StatefulWidget {
  final PlannerController planner;
  final bool silent;
  final ValueChanged<String>? onOpenNote;

  const ReminderAlerts({super.key, required this.planner, this.silent = false, this.onOpenNote});

  @override
  State<ReminderAlerts> createState() => _ReminderAlertsState();
}

class _ReminderAlertsState extends State<ReminderAlerts> {
  static const _ringEvery = Duration(seconds: 20);
  static const _maxRings = 6;
  static const _maxCards = 3;

  Set<String> _known = {};
  Timer? _ringer;
  int _rings = 0;

  @override
  void initState() {
    super.initState();
    widget.planner.addListener(_onPlannerChanged);
    WidgetsBinding.instance.addPostFrameCallback((_) => _onPlannerChanged());
  }

  @override
  void dispose() {
    widget.planner.removeListener(_onPlannerChanged);
    _ringer?.cancel();
    super.dispose();
  }

  void _onPlannerChanged() {
    if (!mounted) return;
    final present = {for (final r in widget.planner.alerts) r.ringKey};
    final hasNew = present.difference(_known).isNotEmpty;
    _known = present;
    if (present.isEmpty) {
      _ringer?.cancel();
    } else if (hasNew) {
      _rings = 0;
      _ring();
      _ringer?.cancel();
      _ringer = Timer.periodic(_ringEvery, (timer) => _rings >= _maxRings ? timer.cancel() : _ring());
    }
    setState(() {});
  }

  void _ring() {
    _rings++;
    if (!widget.silent) unawaited(SystemSound.play(SystemSoundType.alert));
  }

  @override
  Widget build(BuildContext context) {
    final alerts = widget.planner.alerts;
    if (alerts.isEmpty) return const SizedBox.shrink();
    return SizedBox(
      width: 330,
      child: Column(
        mainAxisSize: MainAxisSize.min,
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          for (final reminder in alerts.take(_maxCards))
            Padding(padding: const EdgeInsets.only(bottom: 10), child: _card(reminder)),
          if (alerts.length > _maxCards)
            HudCard(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              child: Text('${alerts.length - _maxCards} more waiting', style: HudText.dim),
            ),
        ],
      ),
    );
  }

  Widget _card(ReminderItem reminder) {
    final planner = widget.planner;
    final now = DateTime.now();
    final tomorrow = DateTime(now.year, now.month, now.day + 1, 9);
    final note = reminder.description;
    final noteId = planner.noteOf(reminder);
    return HudCard(
      border: HudColors.amber.withValues(alpha: 0.6),
      padding: const EdgeInsets.fromLTRB(16, 10, 10, 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.alarm_rounded, size: 18, color: HudColors.amber),
              const SizedBox(width: 8),
              Expanded(child: Text('Reminder, ${whenLabel(reminder.triggerAt, now)}', style: HudText.dim)),
              HudIconButton(icon: Icons.close_rounded, tooltip: 'Hide, keep it as due', onTap: () => planner.hideAlert(reminder)),
            ],
          ),
          const SizedBox(height: 4),
          Text(
            reminder.title,
            maxLines: 3,
            overflow: TextOverflow.ellipsis,
            style: const TextStyle(color: HudColors.text, fontSize: 16, fontWeight: FontWeight.w600),
          ),
          if (note != null && note.isNotEmpty && note != reminder.title)
            Text(note, maxLines: 2, overflow: TextOverflow.ellipsis, style: const TextStyle(color: HudColors.textDim, fontSize: 13)),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              FilledButton(onPressed: () => planner.finishReminder(reminder), child: const Text('Done')),
              OutlinedButton(onPressed: () => planner.snoozeReminder(reminder.id), child: const Text('10 min')),
              OutlinedButton(
                onPressed: () => planner.snoozeReminder(reminder.id, const Duration(hours: 1)),
                child: const Text('1 hour'),
              ),
              TextButton(
                onPressed: () => planner.snoozeReminder(reminder.id, tomorrow.difference(now)),
                child: const Text('Tomorrow 9 AM'),
              ),
              if (widget.onOpenNote != null && noteId != null)
                TextButton.icon(
                  icon: const Icon(Icons.sticky_note_2_outlined, size: 15),
                  label: const Text('Open note'),
                  onPressed: () => widget.onOpenNote!(noteId),
                ),
            ],
          ),
        ],
      ),
    );
  }
}
