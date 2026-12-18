import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/memory.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/widgets/telemetry_sparkline_card.dart';

class RightContextPanel extends StatelessWidget {
  final List<TaskItem> tasks;
  final List<ReminderItem> reminders;
  final List<MemoryEntryItem> memories;
  final List<Map<String, String>> messages;
  final double? cpuPercent;
  final double? ramPercent;
  final int? batteryPercent;
  final int latencyMs;
  final List<double> cpuHistory;
  final List<double> latencyHistory;
  final ValueChanged<String> onDispatchCommand;
  final ValueChanged<int> onSelectTab;
  final VoidCallback onOpenSync;
  final VoidCallback onOpenResearchModal;
  final VoidCallback onOpenReminderModal;

  const RightContextPanel({
    super.key,
    required this.tasks,
    required this.reminders,
    required this.memories,
    required this.messages,
    this.cpuPercent,
    this.ramPercent,
    this.batteryPercent,
    this.latencyMs = 0,
    this.cpuHistory = const [],
    this.latencyHistory = const [],
    required this.onDispatchCommand,
    required this.onSelectTab,
    required this.onOpenSync,
    required this.onOpenResearchModal,
    required this.onOpenReminderModal,
  });

  @override
  Widget build(BuildContext context) {
    final activeTask = tasks.cast<TaskItem?>().firstWhere(
          (t) => t != null && (t.isRunning || t.isAwaitingApproval || t.isPending),
          orElse: () => tasks.isNotEmpty ? tasks.first : null,
        );
    final nextReminder = reminders.cast<ReminderItem?>().firstWhere(
          (r) => r != null && (r.isPending || r.isDue),
          orElse: () => null,
        );
    final workingMemory = memories.cast<MemoryEntryItem?>().firstWhere(
          (m) => m != null && !m.archived && m.tier == 'working',
          orElse: () => null,
        );
    final longTermMemory = memories.cast<MemoryEntryItem?>().firstWhere(
          (m) => m != null && !m.archived && m.tier == 'long_term',
          orElse: () => memories.isNotEmpty ? memories.first : null,
        );
    final recentMsgs = messages.length > 3 ? messages.sublist(messages.length - 3) : messages;

    return Container(
      width: 300,
      decoration: BoxDecoration(
        color: const Color(0xFF131724),
        border: Border(left: BorderSide(color: Colors.white.withValues(alpha: 0.07))),
      ),
      child: ListView(
        padding: const EdgeInsets.all(14),
        children: [
          // 1. Quick Controls Card
          _PanelSectionCard(
            title: 'Quick Controls',
            child: GridView.count(
              crossAxisCount: 3,
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              mainAxisSpacing: 8,
              crossAxisSpacing: 8,
              childAspectRatio: 1.08,
              children: [
                _QuickControlTile(
                  icon: Icons.monitor_heart_outlined,
                  label: 'Telemetry',
                  color: const Color(0xFF22D3EE),
                  onTap: () => onDispatchCommand('show system telemetry'),
                ),
                _QuickControlTile(
                  icon: Icons.search_rounded,
                  label: 'Find PDFs',
                  color: const Color(0xFFC084FC),
                  onTap: () => onDispatchCommand('find all pdf files in downloads'),
                ),
                _QuickControlTile(
                  icon: Icons.public_rounded,
                  label: 'Research',
                  color: const Color(0xFF60A5FA),
                  onTap: onOpenResearchModal,
                ),
                _QuickControlTile(
                  icon: Icons.alarm_add_outlined,
                  label: 'Remind',
                  color: const Color(0xFFFBBF24),
                  onTap: onOpenReminderModal,
                ),
                _QuickControlTile(
                  icon: Icons.checklist_rounded,
                  label: 'Tasks',
                  color: const Color(0xFF34D399),
                  onTap: () => onSelectTab(2),
                ),
                _QuickControlTile(
                  icon: Icons.sync_rounded,
                  label: 'Sync PC',
                  color: const Color(0xFFEC4899),
                  onTap: onOpenSync,
                ),
              ],
            ),
          ),

          const SizedBox(height: 12),

          // 2. Current Task & Memory Card
          _PanelSectionCard(
            title: 'Current Task & Memory',
            trailing: IconButton(
              icon: Icon(Icons.open_in_new_rounded, size: 15, color: Colors.grey.shade400),
              tooltip: 'Open Memory & Knowledge',
              padding: EdgeInsets.zero,
              constraints: const BoxConstraints(),
              onPressed: () => onSelectTab(3),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                _ContextLineItem(
                  barColor: const Color(0xFF38BDF8),
                  label: 'Active',
                  value: activeTask != null ? activeTask.title : 'Idle — Ready for commands',
                ),
                if (workingMemory != null) ...[
                  const SizedBox(height: 8),
                  _ContextLineItem(
                    barColor: const Color(0xFF22D3EE),
                    label: 'Working Memory',
                    value: '"${workingMemory.content}"',
                  ),
                ],
                const SizedBox(height: 8),
                _ContextLineItem(
                  barColor: const Color(0xFF6366F1),
                  label: 'Next Reminder',
                  value: nextReminder != null ? nextReminder.title : 'No upcoming reminders',
                ),
                const SizedBox(height: 8),
                _ContextLineItem(
                  barColor: const Color(0xFFC084FC),
                  label: 'Long-Term Memory (${memories.where((m) => !m.archived).length})',
                  value: longTermMemory != null
                      ? '"${longTermMemory.content}"'
                      : '"Jarvis learns automatically as you chat"',
                ),
              ],
            ),
          ),

          const SizedBox(height: 12),

          // 3. 2x2 System Telemetry & Latency Sparkline Grid
          Row(
            children: [
              Expanded(
                child: TelemetrySparklineCard(
                  icon: Icons.memory_rounded,
                  label: 'CPU',
                  value: cpuPercent != null ? '${cpuPercent!.toStringAsFixed(0)}%' : '--%',
                  accentColor: const Color(0xFF38BDF8),
                  points: cpuHistory,
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: TelemetrySparklineCard(
                  icon: Icons.storage_rounded,
                  label: 'RAM',
                  value: ramPercent != null ? '${ramPercent!.toStringAsFixed(0)}%' : '--%',
                  accentColor: const Color(0xFFC084FC),
                  progressRatio: ramPercent != null ? (ramPercent! / 100.0) : 0.25,
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TelemetrySparklineCard(
                  icon: Icons.battery_charging_full_rounded,
                  label: 'Battery',
                  value: batteryPercent != null ? '$batteryPercent%' : 'AC',
                  accentColor: const Color(0xFF818CF8),
                  points: const [78, 80, 81, 82, 83, 85],
                ),
              ),
              const SizedBox(width: 8),
              Expanded(
                child: TelemetrySparklineCard(
                  icon: Icons.bolt_rounded,
                  label: 'AI Latency',
                  value: latencyMs > 0 ? '${latencyMs}ms' : '--ms',
                  accentColor: const Color(0xFF34D399),
                  points: latencyHistory,
                ),
              ),
            ],
          ),

          const SizedBox(height: 12),

          // 4. Recent Activity Feed
          _PanelSectionCard(
            title: 'Recent Activity Feed',
            trailing: InkWell(
              onTap: () => onSelectTab(1),
              child: Text(
                'Open Chat',
                style: TextStyle(color: Colors.cyanAccent.shade200, fontSize: 11),
              ),
            ),
            child: recentMsgs.isEmpty
                ? Text(
                    'No recent activity yet.',
                    style: TextStyle(color: Colors.grey.shade500, fontSize: 12),
                  )
                : Column(
                    children: recentMsgs.reversed.map((m) {
                      final isUser = m['role'] == 'user';
                      final rawText = (m['text'] ?? '').replaceAll('\n', ' ');
                      final preview = rawText.length > 72 ? '${rawText.substring(0, 72)}...' : rawText;
                      return InkWell(
                        onTap: () => onSelectTab(1),
                        borderRadius: BorderRadius.circular(8),
                        child: Padding(
                          padding: const EdgeInsets.symmetric(vertical: 5),
                          child: Row(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              CircleAvatar(
                                radius: 11,
                                backgroundColor: isUser
                                    ? const Color(0xFF22D3EE).withValues(alpha: 0.2)
                                    : const Color(0xFF8B5CF6).withValues(alpha: 0.25),
                                child: Icon(
                                  isUser ? Icons.person : Icons.auto_awesome,
                                  size: 12,
                                  color: isUser ? const Color(0xFF67E8F9) : const Color(0xFFC084FC),
                                ),
                              ),
                              const SizedBox(width: 8),
                              Expanded(
                                child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(
                                      isUser ? 'You' : 'Jarvis AI',
                                      style: const TextStyle(
                                        color: Colors.white,
                                        fontSize: 11,
                                        fontWeight: FontWeight.w600,
                                      ),
                                    ),
                                    Text(
                                      preview,
                                      style: TextStyle(
                                        color: Colors.grey.shade400,
                                        fontSize: 11,
                                        height: 1.3,
                                      ),
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                  ],
                                ),
                              ),
                            ],
                          ),
                        ),
                      );
                    }).toList(),
                  ),
          ),
        ],
      ),
    );
  }
}

