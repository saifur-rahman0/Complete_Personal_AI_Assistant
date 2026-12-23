import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

enum ComputerUseModeUi {
  dryRun('dry_run', 'Preview', Color(0xFF94A3B8), Icons.visibility_outlined),
  guide('guide', 'Guide', HudColors.teal, Icons.ads_click_rounded),
  background('background', 'Background', HudColors.sky, Icons.layers_outlined),
  drive('drive', 'Control', Color(0xFFF59E0B), Icons.mouse_outlined);

  final String wireValue;
  final String label;
  final Color color;
  final IconData icon;

  const ComputerUseModeUi(this.wireValue, this.label, this.color, this.icon);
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
    this.providerLabel = 'Gemini Live / configured HybridModelRouter provider',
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
      backgroundColor: const Color(0xFF151929),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(18)),
      title: const Row(
        children: [
          Icon(Icons.privacy_tip_outlined, color: HudColors.teal, size: 22),
          SizedBox(width: 10),
          Text('Screen Privacy Consent', style: TextStyle(color: Colors.white, fontSize: 17, fontWeight: FontWeight.w700)),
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
                'Before capturing your first screen frame, confirm how changed screenshots may be shared. In Control mode the assistant can also click and type for you; risky actions ask first.',
                style: TextStyle(color: Colors.grey.shade300, fontSize: 13),
              ),
              const SizedBox(height: 12),
              Container(
                padding: const EdgeInsets.all(10),
                decoration: BoxDecoration(
                  color: HudColors.field,
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.cloud_outlined, color: HudColors.sky, size: 18),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        'Provider receiving frames: ${widget.providerLabel}',
                        style: const TextStyle(color: Colors.white, fontSize: 12.2),
                      ),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 12),
              SwitchListTile(
                contentPadding: EdgeInsets.zero,
                activeThumbColor: HudColors.teal,
                title: const Text('Single-App Private Mode', style: TextStyle(color: Colors.white, fontSize: 13.5)),
                subtitle: Text('Capture and act on one chosen window only', style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5)),
                value: _singleAppOnly,
                onChanged: (v) => setState(() => _singleAppOnly = v),
              ),
              if (_singleAppOnly) ...[
                TextField(
                  controller: _targetAppCtrl,
                  style: const TextStyle(color: Colors.white, fontSize: 13),
                  decoration: InputDecoration(
                    hintText: 'Target app title (e.g. VS Code, Chrome)',
                    hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 12.5),
                    filled: true,
                    fillColor: HudColors.field,
                    isDense: true,
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: BorderSide.none),
                  ),
                ),
                const SizedBox(height: 10),
              ],
              const Text('Excluded Apps (auto-masked black)', style: TextStyle(color: Colors.white, fontSize: 13, fontWeight: FontWeight.w600)),
              const SizedBox(height: 6),
              Wrap(
                spacing: 6,
                runSpacing: 6,
                children: _excluded
                    .map(
                      (app) => Chip(
                        backgroundColor: HudColors.raised,
                        label: Text(app, style: const TextStyle(color: Colors.white70, fontSize: 11.5)),
                        deleteIcon: const Icon(Icons.close_rounded, size: 14, color: Colors.white54),
                        onDeleted: () => setState(() => _excluded.remove(app)),
                        visualDensity: VisualDensity.compact,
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
                      style: const TextStyle(color: Colors.white, fontSize: 12.5),
                      onSubmitted: (_) => _addExcluded(),
                      decoration: InputDecoration(
                        hintText: 'Add app or title pattern to hide...',
                        hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 12),
                        filled: true,
                        fillColor: HudColors.field,
                        isDense: true,
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(8), borderSide: BorderSide.none),
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  TextButton(onPressed: _addExcluded, child: const Text('Add')),
                ],
              ),
              const SizedBox(height: 8),
              Text(
                'Press Esc twice within 1 second anytime to abort all screen actions and release held keys.',
                style: TextStyle(color: Colors.amber.shade200, fontSize: 11.5),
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
          style: FilledButton.styleFrom(backgroundColor: HudColors.teal, foregroundColor: HudColors.background),
          onPressed: () => Navigator.of(context).pop(
            ScreenPrivacyConsentResult(
              granted: true,
              privateSingleApp: _singleAppOnly,
              targetApp: _singleAppOnly ? _targetAppCtrl.text.trim() : '',
              excludedApps: _excluded,
            ),
          ),
          icon: const Icon(Icons.check_rounded, size: 16),
          label: const Text('Allow Screen Watch', style: TextStyle(fontWeight: FontWeight.w700)),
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
        return const Color(0xFFF59E0B);
      case 'paused':
      case 'stopped':
        return Colors.redAccent;
      default:
        return HudColors.green;
    }
  }

  @override
  Widget build(BuildContext context) {
    final sColor = _statusColor();
    final pendingConfirm = steps.where((s) => s.requiresConfirmation).toList();

    return Container(
      margin: const EdgeInsets.fromLTRB(16, 8, 16, 4),
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: const Color(0xFF141828).withValues(alpha: 0.96),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: sColor.withValues(alpha: 0.45)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        mainAxisSize: MainAxisSize.min,
        children: [
          Row(
            children: [
              Container(
                width: 9,
                height: 9,
                decoration: BoxDecoration(color: sColor, shape: BoxShape.circle),
              ),
              const SizedBox(width: 8),
              Text(
                'Screen Agent • $status',
                style: TextStyle(color: sColor, fontSize: 12.2, fontWeight: FontWeight.w700),
              ),
              const SizedBox(width: 8),
              if (screenWatchEnabled)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                  decoration: BoxDecoration(
                    color: HudColors.teal.withValues(alpha: 0.14),
                    borderRadius: BorderRadius.circular(6),
                  ),
                  child: const Text('Watching', style: TextStyle(color: HudColors.teal, fontSize: 10.5)),
                ),
              const SizedBox(width: 10),
              // Compact mode pills
              for (final m in ComputerUseModeUi.values) ...[
                InkWell(
                  onTap: () => onModeChanged(m),
                  borderRadius: BorderRadius.circular(8),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                    decoration: BoxDecoration(
                      color: mode == m ? m.color.withValues(alpha: 0.22) : Colors.transparent,
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(
                        color: mode == m ? m.color.withValues(alpha: 0.8) : Colors.white.withValues(alpha: 0.08),
                      ),
                    ),
                    child: Text(
                      m.label,
                      style: TextStyle(
                        color: mode == m ? m.color : Colors.grey.shade400,
                        fontSize: 11,
                        fontWeight: mode == m ? FontWeight.w700 : FontWeight.w500,
                      ),
                    ),
                  ),
                ),
                const SizedBox(width: 4),
              ],
              const Spacer(),
              Text('Ctrl+Space', style: TextStyle(color: Colors.grey.shade500, fontSize: 10.5)),
              const SizedBox(width: 10),
              FilledButton.icon(
                onPressed: onStopPanic,
                style: FilledButton.styleFrom(
                  visualDensity: VisualDensity.compact,
                  backgroundColor: Colors.redAccent,
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                ),
                icon: const Icon(Icons.stop_rounded, size: 15),
                label: const Text('Stop (Esc ×2)', style: TextStyle(fontSize: 11, fontWeight: FontWeight.w700)),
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
                      style: TextStyle(color: mode.color, fontSize: 11.8, fontWeight: FontWeight.w600),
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
                  color: Colors.amber.withValues(alpha: 0.14),
                  borderRadius: BorderRadius.circular(8),
                  border: Border.all(color: Colors.amberAccent.withValues(alpha: 0.5)),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.shield_outlined, size: 16, color: Colors.amberAccent),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        step.label,
                        style: const TextStyle(color: Colors.white, fontSize: 12),
                      ),
                    ),
                    TextButton(
                      onPressed: () => onDenyStep?.call(step),
                      child: const Text('Deny', style: TextStyle(color: Colors.redAccent, fontSize: 11.5)),
                    ),
                    FilledButton(
                      onPressed: () => onConfirmStep?.call(step),
                      style: FilledButton.styleFrom(
                        visualDensity: VisualDensity.compact,
                        backgroundColor: Colors.amberAccent,
                        foregroundColor: Colors.black,
                      ),
                      child: const Text('Allow', style: TextStyle(fontSize: 11.5, fontWeight: FontWeight.w700)),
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
              style: TextStyle(color: Colors.grey.shade300, fontSize: 11.5),
            ),
          ],
        ],
      ),
    );
  }
}
