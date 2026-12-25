import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/app_header.dart';

enum ComputerUseModeUi {
  dryRun('dry_run', 'Preview', 'Only says what it would do', HudColors.steel, Icons.visibility_outlined),
  guide('guide', 'Guide', 'Shows you where to click', HudColors.teal, Icons.ads_click_rounded),
  background('background', 'Background', 'Works in windows without moving your mouse', HudColors.sky, Icons.layers_outlined),
  drive('drive', 'Control', 'Clicks and types for you; risky steps ask first', HudColors.amber, Icons.mouse_outlined);

  final String wireValue;
  final String label;
  final String meaning;
  final Color color;
  final IconData icon;

  const ComputerUseModeUi(this.wireValue, this.label, this.meaning, this.color, this.icon);
}

const List<String> kDefaultExcludedApps = [
  '1password',
  'bitwarden',
  'keepass',
  'lastpass',
  'dashlane',
  'incognito',
  'inprivate',
  'private browsing',
];

class ScreenCompanionStep {
  final String id;
  final String event;
  final String label;
  final String? detail;
  final int? targetX;
  final int? targetY;
  final bool requiresConfirmation;

  /// Identifies the waiting action when the user presses Allow or Deny.
  final String? confirmId;
  final DateTime timestamp;

  ScreenCompanionStep({
    required this.id,
    required this.event,
    required this.label,
    this.detail,
    this.targetX,
    this.targetY,
    this.requiresConfirmation = false,
    this.confirmId,
    DateTime? timestamp,
  }) : timestamp = timestamp ?? DateTime.now();
}

class ScreenPrivacyConsentResult {
  final bool granted;
  final bool privateSingleApp;
  final String targetApp;
  final List<String> excludedApps;

  const ScreenPrivacyConsentResult({
    required this.granted,
    required this.privateSingleApp,
    required this.targetApp,
    required this.excludedApps,
  });
}

/// One-time privacy consent dialog shown before capturing the very first screen frame.
class ScreenPrivacyConsentDialog extends StatefulWidget {
  final String providerLabel;
  final List<String> initialExcludedApps;
  final String initialTargetApp;

  const ScreenPrivacyConsentDialog({
    super.key,
    this.providerLabel = 'Gemini Live, or the AI service you chose',
    this.initialExcludedApps = kDefaultExcludedApps,
    this.initialTargetApp = '',
  });

  @override
  State<ScreenPrivacyConsentDialog> createState() => _ScreenPrivacyConsentDialogState();
}

class _ScreenPrivacyConsentDialogState extends State<ScreenPrivacyConsentDialog> {
  late List<String> _excluded;
  bool _singleAppOnly = false;
  late TextEditingController _targetAppCtrl;
  final TextEditingController _addExcludedCtrl = TextEditingController();

  @override
  void initState() {
    super.initState();
    _excluded = List<String>.from(widget.initialExcludedApps);
    _singleAppOnly = widget.initialTargetApp.trim().isNotEmpty;
    _targetAppCtrl = TextEditingController(text: widget.initialTargetApp);
  }

  @override
  void dispose() {
    _targetAppCtrl.dispose();
    _addExcludedCtrl.dispose();
    super.dispose();
  }

  void _addExcluded() {
    final val = _addExcludedCtrl.text.trim().toLowerCase();
    if (val.isEmpty || _excluded.contains(val)) return;
    setState(() {
      _excluded.add(val);
      _addExcludedCtrl.clear();
    });
  }

  @override
  Widget build(BuildContext context) {
    return AlertDialog(
      title: const Row(
        children: [
          Icon(Icons.privacy_tip_outlined, color: HudColors.teal, size: 22),
          SizedBox(width: 10),
          Text('Share your screen?', style: TextStyle(color: HudColors.text, fontSize: 16, fontWeight: FontWeight.w600)),
        ],
      ),
      content: SizedBox(
        width: 460,
        child: SingleChildScrollView(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                'Pictures of your screen are sent to the AI service named below whenever the screen changes. In Control mode the assistant can also click and type for you; risky actions ask first.',
                style: const TextStyle(color: HudColors.steel, fontSize: 13),
              ),
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: HudColors.field,
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: HudColors.lineSoft),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.cloud_outlined, color: HudColors.sky, size: 18),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Pictures go to: ${widget.providerLabel}',
                        style: const TextStyle(color: HudColors.text, fontSize: 12),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 12),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                title: const Text('Only one app'),
                subtitle: const Text('See and use only the window you name'),
                value: _singleAppOnly,
                onChanged: (v) => setState(() => _singleAppOnly = v),
              ),
              if (_singleAppOnly) ...[
                TextField(
                  controller: _targetAppCtrl,
                  style: const TextStyle(color: HudColors.text, fontSize: 13),
                  decoration: InputDecoration(
                    hintText: 'Name of the app, for example Chrome',
                  ),
                ),
                const SizedBox(height: 10),
              ],
              const Text('Hidden apps (shown as black)', style: TextStyle(color: HudColors.text, fontSize: 13, fontWeight: FontWeight.w600)),
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: _excluded
                    .map(
                      (app) => Chip(
                        label: Text(app, style: const TextStyle(color: HudColors.steel, fontSize: 12)),
                        deleteIcon: const Icon(Icons.close_rounded, size: 14, color: HudColors.textDim),
                        onDeleted: () => setState(() => _excluded.remove(app)),
                      ),
                    )
                    .toList(),
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _addExcludedCtrl,
                      style: const TextStyle(color: HudColors.text, fontSize: 13),
                      onSubmitted: (_) => _addExcluded(),
                      decoration: InputDecoration(
                        hintText: 'Hide another app or window title',
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  TextButton(onPressed: _addExcluded, child: const Text('Add')),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                'Press Esc twice quickly to stop everything on the screen.',
                style: const TextStyle(color: HudColors.amber, fontSize: 12),
              ),
            ],
          ),
        ),
      ),
      actions: [
        TextButton(
          onPressed: () => Navigator.of(context).pop(null),
          child: const Text('Cancel'),
        ),
        FilledButton.icon(
          onPressed: () => Navigator.of(context).pop(
            ScreenPrivacyConsentResult(
              granted: true,
              privateSingleApp: _singleAppOnly,
              targetApp: _singleAppOnly ? _targetAppCtrl.text.trim() : '',
              excludedApps: _excluded,
            ),
          ),
          icon: const Icon(Icons.check_rounded, size: 16),
          label: const Text('Share screen'),
        ),
      ],
    );
  }
}

