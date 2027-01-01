import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

class AppPage {
  final int tab;
  final IconData icon;
  final String label;

  const AppPage(this.tab, this.icon, this.label);
}

/// Every page of the app in the order of the menu. A group without a name stands on its own.
const appPageGroups = <(String, List<AppPage>)>[
  ('', [AppPage(0, Icons.home_outlined, 'Home'), AppPage(1, Icons.chat_bubble_outline_rounded, 'Chat')]),
  (
    'My things',
    [
      AppPage(9, Icons.check_circle_outline_rounded, 'Tasks'),
      AppPage(12, Icons.calendar_month_outlined, 'Calendar'),
      AppPage(10, Icons.sticky_note_2_outlined, 'Notes'),
      AppPage(11, Icons.movie_outlined, 'Entertainment'),
      AppPage(3, Icons.psychology_outlined, 'Memory'),
    ],
  ),
  (
    'Assistant',
    [
      AppPage(2, Icons.groups_2_outlined, 'Agents'),
      AppPage(8, Icons.auto_awesome_outlined, 'Skills'),
      AppPage(5, Icons.bolt_outlined, 'Tools'),
    ],
  ),
  (
    'This PC',
    [
      AppPage(7, Icons.folder_outlined, 'Files'),
      AppPage(4, Icons.monitor_heart_outlined, 'System'),
      AppPage(6, Icons.settings_outlined, 'Settings'),
    ],
  ),
];

/// The menu with every page. A small window gets a narrow strip with the names under the icons.
class AppSidebar extends StatelessWidget {
  static const width = 208.0;
  static const compactWidth = 76.0;

  final String title;
  final int selectedTab;
  final ValueChanged<int> onSelectTab;
  final bool compact;

  /// Number shown next to a page, by tab.
  final Map<int, int> badges;

  const AppSidebar({
    super.key,
    required this.title,
    required this.selectedTab,
    required this.onSelectTab,
    this.compact = false,
    this.badges = const {},
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      width: compact ? compactWidth : width,
      decoration: const BoxDecoration(
        color: HudColors.bar,
        border: Border(right: BorderSide(color: HudColors.lineSoft)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          SizedBox(
            height: 56,
            child: Padding(
              padding: EdgeInsets.symmetric(horizontal: compact ? 0 : 20),
              child: Row(
                mainAxisAlignment: compact ? MainAxisAlignment.center : MainAxisAlignment.start,
                children: [
                  const Icon(Icons.blur_on_rounded, color: HudColors.teal, size: 24),
                  if (!compact) ...[
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        title,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: const TextStyle(color: HudColors.text, fontSize: 16, fontWeight: FontWeight.w600),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
          Expanded(
            child: ListView(
              padding: EdgeInsets.fromLTRB(compact ? 6 : 10, 4, compact ? 6 : 10, 12),
              children: [
                for (final (name, pages) in appPageGroups) ...[
                  if (name.isNotEmpty)
                    compact
                        ? const Padding(padding: EdgeInsets.symmetric(horizontal: 14, vertical: 3), child: Divider())
                        : Padding(padding: const EdgeInsets.fromLTRB(12, 12, 12, 4), child: Text(name, style: HudText.dim)),
                  for (final page in pages)
                    _PageButton(
                      page: page,
                      compact: compact,
                      selected: page.tab == selectedTab,
                      badge: badges[page.tab] ?? 0,
                      onTap: () => onSelectTab(page.tab),
                    ),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _PageButton extends StatelessWidget {
  final AppPage page;
  final bool compact;
  final bool selected;
  final int badge;
  final VoidCallback onTap;

  const _PageButton({
    required this.page,
    required this.compact,
    required this.selected,
    required this.badge,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    final icon = Icon(page.icon, size: 20, color: selected ? HudColors.teal : HudColors.textDim);
    final name = Text(
      page.label,
      maxLines: 1,
      overflow: TextOverflow.ellipsis,
      style: TextStyle(
        color: selected ? HudColors.text : HudColors.steel,
        fontSize: compact ? 11 : 13,
        fontWeight: selected ? FontWeight.w600 : FontWeight.w500,
      ),
    );
    return Padding(
      padding: const EdgeInsets.only(bottom: 2),
      child: Semantics(
        button: true,
        selected: selected,
        child: Material(
          color: selected ? HudColors.raised : Colors.transparent,
          borderRadius: HudRadius.medium,
          child: InkWell(
            onTap: onTap,
            borderRadius: HudRadius.medium,
            child: compact
                ? Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4),
                    child: Column(
                      children: [
                        Badge(isLabelVisible: badge > 0, label: Text('$badge'), child: icon),
                        const SizedBox(height: 2),
                        name,
                      ],
                    ),
                  )
                : Padding(
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                    child: Row(
                      children: [
                        icon,
                        const SizedBox(width: 12),
                        Expanded(child: name),
                        if (badge > 0) Text('$badge', style: HudText.number(color: HudColors.amber)),
                      ],
                    ),
                  ),
          ),
        ),
      ),
    );
  }
}
