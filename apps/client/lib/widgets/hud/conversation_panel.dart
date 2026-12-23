import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

/// Right column: the conversation and the reminders, always next to whatever page is open.
class ConversationPanel extends StatefulWidget {
  final Widget messages;
  final Widget input;
  final List<ReminderItem> reminders;
  final VoidCallback onExpand;
  final VoidCallback onClearHistory;
  final VoidCallback onOpenVoiceSettings;
  final VoidCallback onAddReminder;
  final ValueChanged<String> onDismissReminder;

  const ConversationPanel({
    super.key,
    required this.messages,
    required this.input,
    required this.reminders,
    required this.onExpand,
    required this.onClearHistory,
    required this.onOpenVoiceSettings,
    required this.onAddReminder,
    required this.onDismissReminder,
  });

  @override
  State<ConversationPanel> createState() => _ConversationPanelState();
}

class _ConversationPanelState extends State<ConversationPanel> {
  bool _showReminders = false;

  @override
  Widget build(BuildContext context) {
    final open = widget.reminders.where((r) => r.isDue || r.isPending).toList()
      ..sort((a, b) => a.triggerAt.compareTo(b.triggerAt));
    return HudPanel(
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(14, 7, 8, 7),
            child: Row(
              children: [
                HudTab(label: 'CHAT', selected: !_showReminders, onTap: () => setState(() => _showReminders = false)),
                HudTab(
                  label: 'REMINDERS',
                  badge: open.length,
                  selected: _showReminders,
                  onTap: () => setState(() => _showReminders = true),
                ),
                const Spacer(),
                if (_showReminders)
                  HudIconButton(icon: Icons.add_rounded, tooltip: 'Add reminder', onTap: widget.onAddReminder)
                else ...[
                  HudIconButton(icon: Icons.graphic_eq_rounded, tooltip: 'Voice settings', onTap: widget.onOpenVoiceSettings),
                  HudIconButton(icon: Icons.delete_sweep_outlined, tooltip: 'Clear chat', onTap: widget.onClearHistory),
                  HudIconButton(icon: Icons.open_in_full_rounded, tooltip: 'Open full chat', onTap: widget.onExpand),
                ],
              ],
            ),
          ),
          Container(height: 1, color: HudColors.lineSoft),
          Expanded(child: _showReminders ? _buildReminders(open) : widget.messages),
          widget.input,
        ],
      ),
    );
  }

  Widget _buildReminders(List<ReminderItem> open) {
    if (open.isEmpty) {
      return const Center(
        child: Text('No reminders yet.', style: TextStyle(color: HudColors.textDim, fontSize: 12.5)),
      );
    }
    return ListView.separated(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
      itemCount: open.length,
      separatorBuilder: (_, _) => Container(height: 1, color: HudColors.lineSoft),
      itemBuilder: (context, i) {
        final reminder = open[i];
        final time = reminder.triggerAt.toLocal();
        final clock = TimeOfDay.fromDateTime(time).format(context);
        return Row(
          children: [
            Expanded(
              child: Padding(
                padding: const EdgeInsets.symmetric(vertical: 9),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      reminder.title,
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: HudColors.text, fontSize: 12.5, fontWeight: FontWeight.w600),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      reminder.isDue ? 'Due now' : '${time.day}/${time.month} at $clock',
                      style: TextStyle(color: reminder.isDue ? HudColors.amber : HudColors.textDim, fontSize: 11.5),
                    ),
                  ],
                ),
              ),
            ),
            HudIconButton(
              icon: Icons.check_rounded,
              tooltip: 'Dismiss reminder',
              color: HudColors.teal,
              onTap: () => widget.onDismissReminder(reminder.id),
            ),
          ],
        );
      },
    );
  }
}