class _PanelSectionCard extends StatelessWidget {
  final String title;
  final Widget? trailing;
  final Widget child;

  const _PanelSectionCard({
    required this.title,
    this.trailing,
    required this.child,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(13),
      decoration: BoxDecoration(
        color: const Color(0xFF1A1F30),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Text(
                  title,
                  style: const TextStyle(
                    color: Colors.white,
                    fontSize: 12.5,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
              ?trailing,
            ],
          ),
          const SizedBox(height: 10),
          child,
        ],
      ),
    );
  }
}

class _QuickControlTile extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  const _QuickControlTile({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return Material(
      color: const Color(0xFF22283D),
      borderRadius: BorderRadius.circular(11),
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(11),
        child: Container(
          decoration: BoxDecoration(
            borderRadius: BorderRadius.circular(11),
            border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
          ),
          padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 8),
          child: Column(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              Icon(icon, size: 18, color: color),
              const SizedBox(height: 5),
              Text(
                label,
                style: TextStyle(color: Colors.grey.shade200, fontSize: 10.5),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                textAlign: TextAlign.center,
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _ContextLineItem extends StatelessWidget {
  final Color barColor;
  final String label;
  final String value;

  const _ContextLineItem({
    required this.barColor,
    required this.label,
    required this.value,
  });

  @override
  Widget build(BuildContext context) {
    return Row(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          width: 3,
          height: 28,
          margin: const EdgeInsets.only(top: 2),
          decoration: BoxDecoration(
            color: barColor,
            borderRadius: BorderRadius.circular(2),
          ),
        ),
        const SizedBox(width: 9),
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                label,
                style: TextStyle(color: Colors.grey.shade400, fontSize: 10.5),
              ),
              Text(
                value,
                style: const TextStyle(
                  color: Colors.white,
                  fontSize: 12,
                  fontWeight: FontWeight.w500,
                ),
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
              ),
            ],
          ),
        ),
      ],
    );
  }
}
