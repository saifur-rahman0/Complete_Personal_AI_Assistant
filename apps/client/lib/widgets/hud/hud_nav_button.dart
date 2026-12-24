import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

/// One entry in the side list of a page, such as a section of tasks or a notebook.
class HudNavButton extends StatelessWidget {
  final IconData icon;
  final String label;
  final int count;
  final bool selected;
  final bool compact;
  final VoidCallback onTap;
  final VoidCallback? onSecondaryTap;

  const HudNavButton({
    super.key,
    required this.icon,
    required this.label,
    required this.count,
    required this.selected,
    required this.compact,
    required this.onTap,
    this.onSecondaryTap,
  });

  @override
  Widget build(BuildContext context) {
    final color = selected ? HudColors.tealSoft : HudColors.text;
    final name = Text(label, maxLines: 1, overflow: TextOverflow.ellipsis, style: TextStyle(color: color, fontSize: 13));
    return Semantics(
      button: true,
      selected: selected,
      child: InkWell(
        onTap: onTap,
        onSecondaryTap: onSecondaryTap,
        borderRadius: BorderRadius.circular(5),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 9),
          decoration: BoxDecoration(
            color: selected ? HudColors.teal.withValues(alpha: 0.14) : null,
            borderRadius: BorderRadius.circular(5),
          ),
          child: Row(
            mainAxisSize: compact ? MainAxisSize.min : MainAxisSize.max,
            children: [
              Icon(icon, size: 16, color: selected ? HudColors.teal : HudColors.textDim),
              const SizedBox(width: 9),
              if (compact) name else Expanded(child: name),
              if (count > 0) ...[
                const SizedBox(width: 6),
                Text('$count', style: const TextStyle(color: HudColors.textDim, fontSize: 12)),
              ],
            ],
          ),
        ),
      ),
    );
  }
}
