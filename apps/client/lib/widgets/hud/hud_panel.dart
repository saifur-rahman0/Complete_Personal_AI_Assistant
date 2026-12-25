import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

/// Surface that holds one area of the window.
class HudPanel extends StatelessWidget {
  final Widget child;
  final Color? border;

  const HudPanel({super.key, required this.child, this.border});

  @override
  Widget build(BuildContext context) {
    return Material(
      color: HudColors.panel,
      clipBehavior: Clip.antiAlias,
      shape: RoundedRectangleBorder(
        borderRadius: HudRadius.large,
        side: BorderSide(color: border ?? HudColors.lineSoft),
      ),
      child: child,
    );
  }
}

/// One item or group inside a page. It lights up under the pointer when it can be pressed.
class HudCard extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final EdgeInsetsGeometry margin;
  final VoidCallback? onTap;
  final Color? border;

  const HudCard({
    super.key,
    required this.child,
    this.padding = const EdgeInsets.all(14),
    this.margin = EdgeInsets.zero,
    this.onTap,
    this.border,
  });

  @override
  Widget build(BuildContext context) {
    final content = Padding(padding: padding, child: child);
    return Padding(
      padding: margin,
      child: Material(
        color: const Color(0xFF111C23),
        clipBehavior: Clip.antiAlias,
        shape: RoundedRectangleBorder(
          borderRadius: HudRadius.large,
          side: BorderSide(color: border ?? HudColors.lineSoft),
        ),
        child: onTap == null ? content : InkWell(onTap: onTap, child: content),
      ),
    );
  }
}

/// Title of a group, with an optional explanation below and controls on the right.
class HudHeading extends StatelessWidget {
  final String title;
  final String? detail;
  final List<Widget> actions;

  const HudHeading({super.key, required this.title, this.detail, this.actions = const []});

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Expanded(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Semantics(
                header: true,
                child: Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.section),
              ),
              if (detail != null) Text(detail!, style: HudText.dim),
            ],
          ),
        ),
        ...actions,
      ],
    );
  }
}

/// Small coloured word that says how something stands.
class HudBadge extends StatelessWidget {
  final String label;
  final Color color;

  const HudBadge(this.label, {super.key, this.color = HudColors.steel});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
      decoration: BoxDecoration(color: color.withValues(alpha: 0.13), borderRadius: HudRadius.pill),
      child: Text(
        label,
        maxLines: 1,
        overflow: TextOverflow.ellipsis,
        style: TextStyle(color: color, fontSize: 12, fontWeight: FontWeight.w600, height: 1.4),
      ),
    );
  }
}

/// Shown where a list would be: says that there is nothing, and what to do about it.
class HudEmpty extends StatelessWidget {
  final IconData icon;
  final String message;

  const HudEmpty({super.key, this.icon = Icons.inbox_outlined, required this.message});

  @override
  Widget build(BuildContext context) {
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(20),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(icon, size: 28, color: HudColors.textDim),
            const SizedBox(height: 10),
            ConstrainedBox(
              constraints: const BoxConstraints(maxWidth: 360),
              child: Text(message, textAlign: TextAlign.center, style: HudText.body.copyWith(color: HudColors.textDim)),
            ),
          ],
        ),
      ),
    );
  }
}

/// Small tab used in panel headers.
class HudTab extends StatelessWidget {
  final String label;
  final bool selected;
  final VoidCallback onTap;
  final int badge;

  const HudTab({super.key, required this.label, required this.selected, required this.onTap, this.badge = 0});

  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      selected: selected,
      child: Material(
        color: selected ? HudColors.raised : Colors.transparent,
        borderRadius: HudRadius.medium,
        child: InkWell(
          onTap: onTap,
          borderRadius: HudRadius.medium,
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 7),
            child: Row(
              mainAxisSize: MainAxisSize.min,
              children: [
                Text(label, style: selected ? HudText.strong : HudText.strong.copyWith(color: HudColors.textDim)),
                if (badge > 0) ...[
                  const SizedBox(width: 6),
                  Text('$badge', style: HudText.number(color: HudColors.tealSoft)),
                ],
              ],
            ),
          ),
        ),
      ),
    );
  }
}

class HudIconButton extends StatelessWidget {
  final IconData icon;
  final String tooltip;
  final VoidCallback? onTap;
  final Color color;

  const HudIconButton({
    super.key,
    required this.icon,
    required this.tooltip,
    required this.onTap,
    this.color = HudColors.textDim,
  });

  @override
  Widget build(BuildContext context) {
    return IconButton(
      tooltip: tooltip,
      onPressed: onTap,
      icon: Icon(icon, size: 18, color: onTap == null ? color.withValues(alpha: 0.4) : color),
      padding: EdgeInsets.zero,
      constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
      style: IconButton.styleFrom(
        tapTargetSize: MaterialTapTargetSize.shrinkWrap,
        shape: const RoundedRectangleBorder(borderRadius: HudRadius.medium),
      ),
    );
  }
}

/// A few numbers side by side, each with its name below.
class HudStats extends StatelessWidget {
  final List<(String, String)> items;

  const HudStats(this.items, {super.key});

  @override
  Widget build(BuildContext context) {
    return Wrap(
      spacing: 32,
      runSpacing: 12,
      children: [
        for (final (name, value) in items)
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(value, style: HudText.number(size: 16, weight: FontWeight.w600)),
              Text(name, style: HudText.dim),
            ],
          ),
      ],
    );
  }
}

/// Cards of the same width in as many columns as fit, so no gap is left on the right.
class HudGrid extends StatelessWidget {
  final double minWidth;
  final List<Widget> children;

  const HudGrid({super.key, required this.minWidth, required this.children});

  @override
  Widget build(BuildContext context) {
    const gap = 10.0;
    return LayoutBuilder(
      builder: (context, box) {
        final columns = ((box.maxWidth + gap) / (minWidth + gap)).floor().clamp(1, 6);
        final width = (box.maxWidth - gap * (columns - 1)) / columns;
        return Wrap(
          spacing: gap,
          runSpacing: gap,
          children: [for (final child in children) SizedBox(width: width, child: child)],
        );
      },
    );
  }
}