/// Lightweight on-screen status, visual guide preview, confirmation card & panic Stop bar.
class ScreenCompanionOverlay extends StatelessWidget {
  final ComputerUseModeUi mode;
  final String status; // Listening | Thinking | Acting | Paused | Done | Stopped
  final bool screenWatchEnabled;
  final List<ScreenCompanionStep> steps;
  final String? guideLabel;
  final int? guideX;
  final int? guideY;
  final VoidCallback onStopPanic;
  final ValueChanged<ComputerUseModeUi> onModeChanged;
  final ValueChanged<ScreenCompanionStep>? onConfirmStep;
  final ValueChanged<ScreenCompanionStep>? onDenyStep;

  const ScreenCompanionOverlay({
    super.key,
    required this.mode,
    required this.status,
    required this.screenWatchEnabled,
    required this.steps,
    this.guideLabel,
    this.guideX,
    this.guideY,
    required this.onStopPanic,
    required this.onModeChanged,
    this.onConfirmStep,
    this.onDenyStep,
  });

  Color _statusColor() {
    switch (status.toLowerCase()) {
      case 'listening':
        return HudColors.teal;
      case 'thinking':
        return HudColors.sky;
      case 'acting':
        return HudColors.amber;
      case 'paused':
      case 'stopped':
        return HudColors.red;
      default:
        return HudColors.green;
    }
  }

  @override
  Widget build(BuildContext context) {
    final sColor = _statusColor();
    final pendingConfirm = steps.where((s) => s.requiresConfirmation).toList();

    return Container(
      margin: const EdgeInsets.only(bottom: 12),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: HudColors.panel.withValues(alpha: 0.96),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: sColor.withValues(alpha: 0.45)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              Icon(Icons.circle, size: 9, color: sColor),
              const SizedBox(width: 8),
              Expanded(
                child: Text(
                  'Screen agent: $status${screenWatchEnabled ? ', watching' : ''}',
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: HudText.strong,
                ),
              ),
              ScreenModeMenu(mode: mode, onSelected: onModeChanged),
              const SizedBox(width: 8),
              Tooltip(
                message: 'Or press Esc twice',
                child: FilledButton.icon(
                  onPressed: onStopPanic,
                  style: FilledButton.styleFrom(backgroundColor: HudColors.redDeep, foregroundColor: HudColors.text),
                  icon: const Icon(Icons.stop_rounded, size: 18),
                  label: const Text('Stop'),
                ),
              ),
            ],
          ),
          if (guideLabel != null && guideX != null && guideY != null) ...[
            const SizedBox(height: 8),
            Container(
              padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
              decoration: BoxDecoration(
                color: mode.color.withValues(alpha: 0.12),
                borderRadius: BorderRadius.circular(8),
                border: Border.all(color: mode.color.withValues(alpha: 0.45)),
              ),
              child: Row(
                children: [
                  Icon(mode == ComputerUseModeUi.guide ? Icons.ads_click_rounded : Icons.preview_rounded, size: 15, color: mode.color),
                  const SizedBox(width: 8),
                  Expanded(
                    child: Text(
                      '${mode.label} target: $guideLabel ($guideX, $guideY)',
                      style: TextStyle(color: mode.color, fontSize: 12, fontWeight: FontWeight.w600),
                    ),
                  ),
                ],
              ),
            ),
          ],
          if (pendingConfirm.isNotEmpty) ...[
            const SizedBox(height: 8),
            for (final step in pendingConfirm.take(2))
              Container(
                margin: const EdgeInsets.only(bottom: 4),
                padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 7),
                decoration: BoxDecoration(
                  color: HudColors.amber.withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: HudColors.amber.withValues(alpha: 0.5)),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.shield_outlined, size: 16, color: HudColors.amber),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        step.label,
                        style: const TextStyle(color: HudColors.text, fontSize: 12),
                      ),
                    ),
                    TextButton(
                      onPressed: () => onDenyStep?.call(step),
                      child: const Text('Deny', style: TextStyle(color: HudColors.red, fontSize: 12)),
                    ),
                    FilledButton(
                      onPressed: () => onConfirmStep?.call(step),
                      child: const Text('Allow', style: TextStyle(fontSize: 12, fontWeight: FontWeight.w600)),
                    ),
                  ],
                ),
              ),
          ],
          if (steps.isNotEmpty && pendingConfirm.isEmpty) ...[
            const SizedBox(height: 6),
            Text(
              steps.last.label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(color: HudColors.steel, fontSize: 12),
            ),
          ],
        ],
      ),
    );
  }
}
