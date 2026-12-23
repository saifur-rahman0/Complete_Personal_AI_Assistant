import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

class SidebarNavItem {
  final int index;
  final IconData icon;
  final String label;
  final int badgeCount;

  const SidebarNavItem({
    required this.index,
    required this.icon,
    required this.label,
    this.badgeCount = 0,
  });
}

class AppSidebar extends StatelessWidget {
  final int selectedIndex;
  final ValueChanged<int> onSelectTab;
  final bool isBackendOnline;
  final bool isPaired;
  final bool isQuietMode;
  final bool isSleepMode;
  final VoidCallback onToggleQuiet;
  final VoidCallback onToggleSleep;
  final VoidCallback onOpenSync;
  final int pendingApprovalsCount;
  final int activeTasksCount;

  const AppSidebar({
    super.key,
    required this.selectedIndex,
    required this.onSelectTab,
    required this.isBackendOnline,
    required this.isPaired,
    required this.isQuietMode,
    required this.isSleepMode,
    required this.onToggleQuiet,
    required this.onToggleSleep,
    required this.onOpenSync,
    this.pendingApprovalsCount = 0,
    this.activeTasksCount = 0,
  });

  @override
  Widget build(BuildContext context) {
    final items = [
      const SidebarNavItem(index: 0, icon: Icons.home_rounded, label: 'Home'),
      const SidebarNavItem(index: 1, icon: Icons.chat_bubble_outline_rounded, label: 'Chat & Voice'),
      const SidebarNavItem(index: 9, icon: Icons.checklist_rounded, label: 'Tasks & Reminders'),
      SidebarNavItem(
        index: 2,
        icon: Icons.folder_copy_outlined,
        label: 'Agents',
        badgeCount: pendingApprovalsCount > 0 ? pendingApprovalsCount : activeTasksCount,
      ),
      const SidebarNavItem(index: 3, icon: Icons.psychology_outlined, label: 'Memory & Knowledge'),
      const SidebarNavItem(index: 7, icon: Icons.manage_search_rounded, label: 'File Index'),
      const SidebarNavItem(index: 4, icon: Icons.hub_outlined, label: 'System Integration'),
      const SidebarNavItem(index: 5, icon: Icons.auto_awesome_mosaic_outlined, label: 'Market & Tools'),
      const SidebarNavItem(index: 8, icon: Icons.extension_outlined, label: 'Skills & Undo'),
      const SidebarNavItem(index: 6, icon: Icons.settings_outlined, label: 'Settings'),
    ];

    return Container(
      width: 235,
      decoration: BoxDecoration(
        color: HudColors.bar,
        border: Border(right: BorderSide(color: Colors.white.withValues(alpha: 0.07))),
      ),
      child: Column(
        children: [
          // Brand Header
          Padding(
            padding: const EdgeInsets.fromLTRB(18, 20, 16, 18),
            child: Row(
              children: [
                Container(
                  width: 34,
                  height: 34,
                  decoration: BoxDecoration(
                    shape: BoxShape.circle,
                    gradient: const LinearGradient(
                      colors: [HudColors.teal, HudColors.tealDeep, HudColors.sky],
                      begin: Alignment.topLeft,
                      end: Alignment.bottomRight,
                    ),
                    boxShadow: [
                      BoxShadow(
                        color: HudColors.tealDeep.withValues(alpha: 0.45),
                        blurRadius: 12,
                      ),
                    ],
                  ),
                  child: const Icon(Icons.blur_on_rounded, color: Colors.white, size: 20),
                ),
                const SizedBox(width: 11),
                Expanded(
                  child: ShaderMask(
                    shaderCallback: (bounds) => const LinearGradient(
                      colors: [HudColors.tealSoft, HudColors.tealSoft],
                    ).createShader(bounds),
                    child: const Text(
                      'Jarvis AI',
                      overflow: TextOverflow.ellipsis,
                      style: TextStyle(
                        fontSize: 19,
                        fontWeight: FontWeight.w700,
                        color: Colors.white,
                        letterSpacing: 0.3,
                      ),
                    ),
                  ),
                ),
              ],
            ),
          ),

          // Navigation Menu
          Expanded(
            child: ListView.builder(
              padding: const EdgeInsets.symmetric(horizontal: 10),
              itemCount: items.length,
              itemBuilder: (context, idx) {
                final item = items[idx];
                final isSelected = selectedIndex == item.index;
                return Padding(
                  padding: const EdgeInsets.symmetric(vertical: 2),
                  child: Material(
                    color: Colors.transparent,
                    child: InkWell(
                      borderRadius: BorderRadius.circular(11),
                      onTap: () => onSelectTab(item.index),
                      child: AnimatedContainer(
                        duration: const Duration(milliseconds: 160),
                        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                        decoration: BoxDecoration(
                          color: isSelected
                              ? HudColors.tealDeep.withValues(alpha: 0.16)
                              : Colors.transparent,
                          borderRadius: BorderRadius.circular(11),
                          border: Border.all(
                            color: isSelected
                                ? HudColors.tealDeep.withValues(alpha: 0.45)
                                : Colors.transparent,
                          ),
                        ),
                        child: Row(
                          children: [
                            Icon(
                              item.icon,
                              size: 18,
                              color: isSelected ? HudColors.tealSoft : Colors.grey.shade400,
                            ),
                            const SizedBox(width: 11),
                            Expanded(
                              child: Text(
                                item.label,
                                style: TextStyle(
                                  color: isSelected ? Colors.white : Colors.grey.shade300,
                                  fontSize: 13,
                                  fontWeight: isSelected ? FontWeight.w600 : FontWeight.w400,
                                ),
                                overflow: TextOverflow.ellipsis,
                              ),
                            ),
                            if (item.badgeCount > 0)
                              Container(
                                padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                                decoration: BoxDecoration(
                                  color: pendingApprovalsCount > 0 && item.index == 2
                                      ? Colors.amber.withValues(alpha: 0.22)
                                      : HudColors.teal.withValues(alpha: 0.18),
                                  borderRadius: BorderRadius.circular(10),
                                ),
                                child: Text(
                                  '${item.badgeCount}',
                                  style: TextStyle(
                                    color: pendingApprovalsCount > 0 && item.index == 2
                                        ? Colors.amberAccent
                                        : HudColors.tealSoft,
                                    fontSize: 10,
                                    fontWeight: FontWeight.bold,
                                  ),
                                ),
                              ),
                          ],
                        ),
                      ),
                    ),
                  ),
                );
              },
            ),
          ),

          // Bottom Profile + Quick Toggles
          Container(
            margin: const EdgeInsets.fromLTRB(10, 8, 10, 12),
            padding: const EdgeInsets.all(10),
            decoration: BoxDecoration(
              color: HudColors.panel,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
            ),
            child: Column(
              children: [
                InkWell(
                  onTap: onOpenSync,
                  borderRadius: BorderRadius.circular(10),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: 4, horizontal: 2),
                    child: Row(
                      children: [
                        Stack(
                          children: [
                            CircleAvatar(
                              radius: 15,
                              backgroundColor: HudColors.tealDeep.withValues(alpha: 0.25),
                              child: const Icon(Icons.person_outline, size: 17, color: HudColors.tealSoft),
                            ),
                            Positioned(
                              right: 0,
                              bottom: 0,
                              child: Container(
                                width: 9,
                                height: 9,
                                decoration: BoxDecoration(
                                  shape: BoxShape.circle,
                                  color: isBackendOnline ? Colors.greenAccent : Colors.redAccent,
                                  border: Border.all(color: HudColors.panel, width: 1.5),
                                ),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              const Text(
                                'Workstation User',
                                style: TextStyle(
                                  color: Colors.white,
                                  fontSize: 12,
                                  fontWeight: FontWeight.w600,
                                ),
                                overflow: TextOverflow.ellipsis,
                              ),
                              Text(
                                isBackendOnline
                                    ? (isPaired ? 'Synced & Connected' : 'Gateway Online')
                                    : 'Gateway Offline',
                                style: TextStyle(
                                  color: isBackendOnline ? Colors.tealAccent : Colors.redAccent,
                                  fontSize: 10,
                                ),
                              ),
                            ],
                          ),
                        ),
                        Icon(Icons.chevron_right_rounded, size: 17, color: Colors.grey.shade500),
                      ],
                    ),
                  ),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: _BottomToggleBtn(
                        icon: isQuietMode ? Icons.notifications_off_outlined : Icons.mic_none_rounded,
                        label: isQuietMode ? 'Muted' : 'Quiet',
                        active: isQuietMode,
                        onTap: onToggleQuiet,
                      ),
                    ),
                    const SizedBox(width: 6),
                    Expanded(
                      child: _BottomToggleBtn(
                        icon: Icons.bedtime_outlined,
                        label: isSleepMode ? 'Wake' : 'Sleep',
                        active: isSleepMode,
                        onTap: onToggleSleep,
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _BottomToggleBtn extends StatelessWidget {
  final IconData icon;
  final String label;
  final bool active;
  final VoidCallback onTap;

  const _BottomToggleBtn({
    required this.icon,
    required this.label,
    required this.active,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(8),
      child: Container(
        padding: const EdgeInsets.symmetric(vertical: 6, horizontal: 6),
        decoration: BoxDecoration(
          color: active
              ? HudColors.tealDeep.withValues(alpha: 0.25)
              : Colors.white.withValues(alpha: 0.04),
          borderRadius: BorderRadius.circular(8),
          border: Border.all(
            color: active
                ? HudColors.tealDeep.withValues(alpha: 0.5)
                : Colors.white.withValues(alpha: 0.08),
          ),
        ),
        child: Row(
          mainAxisAlignment: MainAxisAlignment.center,
          children: [
            Icon(icon, size: 13, color: active ? HudColors.tealSoft : Colors.grey.shade400),
            const SizedBox(width: 4),
            Flexible(
              child: Text(
                label,
                style: TextStyle(
                  color: active ? Colors.white : Colors.grey.shade300,
                  fontSize: 11,
                  fontWeight: FontWeight.w500,
                ),
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
      ),
    );
  }
}
