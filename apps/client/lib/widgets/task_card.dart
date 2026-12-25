import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:flutter/services.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';

class TaskCard extends StatelessWidget {
  final TaskItem task;
  final VoidCallback? onPromotePriority;
  final VoidCallback? onCancel;

  const TaskCard({
    super.key,
    required this.task,
    this.onPromotePriority,
    this.onCancel,
  });

  /// Null for the usual priority, which is not worth a word.
  static (String, Color)? _priority(String priority) => switch (priority.toLowerCase()) {
        'critical' => ('Critical', HudColors.red),
        'high' => ('High priority', HudColors.amber),
        'low' => ('Low priority', HudColors.steel),
        _ => null,
      };

  static String _words(String code) {
    final words = code.replaceAll('_', ' ').trim();
    return words.isEmpty ? '' : words[0].toUpperCase() + words.substring(1);
  }

  @override
  Widget build(BuildContext context) {
    final priority = _priority(task.priority);
    final description = task.description ?? '';
    return HudCard(
      margin: const EdgeInsets.only(bottom: 8),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(task.title, maxLines: 2, overflow: TextOverflow.ellipsis, style: HudText.strong),
                    const SizedBox(height: 2),
                    Text(
                      '${_words(task.agentRole)} on ${task.targetDevice == 'windows' ? 'this PC' : 'the phone'}',
                      style: HudText.dim,
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 10),
              if (priority != null) ...[HudBadge(priority.$1, color: priority.$2), const SizedBox(width: 6)],
              HudBadge(
                task.isAwaitingApproval ? 'Needs your OK' : _words(task.status),
                color: _statusColor(task.status),
              ),
            ],
          ),
          if (task.isRunning) ...[
            const SizedBox(height: 10),
            LinearProgressIndicator(
              value: task.progressPct > 0 ? task.progressPct / 100 : null,
              minHeight: 4,
              borderRadius: HudRadius.pill,
            ),
          ],
          if (description.isNotEmpty && description != task.title) ...[
            const SizedBox(height: 8),
            Text(
              description,
              style: HudText.body.copyWith(color: HudColors.textDim),
              maxLines: 2,
              overflow: TextOverflow.ellipsis,
            ),
          ],
          if (task.resultSummary != null) ...[
            const SizedBox(height: 10),
            _buildTaskResult(context, task.resultSummary!),
          ],
          if (task.errorMessage != null) ...[
            const SizedBox(height: 10),
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.error_outline_rounded, size: 18, color: HudColors.red),
                const SizedBox(width: 8),
                Expanded(child: Text(task.errorMessage!, style: HudText.body)),
              ],
            ),
          ],
          if ((task.isPending || task.isRunning) && (onCancel != null || onPromotePriority != null)) ...[
            const SizedBox(height: 6),
            Wrap(
              children: [
                if (task.isPending && onPromotePriority != null && task.priority != 'critical')
                  TextButton.icon(
                    onPressed: onPromotePriority,
                    icon: const Icon(Icons.arrow_upward_rounded, size: 16),
                    label: const Text('Prioritize'),
                  ),
                if (onCancel != null)
                  TextButton.icon(
                    onPressed: onCancel,
                    style: TextButton.styleFrom(foregroundColor: HudColors.red),
                    icon: const Icon(Icons.close_rounded, size: 16),
                    label: const Text('Cancel'),
                  ),
              ],
            ),
          ],
        ],
      ),
    );
  }

  Color _statusColor(String status) => switch (status.toLowerCase()) {
        'running' => HudColors.sky,
        'completed' => HudColors.green,
        'awaiting_approval' => HudColors.amber,
        'failed' => HudColors.red,
        _ => HudColors.steel,
      };

  Widget _buildTaskResult(BuildContext context, String summary) {
    final linkRegex = RegExp(r'\[([^\]]+)\]\(([^)]+)\)');
    final matches = linkRegex.allMatches(summary).toList();

    if (matches.isNotEmpty) {
      final firstLine = summary.split('\n').first.replaceAll('*', '').replaceAll('`', '');
      return Container(
        width: double.infinity,
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(
          color: HudColors.field,
          borderRadius: BorderRadius.circular(8),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(firstLine, style: HudText.strong),
            const SizedBox(height: 6),
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 180),
              child: ListView.separated(
                shrinkWrap: true,
                itemCount: matches.length,
                separatorBuilder: (context, index) => const SizedBox(height: 4),
                itemBuilder: (context, i) {
                  final m = matches[i];
                  final name = m.group(1) ?? '';
                  final path = m.group(2) ?? '';
                  return InkWell(
                    onTap: () => apiService.openPath(path, reveal: false),
                    borderRadius: BorderRadius.circular(6),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(vertical: 2, horizontal: 4),
                      child: Row(
                        children: [
                          const Icon(Icons.description, size: 14, color: HudColors.teal),
                          const SizedBox(width: 6),
                          Expanded(
                            child: Text(
                              name,
                              style: const TextStyle(color: HudColors.text, fontSize: 12),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          IconButton(
                            icon: const Icon(Icons.copy, size: 16, color: HudColors.teal),
                            tooltip: 'Copy Path',
                            constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                            padding: EdgeInsets.zero,
                            onPressed: () {
                              Clipboard.setData(ClipboardData(text: path));
                              ScaffoldMessenger.of(context).showSnackBar(
                                const SnackBar(content: Text('Copied path to clipboard'), duration: Duration(seconds: 1)),
                              );
                            },
                          ),
                          IconButton(
                            icon: const Icon(Icons.open_in_new, size: 16, color: HudColors.teal),
                            tooltip: 'Open',
                            constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                            padding: EdgeInsets.zero,
                            onPressed: () => apiService.openPath(path, reveal: false),
                          ),
                          IconButton(
                            icon: Icon(Icons.folder_shared_outlined, size: 16, color: HudColors.textDim),
                            tooltip: 'Show in Explorer',
                            constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                            padding: EdgeInsets.zero,
                            onPressed: () => apiService.openPath(path, reveal: true),
                          ),
                        ],
                      ),
                    ),
                  );
                },
              ),
            ),
          ],
        ),
      );
    }

    return Container(
      width: double.infinity,
      padding: const EdgeInsets.all(8),
      decoration: BoxDecoration(
        color: HudColors.field,
        borderRadius: BorderRadius.circular(6),
      ),
      child: Text(
        summary,
        style: HudText.body,
      ),
    );
  }
}
