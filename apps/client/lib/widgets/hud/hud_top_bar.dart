import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

class HudDestination {
  final int tab;
  final String label;
  final int badge;

  const HudDestination(this.tab, this.label, {this.badge = 0});
}

class HudStatus {
  final IconData icon;
  final String label;
  final String tooltip;
  final Color color;
  final VoidCallback onTap;

  const HudStatus({
    required this.icon,
    required this.label,
    required this.tooltip,
    required this.color,
    required this.onTap,
  });
}

/// Pages on the left, live switches on the right.
class HudTopBar extends StatelessWidget {
  final String title;
  final String clock;
  final int selectedTab;
  final List<HudDestination> destinations;
  final List<HudStatus> statuses;
  final ValueChanged<int> onSelectTab;

  const HudTopBar({
    super.key,
    required this.title,
    required this.clock,
    required this.selectedTab,
    required this.destinations,
    required this.statuses,
    required this.onSelectTab,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      height: 46,
      padding: const EdgeInsets.symmetric(horizontal: 14),
      color: HudColors.bar,
      child: LayoutBuilder(
        builder: (context, box) {
          final showLabels = box.maxWidth > 1240;
          return Row(
            children: [
              const Icon(Icons.blur_on_rounded, color: HudColors.teal, size: 20),
              const SizedBox(width: 8),
              Text(title.toUpperCase(), style: HudText.label(color: HudColors.text, size: 13, spacing: 2.4)),
              const SizedBox(width: 14),
              Expanded(
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      for (final d in destinations)
                        HudTab(
                          label: d.label,
                          badge: d.badge,
                          selected: d.tab == selectedTab,
                          onTap: () => onSelectTab(d.tab),
                        ),
                    ],
                  ),
                ),
              ),
              for (final s in statuses)
                Tooltip(
                  message: s.tooltip,
                  child: InkWell(
                    onTap: s.onTap,
                    borderRadius: BorderRadius.circular(4),
                    child: Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 7),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(s.icon, size: 15, color: s.color),
                          if (showLabels) ...[
                            const SizedBox(width: 6),
                            Text(s.label, style: const TextStyle(color: HudColors.text, fontSize: 12)),
                          ],
                        ],
                      ),
                    ),
                  ),
                ),
              const SizedBox(width: 8),
              Text(clock, style: HudText.label(color: HudColors.textDim, size: 11, spacing: 0.4)),
            ],
          );
        },
      ),
    );
  }
}
