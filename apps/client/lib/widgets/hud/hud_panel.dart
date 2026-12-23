import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

/// Outline with cut corners, shared by the panels and the navigation nodes.
Path chamferedPath(Rect r, {double topLeft = 0, double topRight = 0, double bottomRight = 0, double bottomLeft = 0}) {
  return Path()
    ..moveTo(r.left + topLeft, r.top)
    ..lineTo(r.right - topRight, r.top)
    ..lineTo(r.right, r.top + topRight)
    ..lineTo(r.right, r.bottom - bottomRight)
    ..lineTo(r.right - bottomRight, r.bottom)
    ..lineTo(r.left + bottomLeft, r.bottom)
    ..lineTo(r.left, r.bottom - bottomLeft)
    ..lineTo(r.left, r.top + topLeft)
    ..close();
}

/// Dark glass panel with cut corners and a glowing edge.
class HudPanel extends StatelessWidget {
  final Widget child;
  final EdgeInsetsGeometry padding;
  final double cut;
  final Color accent;
  final double glow;

  const HudPanel({
    super.key,
    required this.child,
    this.padding = EdgeInsets.zero,
    this.cut = 14,
    this.accent = HudColors.teal,
    this.glow = 0.35,
  });

  @override
  Widget build(BuildContext context) {
    return CustomPaint(
      painter: _HudPanelPainter(cut: cut, accent: accent, glow: glow),
      child: ClipPath(
        clipper: _ChamferClipper(cut),
        child: Material(type: MaterialType.transparency, child: Padding(padding: padding, child: child)),
      ),
    );
  }
}

class _ChamferClipper extends CustomClipper<Path> {
  final double cut;

  const _ChamferClipper(this.cut);

  @override
  Path getClip(Size size) => chamferedPath(Offset.zero & size, topLeft: cut, topRight: cut, bottomRight: cut, bottomLeft: cut);

  @override
  bool shouldReclip(covariant _ChamferClipper oldClipper) => oldClipper.cut != cut;
}

class _HudPanelPainter extends CustomPainter {
  final double cut;
  final Color accent;
  final double glow;

  const _HudPanelPainter({required this.cut, required this.accent, required this.glow});

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final outline = chamferedPath(rect.deflate(0.5), topLeft: cut, topRight: cut, bottomRight: cut, bottomLeft: cut);
    canvas.drawPath(
      outline,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Color(0xFF0C1E29), Color(0xFF071119)],
        ).createShader(rect),
    );
    canvas.drawPath(
      outline,
      Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1
        ..color = accent.withValues(alpha: glow * 0.7),
    );

    // Bright cut corners and a short bar on the top edge.
    final bright = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.6
      ..color = accent.withValues(alpha: (glow * 2).clamp(0.0, 1.0));
    final arm = cut + 12;
    canvas.drawPath(
      Path()
        ..moveTo(0.5, arm)
        ..lineTo(0.5, cut)
        ..lineTo(cut, 0.5)
        ..lineTo(arm + 22, 0.5)
        ..moveTo(size.width - 0.5, size.height - arm)
        ..lineTo(size.width - 0.5, size.height - cut)
        ..lineTo(size.width - cut, size.height - 0.5)
        ..lineTo(size.width - arm - 22, size.height - 0.5),
      bright,
    );
  }

  @override
  bool shouldRepaint(covariant _HudPanelPainter old) => old.cut != cut || old.accent != accent || old.glow != glow;
}

/// Panel heading: a small light, a title in capitals and optional controls on the right.
class HudHeading extends StatelessWidget {
  final String title;
  final String? status;
  final Color color;
  final List<Widget> actions;

  const HudHeading({super.key, required this.title, this.status, this.color = HudColors.teal, this.actions = const []});

  @override
  Widget build(BuildContext context) {
    return Row(
      children: [
        Container(width: 5, height: 5, color: color),
        const SizedBox(width: 8),
        Expanded(
          child: Text.rich(
            TextSpan(
              text: title,
              style: HudText.label(),
              children: [
                if (status != null)
                  TextSpan(
                    text: '  $status',
                    style: HudText.label(color: HudColors.textDim, size: 10, spacing: 0.6, weight: FontWeight.w500),
                  ),
              ],
            ),
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
          ),
        ),
        ...actions,
      ],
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
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(4),
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
          decoration: BoxDecoration(
            color: selected ? HudColors.teal.withValues(alpha: 0.16) : Colors.transparent,
            borderRadius: BorderRadius.circular(4),
            border: Border.all(color: selected ? HudColors.line : Colors.transparent),
          ),
          child: Row(
            mainAxisSize: MainAxisSize.min,
            children: [
              Text(
                label,
                style: HudText.label(color: selected ? HudColors.tealSoft : HudColors.textDim, size: 10.5, spacing: 1.2),
              ),
              if (badge > 0) ...[
                const SizedBox(width: 6),
                Text('$badge', style: HudText.label(color: HudColors.amber, size: 10.5, spacing: 0)),
              ],
            ],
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
      icon: Icon(icon, size: 16, color: color),
      padding: EdgeInsets.zero,
      constraints: const BoxConstraints(minWidth: 28, minHeight: 28),
      style: IconButton.styleFrom(tapTargetSize: MaterialTapTargetSize.shrinkWrap),
    );
  }
}
