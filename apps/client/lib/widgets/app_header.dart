import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/screen_companion_overlay.dart';

/// A switch in the header. It is lit while the thing is on, so its state never depends on colour alone.
class HeaderSwitch {
  final IconData icon;
  final String label;
  final String tooltip;
  final bool isOn;
  final VoidCallback onTap;

  const HeaderSwitch({
    required this.icon,
    required this.label,
    required this.tooltip,
    required this.isOn,
    required this.onTap,
  });
}

/// Name of the page on the left; connection, screen control and switches on the right.
class AppHeader extends StatelessWidget {
  final String title;
  final bool isOnline;
  final bool isPaired;
  final VoidCallback onOpenSync;
  final ComputerUseModeUi screenMode;
  final ValueChanged<ComputerUseModeUi> onScreenMode;
  final List<HeaderSwitch> switches;

  const AppHeader({
    super.key,
    required this.title,
    required this.isOnline,
    required this.isPaired,
    required this.onOpenSync,
    required this.screenMode,
    required this.onScreenMode,
    required this.switches,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      height: 56,
      padding: const EdgeInsets.only(left: 18, right: 12),
      child: LayoutBuilder(
        builder: (context, box) {
          final showLabels = box.maxWidth > 1000;
          return Row(
            children: [
              Expanded(
                child: Semantics(
                  header: true,
                  child: Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.page),
                ),
              ),
              for (final s in switches)
                _HeaderButton(
                  icon: s.icon,
                  label: showLabels ? s.label : null,
                  tooltip: s.tooltip,
                  isOn: s.isOn,
                  onTap: s.onTap,
                ),
              ScreenModeMenu(mode: screenMode, showLabel: showLabels, onSelected: onScreenMode),
              const SizedBox(width: 6),
              ConnectionButton(isOnline: isOnline, isPaired: isPaired, onTap: onOpenSync),
            ],
          );
        },
      ),
    );
  }
}

class ConnectionButton extends StatelessWidget {
  final bool isOnline;
  final bool isPaired;
  final VoidCallback onTap;

  const ConnectionButton({super.key, required this.isOnline, required this.isPaired, required this.onTap});

  @override
  Widget build(BuildContext context) {
    return Tooltip(
      message: 'Connection and device sync',
      child: OutlinedButton.icon(
        onPressed: onTap,
        style: OutlinedButton.styleFrom(
          minimumSize: const Size(0, 34),
          padding: const EdgeInsets.symmetric(horizontal: 12),
          tapTargetSize: MaterialTapTargetSize.shrinkWrap,
        ),
        icon: Icon(
          isOnline ? Icons.circle : Icons.cloud_off_rounded,
          size: isOnline ? 9 : 16,
          color: isOnline ? HudColors.green : HudColors.red,
        ),
        label: Text(isOnline ? (isPaired ? 'Synced' : 'Online') : 'Offline'),
      ),
    );
  }
}

/// How far the assistant may go on the screen. Each step is explained, because "Control" lets it click and type.
class ScreenModeMenu extends StatelessWidget {
  final ComputerUseModeUi mode;
  final bool showLabel;
  final ValueChanged<ComputerUseModeUi> onSelected;

  const ScreenModeMenu({super.key, required this.mode, required this.onSelected, this.showLabel = true});

  @override
  Widget build(BuildContext context) {
    return PopupMenuButton<ComputerUseModeUi>(
      tooltip: 'Screen control: ${mode.label}',
      position: PopupMenuPosition.under,
      constraints: const BoxConstraints(maxWidth: 340),
      onSelected: onSelected,
      itemBuilder: (_) => [
        for (final option in ComputerUseModeUi.values)
          PopupMenuItem(
            value: option,
            child: Padding(
              padding: const EdgeInsets.symmetric(vertical: 8),
              child: Row(
                children: [
                  Icon(option.icon, size: 20, color: option == mode ? HudColors.teal : HudColors.textDim),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [Text(option.label, style: HudText.strong), Text(option.meaning, style: HudText.dim)],
                    ),
                  ),
                  if (option == mode) const Icon(Icons.check_rounded, size: 18, color: HudColors.teal),
                ],
              ),
            ),
          ),
      ],
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 8),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(mode.icon, size: 18, color: mode.color),
            if (showLabel) ...[const SizedBox(width: 6), Text(mode.label, style: HudText.strong)],
            const Icon(Icons.arrow_drop_down_rounded, size: 18, color: HudColors.textDim),
          ],
        ),
      ),
    );
  }
}

class _HeaderButton extends StatelessWidget {
  final IconData icon;
  final String? label;
  final String tooltip;
  final bool isOn;
  final VoidCallback onTap;

  const _HeaderButton({
    required this.icon,
    required this.label,
    required this.tooltip,
    required this.isOn,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final color = isOn ? HudColors.tealSoft : HudColors.textDim;
    return Padding(
      padding: const EdgeInsets.only(right: 4),
      child: Tooltip(
        message: tooltip,
        child: Semantics(
          toggled: isOn,
          child: Material(
            color: isOn ? HudColors.teal.withValues(alpha: 0.12) : Colors.transparent,
            borderRadius: HudRadius.medium,
            child: InkWell(
              onTap: onTap,
              borderRadius: HudRadius.medium,
              child: Padding(
                padding: const EdgeInsets.all(8),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(icon, size: 18, color: color),
                    if (label != null) ...[const SizedBox(width: 6), Text(label!, style: HudText.strong.copyWith(color: color))],
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    );
  }
}
