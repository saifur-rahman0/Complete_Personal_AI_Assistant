import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/models/approval.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

class ApprovalCard extends StatelessWidget {
  final ApprovalItem approval;
  final Function(bool approved) onResolve;
  final bool isResolving;

  const ApprovalCard({
    super.key,
    required this.approval,
    required this.onResolve,
    this.isResolving = false,
  });

  @override
  Widget build(BuildContext context) {
    final details = approval.details.isEmpty ? '' : _formatDetails(approval.details);
    return HudCard(
      margin: const EdgeInsets.only(bottom: 10),
      padding: const EdgeInsets.all(16),
      border: HudColors.amber.withValues(alpha: 0.5),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Icon(Icons.shield_outlined, color: HudColors.amber, size: 20),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(approval.description, style: HudText.section),
                    const SizedBox(height: 2),
                    Text('${_words(approval.actionType)}. Nothing happens until you answer.', style: HudText.dim),
                  ],
                ),
              ),
            ],
          ),
          if (details.isNotEmpty) ...[
            const SizedBox(height: 12),
            Container(
              width: double.infinity,
              padding: const EdgeInsets.all(12),
              decoration: const BoxDecoration(color: HudColors.field, borderRadius: HudRadius.medium),
              child: SelectableText(details, style: HudText.body),
            ),
          ],
          const SizedBox(height: 14),
          if (isResolving)
            const SizedBox.square(dimension: 24, child: CircularProgressIndicator(strokeWidth: 2))
          else
            Wrap(
              spacing: 10,
              runSpacing: 10,
              children: [
                FilledButton.icon(
                  onPressed: () => onResolve(true),
                  icon: const Icon(Icons.check_rounded, size: 18),
                  label: const Text('Approve'),
                ),
                OutlinedButton.icon(
                  onPressed: () => onResolve(false),
                  icon: const Icon(Icons.close_rounded, size: 18),
                  label: const Text('Reject'),
                ),
              ],
            ),
        ],
      ),
    );
  }

  /// `move_file` reads as `Move file`.
  static String _words(String code) {
    final words = code.replaceAll('_', ' ').trim();
    return words.isEmpty ? 'Action' : words[0].toUpperCase() + words.substring(1);
  }

  String _formatDetails(Map<String, dynamic> details) {
    if (details.containsKey('total_files')) {
      final total = details['total_files'];
      final categories = details['categories'] as Map<String, dynamic>? ?? {};
      return 'Plan: Move $total files into [${categories.keys.join(", ")}]';
    }
    if (details.containsKey('destination')) {
      final source = details['source'] ?? details['source_path'];
      return ['From: $source', 'To: ${details['destination']}'].skip(source == null ? 1 : 0).join('\n');
    }
    return details.entries.map((e) => '${e.key}: ${e.value}').take(3).join('\n');
  }
}
