import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:personal_ai_assistant_apps/models/timeline.dart';
import 'package:personal_ai_assistant_apps/services/timeline_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

Color _hex(String hex, {Color fallback = HudColors.teal}) {
  final clean = hex.replaceAll('#', '').trim();
  final v = int.tryParse(clean.length == 6 ? 'FF$clean' : clean, radix: 16);
  return v == null ? fallback : Color(v);
}

const Map<String, String> _trackedKindSingular = {
  'job_application': 'Job',
  'exam': 'Exam',
  'project': 'Project',
  'trip': 'Trip',
  'subscription': 'Subscription',
  'other': 'Item',
};

String _fmtDate(DateTime d) {
  const m = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return '${d.day} ${m[d.month - 1]} ${d.year}';
}

String _fmtShort(DateTime d) {
  const m = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  return '${d.day} ${m[d.month - 1]}';
}

String _fmtTime(DateTime d) {
  final h = d.hour % 12 == 0 ? 12 : d.hour % 12;
  final min = d.minute.toString().padLeft(2, '0');
  return '$h:$min ${d.hour >= 12 ? 'PM' : 'AM'}';
}

String _monthTitle(DateTime d) {
  const m = [
    'January', 'February', 'March', 'April', 'May', 'June',
    'July', 'August', 'September', 'October', 'November', 'December',
  ];
  return '${m[d.month - 1]} ${d.year}';
}

bool _sameDay(DateTime a, DateTime b) => a.year == b.year && a.month == b.month && a.day == b.day;

class TimelineView extends StatefulWidget {
  final TimelineController controller;
  final void Function(String tab, String id)? onOpenSource;

  const TimelineView({
    super.key,
    required this.controller,
    this.onOpenSource,
  });

  @override
  State<TimelineView> createState() => _TimelineViewState();
}

class _TimelineViewState extends State<TimelineView> {
  static const _subTabs = ['Calendar', 'Kanban', 'Gantt', 'Funnel'];
  int _subTab = 0;

  // Search & filter
  final TextEditingController _searchCtrl = TextEditingController();

  // Kanban scrolling & layout
  final ScrollController _kanbanScrollCtrl = ScrollController();
  bool _kanbanGridWrap = false;
  static const double _kanbanColWidth = 248.0;
  static const double _kanbanColGap = 12.0;

  // Gantt controls & scrolling
  final ScrollController _ganttScrollCtrl = ScrollController();
  int _ganttOffsetDays = 0;
  String _ganttStatusFilter = 'all'; // all | active | upcoming | done
  final Set<String> _collapsedGanttItems = {};

  TimelineController get c => widget.controller;

  @override
  void initState() {
    super.initState();
    c.refreshAll();
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    _kanbanScrollCtrl.dispose();
    _ganttScrollCtrl.dispose();
    super.dispose();
  }

  void _scrollHorizontalByWheel(ScrollController ctrl, PointerSignalEvent event) {
    if (event is PointerScrollEvent && ctrl.hasClients) {
      final delta = event.scrollDelta.dx != 0 ? event.scrollDelta.dx : event.scrollDelta.dy;
      final target = (ctrl.offset + delta).clamp(0.0, ctrl.position.maxScrollExtent);
      ctrl.jumpTo(target);
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: c,
      builder: (context, _) {
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _buildHeader(),
            if (c.error != null) _banner(c.error!, HudColors.red, () => c.error = null),
            if (c.notice != null) _banner(c.notice!, HudColors.teal, () => c.notice = null),
            for (final w in c.calendarWarnings)
              _banner(w, HudColors.amber, () => c.calendarWarnings.remove(w)),
            const Divider(),
            Expanded(
              child: c.isLoading && c.items.isEmpty && c.calendarEvents.isEmpty
                  ? const Center(child: CircularProgressIndicator())
                  : switch (_subTab) {
                      0 => _buildUnifiedCalendar(),
                      1 => _buildKanban(),
                      2 => _buildGantt(),
                      _ => _buildFunnel(),
                    },
            ),
          ],
        );
      },
    );
  }

  Widget _banner(String text, Color color, VoidCallback clear) => Container(
        margin: const EdgeInsets.fromLTRB(16, 8, 16, 0),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.12),
          borderRadius: HudRadius.medium,
          border: Border.all(color: color.withValues(alpha: 0.35)),
        ),
        child: Row(
          children: [
            Expanded(child: Text(text, style: HudText.body.copyWith(color: color))),
            HudIconButton(icon: Icons.close_rounded, tooltip: 'Dismiss', color: color, onTap: () => setState(clear)),
          ],
        ),
      );

  Widget _buildHeader() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            runSpacing: 8,
            children: [
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.calendar_month_outlined, color: HudColors.teal, size: 22),
                  const SizedBox(width: 8),
                  const Text('Calendar & Pipeline', style: HudText.page),
                  const SizedBox(width: 10),
                  HudBadge('${c.metrics.totalActive} active', color: HudColors.teal),
                ],
              ),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10),
                    decoration: BoxDecoration(
                      color: HudColors.field,
                      borderRadius: HudRadius.medium,
                      border: Border.all(color: HudColors.line),
                    ),
                    child: DropdownButtonHideUnderline(
                      child: DropdownButton<String>(
                        value: c.selectedKind,
                        isDense: true,
                        dropdownColor: HudColors.raised,
                        items: [
                          for (final e in trackedKindLabels.entries)
                            DropdownMenuItem(value: e.key, child: Text(e.value, style: HudText.body)),
                        ],
                        onChanged: (v) {
                          if (v != null) c.setKind(v);
                        },
                      ),
                    ),
                  ),
                  OutlinedButton.icon(
                    onPressed: _openManagePhasesDialog,
                    icon: const Icon(Icons.view_column_outlined, size: 16),
                    label: const Text('Phases'),
                  ),
                  OutlinedButton.icon(
                    onPressed: _openCalendarSyncDialog,
                    icon: const Icon(Icons.sync_rounded, size: 16),
                    label: const Text('Sync'),
                  ),
                  FilledButton.icon(
                    onPressed: () => _openItemDialog(),
                    icon: const Icon(Icons.add_rounded, size: 17),
                    label: Text('New ${_trackedKindSingular[c.selectedKind] ?? 'Item'}'),
                  ),
                  HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Refresh', onTap: c.refreshAll),
                ],
              ),
            ],
          ),
          const SizedBox(height: 10),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (var i = 0; i < _subTabs.length; i++) ...[
                  HudTab(
                    label: _subTabs[i],
                    selected: _subTab == i,
                    onTap: () => setState(() => _subTab = i),
                  ),
                  const SizedBox(width: 4),
                ],
              ],
            ),
          ),
          const SizedBox(height: 10),
          _buildSearchFilterBar(),
        ],
      ),
    );
  }

  Widget _buildSearchFilterBar() {
    final templates = c.templatesForKind;
    final showItemFilters = _subTab != 0;
    return Wrap(
      spacing: 8,
      runSpacing: 8,
      crossAxisAlignment: WrapCrossAlignment.center,
      children: [
        ConstrainedBox(
          constraints: const BoxConstraints(minWidth: 200, maxWidth: 320),
          child: SizedBox(
            height: 36,
            child: TextField(
              controller: _searchCtrl,
              onChanged: (v) => c.setFilters(query: v),
              style: HudText.body,
              decoration: InputDecoration(
                isDense: true,
                contentPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                prefixIcon: const Icon(Icons.search_rounded, size: 16, color: HudColors.textDim),
                hintText: _subTab == 0 ? 'Search events, movies, jobs...' : 'Search title, org, phase, notes...',
                hintStyle: HudText.dim,
                suffixIcon: c.searchQuery.isEmpty
                    ? null
                    : IconButton(
                        padding: EdgeInsets.zero,
                        icon: const Icon(Icons.close_rounded, size: 15, color: HudColors.textDim),
                        tooltip: 'Clear search',
                        onPressed: () {
                          _searchCtrl.clear();
                          c.setFilters(query: '');
                        },
                      ),
              ),
            ),
          ),
        ),
        if (showItemFilters) ...[
          _filterDropdown(
            value: c.filterStatus,
            hint: 'Status',
            items: trackedStatusLabels,
            onChanged: (v) => c.setFilters(status: v, clearStatus: v == null),
          ),
          _filterDropdown(
            value: templates.any((t) => t.slug == c.filterPhase) ? c.filterPhase : null,
            hint: 'Phase',
            items: {for (final t in templates) t.slug: t.label},
            onChanged: (v) => c.setFilters(phase: v, clearPhase: v == null),
          ),
          _filterDropdown(
            value: c.filterPriority,
            hint: 'Priority',
            items: const {
              'low': 'Low',
              'normal': 'Normal',
              'high': 'High',
              'urgent': 'Urgent',
            },
            onChanged: (v) => c.setFilters(priority: v, clearPriority: v == null),
          ),
        ],
        if (c.hasActiveFilters)
          ActionChip(
            avatar: const Icon(Icons.filter_alt_off_outlined, size: 15, color: HudColors.amber),
            label: const Text('Clear filters'),
            onPressed: () {
              _searchCtrl.clear();
              c.clearFilters();
            },
          ),
      ],
    );
  }

  Widget _filterDropdown({
    required String? value,
    required String hint,
    required Map<String, String> items,
    required ValueChanged<String?> onChanged,
  }) {
    return Container(
      height: 36,
      padding: const EdgeInsets.symmetric(horizontal: 10),
      decoration: BoxDecoration(
        color: value != null ? HudColors.teal.withValues(alpha: 0.14) : HudColors.field,
        borderRadius: HudRadius.medium,
        border: Border.all(color: value != null ? HudColors.teal : HudColors.line),
      ),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<String>(
          value: value,
          isDense: true,
          dropdownColor: HudColors.raised,
          hint: Text(hint, style: HudText.dim),
          items: [
            DropdownMenuItem<String>(value: '', child: Text('All $hint', style: HudText.dim)),
            for (final e in items.entries)
              DropdownMenuItem<String>(value: e.key, child: Text(e.value, style: HudText.body)),
          ],
          onChanged: (v) => onChanged((v == null || v.isEmpty) ? null : v),
        ),
      ),
    );
  }

  // ==================================================================
  // 0. Unified Calendar (Jobs + Movies + Reminders + To-Dos + Queue + Google)
  // ==================================================================

  void _onSelectCalendarDay(DateTime day, {required bool openSheetOnNarrow}) {
    c.selectDay(day);
    if (openSheetOnNarrow) {
      final evs = c.filteredCalendarEvents.where((e) => e.occursOnDate(day)).toList();
      showModalBottomSheet<void>(
        context: context,
        isScrollControlled: true,
        backgroundColor: HudColors.panel,
        shape: const RoundedRectangleBorder(
          borderRadius: BorderRadius.vertical(top: Radius.circular(18)),
        ),
        builder: (ctx) => SafeArea(
          child: ConstrainedBox(
            constraints: BoxConstraints(maxHeight: MediaQuery.of(ctx).size.height * 0.65),
            child: Padding(
              padding: const EdgeInsets.all(16),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  Row(
                    children: [
                      Expanded(child: Text(_fmtDate(day), style: HudText.section)),
                      HudBadge('${evs.length} item(s)', color: HudColors.teal),
                      const SizedBox(width: 6),
                      IconButton(
                        icon: const Icon(Icons.close_rounded, size: 18),
                        onPressed: () => Navigator.pop(ctx),
                      ),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Flexible(
                    child: evs.isEmpty
                        ? const Padding(
                            padding: EdgeInsets.symmetric(vertical: 20),
                            child: Text('Nothing scheduled on this day.', style: HudText.dim),
                          )
                        : ListView(
                            shrinkWrap: true,
                            children: [for (final ev in evs) _calendarEventTile(ev)],
                          ),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(
                        child: OutlinedButton.icon(
                          onPressed: () {
                            Navigator.pop(ctx);
                            _openReminderDialog(initialDate: day);
                          },
                          icon: const Icon(Icons.alarm_add_outlined, size: 16),
                          label: const Text('+ Reminder'),
                        ),
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: FilledButton.icon(
                          onPressed: () {
                            Navigator.pop(ctx);
                            _openItemDialog(initialStartDate: day);
                          },
                          icon: const Icon(Icons.add_rounded, size: 16),
                          label: const Text('+ Add Item'),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ),
        ),
      );
    }
  }

  Widget _buildUnifiedCalendar() {
    final dayEvents = c.filteredCalendarEvents.where((e) => e.occursOnDate(c.selectedDay)).toList();

    return LayoutBuilder(
      builder: (context, constraints) {
        final wideSplit = c.calendarMode == 'month' && constraints.maxWidth >= 820;

        final controls = Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 10,
              runSpacing: 8,
              children: [
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    HudIconButton(icon: Icons.chevron_left_rounded, tooltip: 'Previous month', onTap: () => c.shiftMonth(-1)),
                    Text(_monthTitle(c.focusedMonth), style: HudText.section),
                    HudIconButton(icon: Icons.chevron_right_rounded, tooltip: 'Next month', onTap: () => c.shiftMonth(1)),
                    const SizedBox(width: 6),
                    OutlinedButton(onPressed: c.goToday, child: const Text('Today')),
                  ],
                ),
                Wrap(
                  spacing: 6,
                  children: [
                    for (final mode in const ['month', 'week', 'agenda'])
                      ChoiceChip(
                        label: Text('${mode[0].toUpperCase()}${mode.substring(1)}'),
                        selected: c.calendarMode == mode,
                        onSelected: (_) => setState(() => c.calendarMode = mode),
                      ),
                  ],
                ),
              ],
            ),
            const SizedBox(height: 10),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                for (final e in calendarSourceLabels.entries)
                  FilterChip(
                    avatar: Container(
                      width: 9,
                      height: 9,
                      decoration: BoxDecoration(
                        color: _hex(calendarSourceColors[e.key] ?? '#2DD4BF'),
                        shape: BoxShape.circle,
                      ),
                    ),
                    label: Text('${e.value}${c.calendarCounts[e.key] != null ? ' (${c.calendarCounts[e.key]})' : ''}'),
                    selected: c.enabledSources.contains(e.key),
                    onSelected: (_) => c.toggleSource(e.key),
                  ),
                FilterChip(
                  label: const Text('Completed movies'),
                  selected: c.includeCompletedMovies,
                  onSelected: c.toggleCompletedMovies,
                ),
              ],
            ),
          ],
        );

        final dayPanel = HudCard(
          padding: const EdgeInsets.all(12),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(_fmtDate(c.selectedDay), style: HudText.section),
                        Text('${dayEvents.length} item(s)', style: HudText.dim),
                      ],
                    ),
                  ),
                  HudIconButton(
                    icon: Icons.alarm_add_outlined,
                    tooltip: 'Add reminder on this date',
                    color: HudColors.amber,
                    onTap: () => _openReminderDialog(initialDate: c.selectedDay),
                  ),
                  HudIconButton(
                    icon: Icons.add_rounded,
                    tooltip: 'Add item on this date',
                    color: HudColors.tealSoft,
                    onTap: () => _openItemDialog(initialStartDate: c.selectedDay),
                  ),
                ],
              ),
              const Divider(height: 16),
              if (dayEvents.isEmpty)
                const Padding(
                  padding: EdgeInsets.symmetric(vertical: 16),
                  child: Text('Nothing scheduled on this day.\nClick another date or tap + to add an item.', style: HudText.dim),
                )
              else
                for (final ev in dayEvents) _calendarEventTile(ev),
            ],
          ),
        );

        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            controls,
            const SizedBox(height: 12),
            if (wideSplit)
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Expanded(child: _buildMonthGrid(openSheetOnNarrow: false, cellHeight: 72)),
                  const SizedBox(width: 14),
                  SizedBox(width: 310, child: dayPanel),
                ],
              )
            else ...[
              if (c.calendarMode == 'month') _buildMonthGrid(openSheetOnNarrow: true, cellHeight: 74),
              if (c.calendarMode == 'week') _buildWeekGrid(),
              if (c.calendarMode == 'agenda') _buildAgendaList(),
              if (c.calendarMode != 'agenda') ...[
                const SizedBox(height: 14),
                dayPanel,
              ],
            ],
          ],
        );
      },
    );
  }

  Widget _buildMonthGrid({required bool openSheetOnNarrow, double cellHeight = 72}) {
    final first = c.focusedMonth;
    final startOffset = first.weekday % 7; // Sun = 0 .. Sat = 6
    final gridStart = first.subtract(Duration(days: startOffset));
    final today = DateTime.now();
    const weekdays = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];

    return HudCard(
      padding: const EdgeInsets.all(10),
      child: Column(
        children: [
          Row(
            children: [
              for (final wd in weekdays)
                Expanded(
                  child: Padding(
                    padding: const EdgeInsets.only(bottom: 6),
                    child: Center(child: Text(wd, style: HudText.dim)),
                  ),
                ),
            ],
          ),
          for (var w = 0; w < 6; w++)
            Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (var d = 0; d < 7; d++)
                  Expanded(
                    child: _buildDayCell(
                      gridStart.add(Duration(days: w * 7 + d)),
                      inMonth: gridStart.add(Duration(days: w * 7 + d)).month == first.month,
                      isToday: _sameDay(gridStart.add(Duration(days: w * 7 + d)), today),
                      openSheetOnNarrow: openSheetOnNarrow,
                      cellHeight: cellHeight,
                    ),
                  ),
              ],
            ),
        ],
      ),
    );
  }

  Widget _buildDayCell(
    DateTime day, {
    required bool inMonth,
    required bool isToday,
    required bool openSheetOnNarrow,
    double cellHeight = 72,
  }) {
    final isSelected = _sameDay(day, c.selectedDay);
    final events = c.filteredCalendarEvents.where((e) => e.occursOnDate(day)).toList();

    return InkWell(
      onTap: () => _onSelectCalendarDay(day, openSheetOnNarrow: openSheetOnNarrow),
      borderRadius: HudRadius.small,
      child: Container(
        height: cellHeight,
        margin: const EdgeInsets.all(2),
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(
          color: isSelected
              ? HudColors.teal.withValues(alpha: 0.16)
              : inMonth
                  ? HudColors.field
                  : Colors.transparent,
          borderRadius: HudRadius.small,
          border: Border.all(
            color: isToday
                ? HudColors.teal
                : isSelected
                    ? HudColors.tealSoft
                    : HudColors.lineSoft,
            width: isToday || isSelected ? 1.4 : 0.8,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                Text(
                  '${day.day}',
                  maxLines: 1,
                  style: TextStyle(
                    fontSize: 11,
                    fontWeight: isToday || isSelected ? FontWeight.w700 : FontWeight.w500,
                    color: isToday ? HudColors.tealSoft : (inMonth ? HudColors.text : HudColors.textDim),
                  ),
                ),
                const Spacer(),
                if (events.isNotEmpty)
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 4),
                    decoration: BoxDecoration(
                      color: HudColors.teal.withValues(alpha: 0.18),
                      borderRadius: BorderRadius.circular(8),
                    ),
                    child: Text(
                      '${events.length}',
                      style: const TextStyle(fontSize: 9, color: HudColors.tealSoft, fontWeight: FontWeight.w700),
                    ),
                  ),
              ],
            ),
            const SizedBox(height: 2),
            for (final ev in events.take(2))
              Container(
                width: double.infinity,
                margin: const EdgeInsets.only(bottom: 1.5),
                padding: const EdgeInsets.symmetric(horizontal: 3, vertical: 0.5),
                decoration: BoxDecoration(
                  color: _hex(ev.colorHex).withValues(alpha: ev.isRange ? 0.28 : 0.18),
                  borderRadius: BorderRadius.circular(3),
                ),
                child: Text(
                  ev.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 9.5,
                    height: 1.15,
                    color: _hex(ev.colorHex),
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ),
            if (events.length > 2)
              Text(
                '+${events.length - 2} more',
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 8.5, height: 1.1, color: HudColors.textDim),
              ),
          ],
        ),
      ),
    );
  }

  Widget _buildWeekGrid() {
    final base = c.selectedDay;
    final weekStart = base.subtract(Duration(days: base.weekday % 7));
    const wd = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
    final today = DateTime.now();

    return HudGrid(
      minWidth: 160,
      children: [
        for (var i = 0; i < 7; i++) ...[
          () {
            final day = weekStart.add(Duration(days: i));
            final evs = c.filteredCalendarEvents.where((e) => e.occursOnDate(day)).toList();
            final isToday = _sameDay(day, today);
            return HudCard(
              onTap: () => c.selectDay(day),
              border: isToday ? HudColors.teal : null,
              padding: const EdgeInsets.all(10),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('${wd[i]} ${day.day}', style: isToday ? HudText.strong.copyWith(color: HudColors.tealSoft) : HudText.strong),
                  const SizedBox(height: 6),
                  if (evs.isEmpty)
                    const Text('Free', style: HudText.dim)
                  else
                    for (final ev in evs.take(5))
                      Padding(
                        padding: const EdgeInsets.only(bottom: 4),
                        child: Row(
                          children: [
                            Container(width: 7, height: 7, decoration: BoxDecoration(color: _hex(ev.colorHex), shape: BoxShape.circle)),
                            const SizedBox(width: 5),
                            Expanded(
                              child: Text(ev.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: const TextStyle(fontSize: 12)),
                            ),
                          ],
                        ),
                      ),
                ],
              ),
            );
          }(),
        ],
      ],
    );
  }

  Widget _buildAgendaList() {
    final evs = c.filteredCalendarEvents;
    if (evs.isEmpty) {
      return HudEmpty(
        icon: Icons.event_available_outlined,
        message: c.searchQuery.trim().isNotEmpty
            ? 'No events match "${c.searchQuery.trim()}".'
            : 'No events in this date window across the selected sources.',
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final ev in evs) _calendarEventTile(ev),
      ],
    );
  }

  Future<void> _onTapCalendarEvent(CalendarEventModel ev) async {
    if (ev.source == 'job_phase') {
      final cached = c.items.where((i) => i.id == ev.deepLinkId).firstOrNull;
      final item = cached ?? await c.getItemById(ev.deepLinkId);
      if (item != null && mounted) _openItemDetailDialog(item);
    } else if (ev.source == 'reminder') {
      await _openReminderDialog(reminderId: ev.sourceId);
    } else if (ev.source == 'todo') {
      await _openTodoDialog(ev.sourceId);
    } else if (ev.deepLinkTab.isNotEmpty) {
      widget.onOpenSource?.call(ev.deepLinkTab, ev.deepLinkId);
    }
  }

  Widget _calendarEventTile(CalendarEventModel ev) {
    final col = _hex(ev.colorHex);
    final isInlineEditable = ev.source == 'job_phase' || ev.source == 'reminder' || ev.source == 'todo';
    final rangeStr = ev.endAt != null && !_sameDay(ev.startAt, ev.endAt!)
        ? '${_fmtShort(ev.startAt)} → ${_fmtShort(ev.endAt!)}'
        : (ev.allDay ? _fmtShort(ev.startAt) : '${_fmtShort(ev.startAt)} • ${_fmtTime(ev.startAt)}');
    return HudCard(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      border: ev.isOverdue ? HudColors.red.withValues(alpha: 0.45) : null,
      onTap: () => _onTapCalendarEvent(ev),
      child: Row(
        children: [
          Container(width: 4, height: 34, decoration: BoxDecoration(color: col, borderRadius: BorderRadius.circular(4))),
          const SizedBox(width: 10),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(ev.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong),
                Text(
                  [calendarSourceLabels[ev.source] ?? ev.source, if (ev.subtitle.isNotEmpty) ev.subtitle].join(' • '),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: HudText.dim,
                ),
              ],
            ),
          ),
          const SizedBox(width: 8),
          Column(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Text(rangeStr, style: HudText.dim.copyWith(color: ev.isOverdue ? HudColors.red : HudColors.textDim)),
              if (ev.isOverdue) HudBadge('Overdue', color: HudColors.red),
            ],
          ),
          if (isInlineEditable) ...[
            const SizedBox(width: 4),
            HudIconButton(
              icon: Icons.edit_outlined,
              tooltip: 'Edit',
              onTap: () => _onTapCalendarEvent(ev),
            ),
          ],
        ],
      ),
    );
  }

  // ==================================================================
  // 1. Kanban Pipeline (Scrollable board + Wrap Grid + Phase jump bar)
  // ==================================================================

  void _scrollKanbanToColumn(int index) {
    if (!_kanbanScrollCtrl.hasClients) return;
    final target = (index * (_kanbanColWidth + _kanbanColGap)).clamp(0.0, _kanbanScrollCtrl.position.maxScrollExtent);
    _kanbanScrollCtrl.animateTo(target, duration: const Duration(milliseconds: 240), curve: Curves.easeOut);
  }

  void _scrollKanbanBy(double delta) {
    if (!_kanbanScrollCtrl.hasClients) return;
    final target = (_kanbanScrollCtrl.offset + delta).clamp(0.0, _kanbanScrollCtrl.position.maxScrollExtent);
    _kanbanScrollCtrl.animateTo(target, duration: const Duration(milliseconds: 200), curve: Curves.easeOut);
  }

  Widget _buildKanban() {
    final cols = c.templatesForKind;
    if (cols.isEmpty) {
      return const HudEmpty(message: 'No phases configured for this category yet.');
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 10, 16, 6),
          child: Row(
            children: [
              Expanded(
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      for (var i = 0; i < cols.length; i++) ...[
                        () {
                          final col = cols[i];
                          final cnt = c.filteredItems.where((it) => it.currentPhaseType == col.slug).length;
                          final accent = _hex(col.colorHex);
                          return Padding(
                            padding: const EdgeInsets.only(right: 6),
                            child: ActionChip(
                              avatar: Container(width: 8, height: 8, decoration: BoxDecoration(color: accent, shape: BoxShape.circle)),
                              label: Text('${col.label} ($cnt)'),
                              onPressed: () {
                                if (_kanbanGridWrap) return;
                                _scrollKanbanToColumn(i);
                              },
                            ),
                          );
                        }(),
                      ],
                    ],
                  ),
                ),
              ),
              if (!_kanbanGridWrap) ...[
                HudIconButton(
                  icon: Icons.chevron_left_rounded,
                  tooltip: 'Scroll left',
                  onTap: () => _scrollKanbanBy(-(_kanbanColWidth + _kanbanColGap)),
                ),
                HudIconButton(
                  icon: Icons.chevron_right_rounded,
                  tooltip: 'Scroll right',
                  onTap: () => _scrollKanbanBy(_kanbanColWidth + _kanbanColGap),
                ),
              ],
              const SizedBox(width: 4),
              HudIconButton(
                icon: _kanbanGridWrap ? Icons.view_column_rounded : Icons.grid_view_rounded,
                tooltip: _kanbanGridWrap ? 'Switch to horizontal board' : 'Show all columns in grid',
                color: _kanbanGridWrap ? HudColors.tealSoft : HudColors.steel,
                onTap: () => setState(() => _kanbanGridWrap = !_kanbanGridWrap),
              ),
            ],
          ),
        ),
        Expanded(
          child: _kanbanGridWrap
              ? SingleChildScrollView(
                  padding: const EdgeInsets.fromLTRB(16, 4, 16, 16),
                  child: Wrap(
                    spacing: _kanbanColGap,
                    runSpacing: _kanbanColGap,
                    children: [
                      for (final col in cols) _buildKanbanColumn(col, width: 248, minHeight: 160),
                    ],
                  ),
                )
              : Listener(
                  onPointerSignal: (ev) => _scrollHorizontalByWheel(_kanbanScrollCtrl, ev),
                  child: Scrollbar(
                    controller: _kanbanScrollCtrl,
                    thumbVisibility: true,
                    interactive: true,
                    child: ScrollConfiguration(
                      behavior: ScrollConfiguration.of(context).copyWith(
                        dragDevices: {
                          PointerDeviceKind.touch,
                          PointerDeviceKind.mouse,
                          PointerDeviceKind.trackpad,
                        },
                      ),
                      child: SingleChildScrollView(
                        controller: _kanbanScrollCtrl,
                        scrollDirection: Axis.horizontal,
                        padding: const EdgeInsets.fromLTRB(16, 4, 16, 20),
                        child: Row(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            for (final col in cols) ...[
                              _buildKanbanColumn(col, width: _kanbanColWidth, minHeight: 320),
                              const SizedBox(width: _kanbanColGap),
                            ],
                          ],
                        ),
                      ),
                    ),
                  ),
                ),
        ),
      ],
    );
  }

  Widget _buildKanbanColumn(PhaseTemplateModel col, {double width = 248, double minHeight = 320}) {
    final colItems = c.filteredItems.where((i) => i.currentPhaseType == col.slug).toList();
    final accent = _hex(col.colorHex);
    return DragTarget<TrackedItemModel>(
      onWillAcceptWithDetails: (d) => d.data.currentPhaseType != col.slug,
      onAcceptWithDetails: (d) {
        _openAdvanceDialog(d.data, col.slug, col.label);
      },
      builder: (context, candidates, _) {
        final hovering = candidates.isNotEmpty;
        return Container(
          width: width,
          constraints: BoxConstraints(minHeight: minHeight),
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            color: hovering ? accent.withValues(alpha: 0.12) : HudColors.panel,
            borderRadius: HudRadius.large,
            border: Border.all(color: hovering ? accent : HudColors.lineSoft, width: hovering ? 1.5 : 1),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.stretch,
            children: [
              Row(
                children: [
                  Container(width: 10, height: 10, decoration: BoxDecoration(color: accent, shape: BoxShape.circle)),
                  const SizedBox(width: 8),
                  Expanded(child: Text(col.label, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong)),
                  HudBadge('${colItems.length}', color: accent),
                ],
              ),
              const SizedBox(height: 10),
              if (colItems.isEmpty)
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    borderRadius: HudRadius.medium,
                    border: Border.all(color: HudColors.lineSoft),
                  ),
                  child: const Text('Drop item here', textAlign: TextAlign.center, style: HudText.dim),
                )
              else
                for (final item in colItems)
                  Draggable<TrackedItemModel>(
                    data: item,
                    feedback: Material(
                      color: Colors.transparent,
                      child: SizedBox(width: width - 20, child: _kanbanCard(item, accent)),
                    ),
                    childWhenDragging: Opacity(opacity: 0.35, child: _kanbanCard(item, accent)),
                    child: _kanbanCard(item, accent),
                  ),
            ],
          ),
        );
      },
    );
  }

  Widget _kanbanCard(TrackedItemModel item, Color accent) {
    final days = item.daysRemaining;
    final dueColor = days == null
        ? HudColors.steel
        : days < 0
            ? HudColors.red
            : days <= 3
                ? HudColors.amber
                : HudColors.teal;
    final dueLabel = days == null
        ? null
        : days < 0
            ? '${days.abs()}d overdue'
            : days == 0
                ? 'Due today'
                : '${days}d left';

    return HudCard(
      margin: const EdgeInsets.only(bottom: 8),
      padding: const EdgeInsets.all(12),
      onTap: () => _openItemDetailDialog(item),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (item.organization.isNotEmpty)
            Text(item.organization, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.dim.copyWith(color: accent)),
          Text(item.title, maxLines: 2, overflow: TextOverflow.ellipsis, style: HudText.strong),
          const SizedBox(height: 6),
          Wrap(
            spacing: 6,
            runSpacing: 4,
            children: [
              if (dueLabel != null) HudBadge(dueLabel, color: dueColor),
              if (item.metadata['salary'] case final sal? when sal.toString().isNotEmpty)
                HudBadge(sal.toString(), color: HudColors.steel),
              if (item.metadata['price'] case final pr? when pr.toString().isNotEmpty)
                HudBadge(
                  () {
                    final bc = item.metadata['billing_cycle']?.toString() ?? '';
                    return bc.isNotEmpty ? '$pr / $bc' : pr.toString();
                  }(),
                  color: HudColors.amber,
                ),
              if (item.metadata['budget'] case final bg? when bg.toString().isNotEmpty)
                HudBadge(bg.toString(), color: HudColors.green),
              if (item.metadata['target_score'] case final ts? when ts.toString().isNotEmpty)
                HudBadge('Target: $ts', color: HudColors.sky),
              if (item.priority == 'high' || item.priority == 'urgent')
                HudBadge(item.priority.toUpperCase(), color: item.priority == 'urgent' ? HudColors.red : HudColors.amber),
              if (item.phaseCount > 0) HudBadge('${item.phaseCount} phase(s)', color: HudColors.sky),
            ],
          ),
        ],
      ),
    );
  }

  // ==================================================================
  // 2. Gantt / Range Bars (Responsive, exact clipping, collapsible groups)
  // ==================================================================

  bool _phaseMatchesGanttFilter(ItemPhaseModel p) {
    if (_ganttStatusFilter == 'all') return true;
    return p.status == _ganttStatusFilter;
  }

  bool _phasesOverlap(ItemPhaseModel a, List<ItemPhaseModel> siblings) {
    if (a.status != 'active' && a.status != 'upcoming') return false;
    final aStart = DateTime(a.startAt.year, a.startAt.month, a.startAt.day);
    final aEnd = a.endAt == null ? aStart : DateTime(a.endAt!.year, a.endAt!.month, a.endAt!.day);
    for (final b in siblings) {
      if (b.id == a.id || (b.status != 'active' && b.status != 'upcoming')) continue;
      final bStart = DateTime(b.startAt.year, b.startAt.month, b.startAt.day);
      final bEnd = b.endAt == null ? bStart : DateTime(b.endAt!.year, b.endAt!.month, b.endAt!.day);
      if (!aEnd.isBefore(bStart) && !bEnd.isBefore(aStart)) return true;
    }
    return false;
  }

  Widget _buildGantt() {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    final (daysBefore, daysAfter, pxPerDay, tickStep, shiftStep) = switch (c.ganttZoom) {
      'day' => (7, 21, 44.0, 2, 7),
      'month' => (25, 95, 13.0, 10, 30),
      'quarter' => (45, 180, 7.0, 21, 60),
      _ => (18, 52, 22.0, 7, 14),
    };
    final winStart = today.subtract(Duration(days: daysBefore - _ganttOffsetDays));
    final totalDays = daysBefore + daysAfter;
    final trackW = totalDays * pxPerDay;
    final todayX = today.difference(winStart).inDays * pxPerDay;
    final showToday = todayX >= 0 && todayX <= trackW;

    final shownItems = c.filteredItems;
    final allCollapsed = shownItems.isNotEmpty && shownItems.every((i) => _collapsedGanttItems.contains(i.id));

    return LayoutBuilder(
      builder: (context, constraints) {
        final labelW = constraints.maxWidth < 600 ? 150.0 : 220.0;
        final visibleTrackW = trackW.clamp(constraints.maxWidth - labelW - 56, 4000.0);

        return ListView(
          padding: const EdgeInsets.all(16),
          children: [
            Wrap(
              alignment: WrapAlignment.spaceBetween,
              crossAxisAlignment: WrapCrossAlignment.center,
              spacing: 10,
              runSpacing: 8,
              children: [
                Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    const Text('Start → End Timeline', style: HudText.section),
                    const SizedBox(width: 8),
                    HudIconButton(
                      icon: Icons.chevron_left_rounded,
                      tooltip: 'Shift earlier',
                      onTap: () => setState(() => _ganttOffsetDays -= shiftStep),
                    ),
                    OutlinedButton(
                      onPressed: () => setState(() => _ganttOffsetDays = 0),
                      child: const Text('Today'),
                    ),
                    HudIconButton(
                      icon: Icons.chevron_right_rounded,
                      tooltip: 'Shift later',
                      onTap: () => setState(() => _ganttOffsetDays += shiftStep),
                    ),
                  ],
                ),
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  crossAxisAlignment: WrapCrossAlignment.center,
                  children: [
                    for (final z in const ['day', 'week', 'month', 'quarter'])
                      ChoiceChip(
                        label: Text('${z[0].toUpperCase()}${z.substring(1)}'),
                        selected: c.ganttZoom == z,
                        onSelected: (_) => setState(() => c.ganttZoom = z),
                      ),
                    if (shownItems.isNotEmpty)
                      OutlinedButton.icon(
                        icon: Icon(allCollapsed ? Icons.unfold_more_rounded : Icons.unfold_less_rounded, size: 16),
                        label: Text(allCollapsed ? 'Expand' : 'Collapse'),
                        onPressed: () => setState(() {
                          if (allCollapsed) {
                            _collapsedGanttItems.clear();
                          } else {
                            _collapsedGanttItems.addAll(shownItems.map((i) => i.id));
                          }
                        }),
                      ),
                  ],
                ),
              ],
            ),
            const SizedBox(height: 8),
            Wrap(
              spacing: 6,
              runSpacing: 6,
              children: [
                for (final (val, lbl) in const [
                  ('all', 'All Phases'),
                  ('active', 'Active'),
                  ('upcoming', 'Upcoming'),
                  ('done', 'Done'),
                ])
                  ChoiceChip(
                    label: Text(lbl),
                    selected: _ganttStatusFilter == val,
                    onSelected: (_) => setState(() => _ganttStatusFilter = val),
                  ),
              ],
            ),
            const SizedBox(height: 12),
            if (shownItems.isEmpty)
              HudEmpty(
                icon: Icons.view_timeline_outlined,
                message: c.hasActiveFilters
                    ? 'No items match the current search/filters.'
                    : 'No date-range items yet. Click "New" to add a job application, exam, project, or trip.',
              )
            else
              HudCard(
                padding: const EdgeInsets.all(10),
                child: Row(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    // Pinned sticky left label column
                    SizedBox(
                      width: labelW,
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const SizedBox(
                            height: 40,
                            child: Align(
                              alignment: Alignment.bottomLeft,
                              child: Padding(
                                padding: EdgeInsets.only(bottom: 6),
                                child: Text('Item / Phase', style: HudText.dim),
                              ),
                            ),
                          ),
                          const Divider(height: 1),
                          for (final item in shownItems) ...[
                            _ganttLeftItemHeader(item),
                            if (!_collapsedGanttItems.contains(item.id))
                              for (final p in item.phases.where(_phaseMatchesGanttFilter))
                                _ganttLeftPhaseLabel(item, p),
                          ],
                        ],
                      ),
                    ),
                    // Independently scrollable horizontal timeline grid
                    Expanded(
                      child: Listener(
                        onPointerSignal: (ev) => _scrollHorizontalByWheel(_ganttScrollCtrl, ev),
                        child: Scrollbar(
                          controller: _ganttScrollCtrl,
                          thumbVisibility: true,
                          interactive: true,
                          child: SingleChildScrollView(
                            controller: _ganttScrollCtrl,
                            scrollDirection: Axis.horizontal,
                            padding: const EdgeInsets.only(bottom: 12),
                            child: SizedBox(
                              width: visibleTrackW,
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  // Two-tier header: Today badge above date ticks (no overlap!)
                                  SizedBox(
                                    height: 40,
                                    width: visibleTrackW,
                                    child: Stack(
                                      children: [
                                        if (showToday)
                                          Positioned(
                                            left: (todayX - 22).clamp(0.0, visibleTrackW - 44),
                                            top: 0,
                                            child: Container(
                                              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 1),
                                              decoration: BoxDecoration(
                                                color: HudColors.teal.withValues(alpha: 0.22),
                                                borderRadius: BorderRadius.circular(6),
                                                border: Border.all(color: HudColors.teal),
                                              ),
                                              child: const Text(
                                                'Today',
                                                style: TextStyle(fontSize: 9.5, color: HudColors.tealSoft, fontWeight: FontWeight.w700),
                                              ),
                                            ),
                                          ),
                                        for (var d = 0; d < totalDays; d += tickStep)
                                          Positioned(
                                            left: d * pxPerDay,
                                            bottom: 6,
                                            child: Text(
                                              _fmtShort(winStart.add(Duration(days: d))),
                                              style: HudText.dim.copyWith(fontSize: 10),
                                            ),
                                          ),
                                      ],
                                    ),
                                  ),
                                  const Divider(height: 1),
                                  for (final item in shownItems) ...[
                                    _ganttSummaryTrack(item, winStart, totalDays, pxPerDay, visibleTrackW, todayX, showToday, tickStep),
                                    if (!_collapsedGanttItems.contains(item.id))
                                      for (final p in item.phases.where(_phaseMatchesGanttFilter))
                                        _ganttPhaseTrack(
                                          item,
                                          p,
                                          winStart,
                                          totalDays,
                                          pxPerDay,
                                          visibleTrackW,
                                          todayX,
                                          showToday,
                                          tickStep,
                                          overlaps: _phasesOverlap(p, item.phases),
                                        ),
                                  ],
                                ],
                              ),
                            ),
                          ),
                        ),
                      ),
                    ),
                  ],
                ),
              ),
          ],
        );
      },
    );
  }

  Widget _ganttLeftItemHeader(TrackedItemModel item) {
    final collapsed = _collapsedGanttItems.contains(item.id);
    return InkWell(
      onTap: () => setState(() {
        if (collapsed) {
          _collapsedGanttItems.remove(item.id);
        } else {
          _collapsedGanttItems.add(item.id);
        }
      }),
      child: Container(
        height: 36,
        padding: const EdgeInsets.only(right: 8),
        decoration: BoxDecoration(
          color: HudColors.field.withValues(alpha: 0.55),
          border: Border(bottom: BorderSide(color: HudColors.lineSoft.withValues(alpha: 0.6))),
        ),
        child: Row(
          children: [
            Icon(collapsed ? Icons.chevron_right_rounded : Icons.expand_more_rounded, size: 16, color: HudColors.textDim),
            const SizedBox(width: 2),
            Expanded(
              child: Text(
                item.organization.isNotEmpty ? '${item.organization} — ${item.title}' : item.title,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w700),
              ),
            ),
            const SizedBox(width: 4),
            Text('${item.phases.length}', style: HudText.dim.copyWith(fontSize: 10)),
          ],
        ),
      ),
    );
  }

  Widget _ganttLeftPhaseLabel(TrackedItemModel item, ItemPhaseModel p) {
    return InkWell(
      onTap: () => _openItemDetailDialog(item),
      child: Container(
        height: 32,
        padding: const EdgeInsets.only(left: 20, right: 8),
        decoration: BoxDecoration(
          border: Border(bottom: BorderSide(color: HudColors.lineSoft.withValues(alpha: 0.35))),
        ),
        child: Row(
          children: [
            Container(width: 7, height: 7, decoration: BoxDecoration(color: _hex(p.colorHex), shape: BoxShape.circle)),
            const SizedBox(width: 6),
            Expanded(
              child: Text(
                p.title.isNotEmpty ? p.title : p.phaseLabel,
                maxLines: 1,
                overflow: TextOverflow.ellipsis,
                style: HudText.dim.copyWith(fontSize: 11),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _ganttGridBackground(int totalDays, double pxPerDay, double trackW, double todayX, bool showToday, int tickStep) {
    return Stack(
      children: [
        for (var d = 0; d < totalDays; d += tickStep)
          Positioned(
            left: d * pxPerDay,
            top: 0,
            bottom: 0,
            child: Container(width: 0.7, color: HudColors.lineSoft.withValues(alpha: 0.45)),
          ),
        if (showToday)
          Positioned(
            left: todayX,
            top: 0,
            bottom: 0,
            child: Container(width: 1.6, color: HudColors.teal.withValues(alpha: 0.75)),
          ),
      ],
    );
  }

  Widget _ganttSummaryTrack(
    TrackedItemModel item,
    DateTime winStart,
    int totalDays,
    double pxPerDay,
    double trackW,
    double todayX,
    bool showToday,
    int tickStep,
  ) {
    Widget? bar;
    if (item.phases.isNotEmpty) {
      final starts = item.phases.map((p) => DateTime(p.startAt.year, p.startAt.month, p.startAt.day)).toList();
      final ends = item.phases.map((p) {
        final dt = p.endAt ?? p.startAt;
        return DateTime(dt.year, dt.month, dt.day);
      }).toList();
      final minS = starts.reduce((a, b) => a.isBefore(b) ? a : b);
      final maxE = ends.reduce((a, b) => a.isAfter(b) ? a : b);
      final rawStart = minS.difference(winStart).inDays * pxPerDay;
      final rawEnd = (maxE.difference(winStart).inDays + 1) * pxPerDay;
      if (rawEnd > 0 && rawStart < trackW) {
        final left = rawStart.clamp(0.0, trackW);
        final right = rawEnd.clamp(0.0, trackW);
        final width = (right - left).clamp(8.0, trackW);
        final col = _hex(item.currentPhaseColor);
        bar = Positioned(
          left: left,
          top: 13,
          width: width,
          height: 10,
          child: Tooltip(
            message: '${item.title}: ${_fmtShort(minS)} → ${_fmtShort(maxE)} (${maxE.difference(minS).inDays + 1}d total)',
            child: Container(
              decoration: BoxDecoration(
                color: col.withValues(alpha: 0.25),
                borderRadius: BorderRadius.circular(5),
                border: Border.all(color: col.withValues(alpha: 0.7)),
              ),
            ),
          ),
        );
      }
    }

    return InkWell(
      onTap: () => _openItemDetailDialog(item),
      child: Container(
        height: 36,
        width: trackW,
        decoration: BoxDecoration(
          color: HudColors.field.withValues(alpha: 0.55),
          border: Border(bottom: BorderSide(color: HudColors.lineSoft.withValues(alpha: 0.6))),
        ),
        child: Stack(
          children: [
            _ganttGridBackground(totalDays, pxPerDay, trackW, todayX, showToday, tickStep),
            ?bar,
          ],
        ),
      ),
    );
  }

  Widget _ganttPhaseTrack(
    TrackedItemModel item,
    ItemPhaseModel p,
    DateTime winStart,
    int totalDays,
    double pxPerDay,
    double trackW,
    double todayX,
    bool showToday,
    int tickStep, {
    required bool overlaps,
  }) {
    final sDay = DateTime(p.startAt.year, p.startAt.month, p.startAt.day);
    final eDay = p.endAt == null ? sDay : DateTime(p.endAt!.year, p.endAt!.month, p.endAt!.day);
    final durationDays = (eDay.difference(sDay).inDays + 1).clamp(1, 9999);
    // Exact pixel clipping: hide bars completely outside the visible window!
    final rawStart = sDay.difference(winStart).inDays * pxPerDay;
    final rawEnd = (eDay.difference(winStart).inDays + 1) * pxPerDay;
    final clippedLeft = rawStart < 0;
    final clippedRight = rawEnd > trackW;

    Widget? bar;
    if (rawEnd > 0 && rawStart < trackW) {
      final left = rawStart.clamp(0.0, trackW - 6);
      final right = rawEnd.clamp(left + 6, trackW);
      final width = (right - left).clamp(14.0, trackW - left);
      final color = _hex(p.colorHex);
      final label = '${clippedLeft ? '◀ ' : ''}${p.phaseLabel} (${_fmtShort(sDay)}${p.endAt != null ? '–${_fmtShort(eDay)}' : ''})${clippedRight ? ' ▶' : ''}';
      final tip = [
        '${item.organization.isNotEmpty ? '${item.organization} — ' : ''}${item.title}',
        'Phase: ${p.phaseLabel}${p.title.isNotEmpty ? ' (${p.title})' : ''}',
        'Dates: ${_fmtDate(sDay)}${p.endAt != null ? ' → ${_fmtDate(eDay)}' : ''} ($durationDays day${durationDays == 1 ? '' : 's'})',
        'Status: ${p.status}${overlaps ? ' • Overlaps another active phase' : ''}',
        if (p.locationOrLink.isNotEmpty) 'Where: ${p.locationOrLink}',
      ].join('\n');

      bar = Positioned(
        left: left,
        top: 5,
        width: width,
        height: 22,
        child: Tooltip(
          message: tip,
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: 6),
            alignment: Alignment.centerLeft,
            decoration: BoxDecoration(
              color: color.withValues(alpha: p.status == 'done' ? 0.22 : 0.38),
              borderRadius: BorderRadius.horizontal(
                left: clippedLeft ? Radius.zero : const Radius.circular(6),
                right: clippedRight ? Radius.zero : const Radius.circular(6),
              ),
              border: Border.all(
                color: overlaps ? HudColors.amber : color,
                width: overlaps ? 1.5 : 1.0,
              ),
            ),
            child: Text(
              label,
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: color),
            ),
          ),
        ),
      );
    }

    return InkWell(
      onTap: () => _openItemDetailDialog(item),
      child: Container(
        height: 32,
        width: trackW,
        decoration: BoxDecoration(
          border: Border(bottom: BorderSide(color: HudColors.lineSoft.withValues(alpha: 0.35))),
        ),
        child: Stack(
          children: [
            _ganttGridBackground(totalDays, pxPerDay, trackW, todayX, showToday, tickStep),
            ?bar,
          ],
        ),
      ),
    );
  }

  // ==================================================================
  // 3. Funnel & Metrics
  // ==================================================================

  Widget _buildFunnel() {
    final m = c.metrics;
    final maxReached = m.funnelSteps.fold<int>(1, (acc, s) => s.reachedCount > acc ? s.reachedCount : acc);
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        HudCard(
          child: HudStats([
            ('Total', '${m.totalItems}'),
            ('Active', '${m.totalActive}'),
            ('Interviews (7d)', '${m.interviewsThisWeek}'),
            ('Deadlines (7d)', '${m.deadlinesNext7d}'),
            ('Overdue', '${m.overdueCount}'),
            ('Offers', '${m.offers}'),
            ('Response', m.responseRatePct == null ? '—' : '${m.responseRatePct!.toStringAsFixed(0)}%'),
          ]),
        ),
        const SizedBox(height: 14),
        HudCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Phase Funnel', style: HudText.section),
              const SizedBox(height: 10),
              if (m.funnelSteps.isEmpty)
                const Text('Add items to see conversion metrics.', style: HudText.dim)
              else
                for (final step in m.funnelSteps)
                  Padding(
                    padding: const EdgeInsets.only(bottom: 10),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(child: Text(step.label, style: HudText.strong)),
                            Text(
                              '${step.reachedCount} reached • ${step.currentCount} now'
                              '${step.conversionPct != null ? ' (${step.conversionPct!.toStringAsFixed(0)}%)' : ''}',
                              style: HudText.dim,
                            ),
                          ],
                        ),
                        const SizedBox(height: 4),
                        LinearProgressIndicator(
                          value: (step.reachedCount / maxReached).clamp(0.0, 1.0),
                          color: _hex(step.colorHex),
                          minHeight: 7,
                          borderRadius: HudRadius.pill,
                        ),
                      ],
                    ),
                  ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        const HudHeading(title: 'Upcoming Deadlines'),
        const SizedBox(height: 8),
        if (m.upcomingDeadlines.isEmpty)
          const HudCard(child: Text('No deadlines in the next 30 days.', style: HudText.dim))
        else
          for (final ev in m.upcomingDeadlines) _calendarEventTile(ev),
      ],
    );
  }

  // ==================================================================
  // Dialogs
  // ==================================================================

  String _isoDateOnly(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  Future<void> _openItemDialog({TrackedItemModel? existing, DateTime? initialStartDate}) async {
    final titleCtrl = TextEditingController(text: existing?.title ?? '');
    final orgCtrl = TextEditingController(text: existing?.organization ?? '');
    final locCtrl = TextEditingController(text: existing?.location ?? '');
    final urlCtrl = TextEditingController(text: existing?.url ?? '');

    // Job fields
    final salaryCtrl = TextEditingController(text: existing?.metadata['salary']?.toString() ?? '');
    final cvCtrl = TextEditingController(text: existing?.metadata['cv']?.toString() ?? '');
    final recruiterCtrl = TextEditingController(text: existing?.metadata['recruiter']?.toString() ?? '');

    // Exam fields
    final subjectCtrl = TextEditingController(text: existing?.metadata['subject']?.toString() ?? '');
    final targetScoreCtrl = TextEditingController(text: existing?.metadata['target_score']?.toString() ?? '');
    final regIdCtrl = TextEditingController(text: existing?.metadata['registration_id']?.toString() ?? '');

    // Project fields
    final techStackCtrl = TextEditingController(text: existing?.metadata['tech_stack']?.toString() ?? '');
    final milestoneCtrl = TextEditingController(text: existing?.metadata['milestone']?.toString() ?? '');

    // Trip fields
    final budgetCtrl = TextEditingController(text: existing?.metadata['budget']?.toString() ?? '');
    final bookingRefCtrl = TextEditingController(text: existing?.metadata['booking_ref']?.toString() ?? '');

    // Subscription fields
    var billingCycle = existing?.metadata['billing_cycle']?.toString() ?? 'monthly';
    if (!const ['monthly', 'yearly', 'weekly', 'one_time'].contains(billingCycle)) {
      billingCycle = 'monthly';
    }
    final priceCtrl = TextEditingController(text: existing?.metadata['price']?.toString() ?? '');
    final paymentMethodCtrl = TextEditingController(text: existing?.metadata['payment_method']?.toString() ?? '');
    var autoRenew = existing?.metadata['auto_renew'] == true;

    // Other fields
    final notesCtrl = TextEditingController(text: existing?.metadata['notes']?.toString() ?? '');

    var kind = existing?.kind ?? c.selectedKind;
    var priority = existing?.priority ?? 'normal';
    if (!const ['low', 'normal', 'high', 'urgent'].contains(priority)) {
      priority = 'normal';
    }
    DateTime? itemStartDate = existing?.startDate != null
        ? DateTime.tryParse(existing!.startDate!)
        : initialStartDate;
    DateTime? itemEndDate = existing?.endDate != null
        ? DateTime.tryParse(existing!.endDate!)
        : null;

    // Optional draft phases on Create (0 phases allowed!)
    final draftPhases = <_DraftPhase>[];

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => _DialogScope(
        onDispose: () {
          titleCtrl.dispose();
          orgCtrl.dispose();
          locCtrl.dispose();
          urlCtrl.dispose();
          salaryCtrl.dispose();
          cvCtrl.dispose();
          recruiterCtrl.dispose();
          subjectCtrl.dispose();
          targetScoreCtrl.dispose();
          regIdCtrl.dispose();
          techStackCtrl.dispose();
          milestoneCtrl.dispose();
          budgetCtrl.dispose();
          bookingRefCtrl.dispose();
          priceCtrl.dispose();
          paymentMethodCtrl.dispose();
          notesCtrl.dispose();
          for (final dp in draftPhases) {
            dp.dispose();
          }
        },
        child: StatefulBuilder(
          builder: (context, setD) {
          final kindTemplates = c.templatesOfKind(kind);

          Widget buildCategoryFields() {
            switch (kind) {
              case 'job_application':
                return Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(controller: titleCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Role / Position *')),
                    const SizedBox(height: 8),
                    TextField(controller: orgCtrl, decoration: const InputDecoration(labelText: 'Company / Organization')),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(child: TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Location / Remote'))),
                        const SizedBox(width: 8),
                        Expanded(child: TextField(controller: salaryCtrl, decoration: const InputDecoration(labelText: 'Salary Range'))),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(child: TextField(controller: cvCtrl, decoration: const InputDecoration(labelText: 'CV Version (e.g. cv_ml_v3.pdf)'))),
                        const SizedBox(width: 8),
                        Expanded(child: TextField(controller: recruiterCtrl, decoration: const InputDecoration(labelText: 'Recruiter / Contact'))),
                      ],
                    ),
                    const SizedBox(height: 8),
                    TextField(controller: urlCtrl, decoration: const InputDecoration(labelText: 'Job URL')),
                  ],
                );
              case 'exam':
                return Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(controller: titleCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Exam Name *')),
                    const SizedBox(height: 8),
                    TextField(controller: orgCtrl, decoration: const InputDecoration(labelText: 'Institution / Board')),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(child: TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Test Center'))),
                        const SizedBox(width: 8),
                        Expanded(child: TextField(controller: subjectCtrl, decoration: const InputDecoration(labelText: 'Subject / Track'))),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(child: TextField(controller: targetScoreCtrl, decoration: const InputDecoration(labelText: 'Target Score'))),
                        const SizedBox(width: 8),
                        Expanded(child: TextField(controller: regIdCtrl, decoration: const InputDecoration(labelText: 'Registration ID'))),
                      ],
                    ),
                    const SizedBox(height: 8),
                    TextField(controller: urlCtrl, decoration: const InputDecoration(labelText: 'Portal URL')),
                  ],
                );
              case 'project':
                return Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(controller: titleCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Project Name *')),
                    const SizedBox(height: 8),
                    TextField(controller: orgCtrl, decoration: const InputDecoration(labelText: 'Client / Owner')),
                    const SizedBox(height: 8),
                    TextField(controller: techStackCtrl, decoration: const InputDecoration(labelText: 'Tech Stack')),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(child: TextField(controller: milestoneCtrl, decoration: const InputDecoration(labelText: 'Target Milestone'))),
                        const SizedBox(width: 8),
                        Expanded(child: TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Workspace / Context'))),
                      ],
                    ),
                    const SizedBox(height: 8),
                    TextField(controller: urlCtrl, decoration: const InputDecoration(labelText: 'Repo / Project URL')),
                  ],
                );
              case 'trip':
                return Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(controller: titleCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Trip Name *')),
                    const SizedBox(height: 8),
                    TextField(controller: orgCtrl, decoration: const InputDecoration(labelText: 'Companions / Group')),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(child: TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Destination'))),
                        const SizedBox(width: 8),
                        Expanded(child: TextField(controller: budgetCtrl, decoration: const InputDecoration(labelText: 'Budget'))),
                      ],
                    ),
                    const SizedBox(height: 8),
                    TextField(controller: bookingRefCtrl, decoration: const InputDecoration(labelText: 'Booking Ref / Hotel')),
                    const SizedBox(height: 8),
                    TextField(controller: urlCtrl, decoration: const InputDecoration(labelText: 'Itinerary URL')),
                  ],
                );
              case 'subscription':
                return Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(controller: titleCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Service Name *')),
                    const SizedBox(height: 8),
                    TextField(controller: orgCtrl, decoration: const InputDecoration(labelText: 'Provider / Vendor')),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        Expanded(
                          child: DropdownButtonFormField<String>(
                            initialValue: billingCycle,
                            decoration: const InputDecoration(labelText: 'Billing Cycle'),
                            items: const [
                              DropdownMenuItem(value: 'monthly', child: Text('Monthly')),
                              DropdownMenuItem(value: 'yearly', child: Text('Yearly')),
                              DropdownMenuItem(value: 'weekly', child: Text('Weekly')),
                              DropdownMenuItem(value: 'one_time', child: Text('One-time')),
                            ],
                            onChanged: (v) => setD(() => billingCycle = v ?? billingCycle),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(child: TextField(controller: priceCtrl, decoration: const InputDecoration(labelText: 'Price / Amount'))),
                      ],
                    ),
                    const SizedBox(height: 8),
                    TextField(controller: paymentMethodCtrl, decoration: const InputDecoration(labelText: 'Payment Method')),
                    const SizedBox(height: 4),
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Auto-Renew'),
                      value: autoRenew,
                      onChanged: (v) => setD(() => autoRenew = v),
                    ),
                    TextField(controller: urlCtrl, decoration: const InputDecoration(labelText: 'Account / Cancel URL')),
                  ],
                );
              default:
                return Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(controller: titleCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Title *')),
                    const SizedBox(height: 8),
                    TextField(controller: orgCtrl, decoration: const InputDecoration(labelText: 'Group / Label')),
                    const SizedBox(height: 8),
                    TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Location / Context')),
                    const SizedBox(height: 8),
                    TextField(controller: notesCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Notes')),
                    const SizedBox(height: 8),
                    TextField(controller: urlCtrl, decoration: const InputDecoration(labelText: 'Link / URL')),
                  ],
                );
            }
          }

          return AlertDialog(
            title: Text(existing == null ? 'New ${_trackedKindSingular[kind] ?? 'Item'}' : 'Edit "${existing.title}"'),
            content: SizedBox(
              width: 500,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Row(
                      children: [
                        Expanded(
                          flex: 2,
                          child: DropdownButtonFormField<String>(
                            initialValue: kind,
                            decoration: const InputDecoration(labelText: 'Category'),
                            items: [for (final e in trackedKindLabels.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
                            onChanged: (v) {
                              if (v == null || v == kind) return;
                              setD(() {
                                kind = v;
                                final valid = c.templatesOfKind(kind).map((t) => t.slug).toSet();
                                final fallback = c.templatesOfKind(kind).firstOrNull?.slug ?? 'planned';
                                for (final dp in draftPhases) {
                                  if (!valid.contains(dp.phaseType)) dp.phaseType = fallback;
                                }
                              });
                            },
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: DropdownButtonFormField<String>(
                            initialValue: priority,
                            decoration: const InputDecoration(labelText: 'Priority'),
                            items: const [
                              DropdownMenuItem(value: 'low', child: Text('Low')),
                              DropdownMenuItem(value: 'normal', child: Text('Normal')),
                              DropdownMenuItem(value: 'high', child: Text('High')),
                              DropdownMenuItem(value: 'urgent', child: Text('Urgent')),
                            ],
                            onChanged: (v) => setD(() => priority = v ?? priority),
                          ),
                        ),
                      ],
                    ),
                    const SizedBox(height: 10),
                    buildCategoryFields(),
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.event_rounded, size: 15),
                            label: Text('Start: ${itemStartDate == null ? 'Optional' : _fmtShort(itemStartDate!)}'),
                            onPressed: () async {
                              final picked = await showDatePicker(
                                context: context,
                                initialDate: itemStartDate ?? DateTime.now(),
                                firstDate: DateTime(2020),
                                lastDate: DateTime(2035),
                              );
                              if (picked != null) setD(() => itemStartDate = picked);
                            },
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.flag_outlined, size: 15),
                            label: Text('End: ${itemEndDate == null ? 'Optional' : _fmtShort(itemEndDate!)}'),
                            onPressed: () async {
                              final base = itemStartDate ?? DateTime.now();
                              final picked = await showDatePicker(
                                context: context,
                                initialDate: itemEndDate ?? base.add(const Duration(days: 7)),
                                firstDate: base,
                                lastDate: DateTime(2035),
                              );
                              if (picked != null) setD(() => itemEndDate = picked);
                            },
                          ),
                        ),
                      ],
                    ),
                    if (existing == null) ...[
                      const Divider(height: 22),
                      Row(
                        children: [
                          const Expanded(child: Text('Optional Phases', style: HudText.strong)),
                          TextButton.icon(
                            icon: const Icon(Icons.add_rounded, size: 16),
                            label: const Text('Add Phase'),
                            onPressed: () {
                              final slug = kindTemplates.firstOrNull?.slug ?? 'planned';
                              final start = itemStartDate ?? initialStartDate ?? DateTime.now();
                              setD(() => draftPhases.add(_DraftPhase(
                                    phaseType: slug,
                                    startAt: start,
                                    endAt: start.add(const Duration(days: 3)),
                                  )));
                            },
                          ),
                        ],
                      ),
                      if (draftPhases.isEmpty)
                        const Text('Optional — leave empty to add phases later, or tap "+ Add Phase".', style: HudText.dim)
                      else
                        for (var i = 0; i < draftPhases.length; i++) ...[
                          () {
                            final dp = draftPhases[i];
                            final dropdownSlug = kindTemplates.any((t) => t.slug == dp.phaseType)
                                ? dp.phaseType
                                : (kindTemplates.firstOrNull?.slug);
                            return HudCard(
                              margin: const EdgeInsets.only(top: 6),
                              padding: const EdgeInsets.all(10),
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.stretch,
                                children: [
                                  Row(
                                    children: [
                                      Expanded(
                                        child: kindTemplates.isNotEmpty
                                            ? DropdownButtonFormField<String>(
                                                initialValue: dropdownSlug,
                                                isDense: true,
                                                decoration: const InputDecoration(labelText: 'Phase'),
                                                items: [
                                                  for (final t in kindTemplates)
                                                    DropdownMenuItem(value: t.slug, child: Text(t.label)),
                                                ],
                                                onChanged: (v) {
                                                  if (v != null) setD(() => dp.phaseType = v);
                                                },
                                              )
                                            : TextField(
                                                controller: dp.titleCtrl,
                                                decoration: const InputDecoration(labelText: 'Phase Name'),
                                              ),
                                      ),
                                      HudIconButton(
                                        icon: Icons.close_rounded,
                                        tooltip: 'Remove phase',
                                        color: HudColors.red,
                                        onTap: () => setD(() {
                                          final removed = draftPhases.removeAt(i);
                                          removed.dispose();
                                        }),
                                      ),
                                    ],
                                  ),
                                  const SizedBox(height: 6),
                                  TextField(
                                    controller: dp.titleCtrl,
                                    decoration: const InputDecoration(isDense: true, labelText: 'Phase note / title (optional)'),
                                  ),
                                  const SizedBox(height: 6),
                                  Row(
                                    children: [
                                      Expanded(
                                        child: OutlinedButton(
                                          onPressed: () async {
                                            final p = await showDatePicker(
                                              context: context,
                                              initialDate: dp.startAt,
                                              firstDate: DateTime(2020),
                                              lastDate: DateTime(2035),
                                            );
                                            if (p != null) {
                                              setD(() {
                                                dp.startAt = p;
                                                if (dp.endAt != null && dp.endAt!.isBefore(p)) dp.endAt = p;
                                              });
                                            }
                                          },
                                          child: Text('Start: ${_fmtShort(dp.startAt)}'),
                                        ),
                                      ),
                                      const SizedBox(width: 6),
                                      Expanded(
                                        child: OutlinedButton(
                                          onPressed: () async {
                                            final p = await showDatePicker(
                                              context: context,
                                              initialDate: dp.endAt ?? dp.startAt.add(const Duration(days: 3)),
                                              firstDate: dp.startAt,
                                              lastDate: DateTime(2035),
                                            );
                                            if (p != null) setD(() => dp.endAt = p);
                                          },
                                          child: Text('End: ${dp.endAt == null ? 'None' : _fmtShort(dp.endAt!)}'),
                                        ),
                                      ),
                                    ],
                                  ),
                                ],
                              ),
                            );
                          }(),
                        ],
                    ],
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
              FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(existing == null ? 'Create' : 'Save')),
            ],
          );
        },
        ),
      ),
    );

    if (ok == true && titleCtrl.text.trim().isNotEmpty) {
      final meta = <String, dynamic>{if (existing != null) ...existing.metadata};
      void put(String k, String v) {
        final t = v.trim();
        if (t.isNotEmpty) {
          meta[k] = t;
        } else {
          meta.remove(k);
        }
      }

      switch (kind) {
        case 'job_application':
          put('salary', salaryCtrl.text);
          put('cv', cvCtrl.text);
          put('recruiter', recruiterCtrl.text);
          break;
        case 'exam':
          put('subject', subjectCtrl.text);
          put('target_score', targetScoreCtrl.text);
          put('registration_id', regIdCtrl.text);
          break;
        case 'project':
          put('tech_stack', techStackCtrl.text);
          put('milestone', milestoneCtrl.text);
          break;
        case 'trip':
          put('budget', budgetCtrl.text);
          put('booking_ref', bookingRefCtrl.text);
          break;
        case 'subscription':
          meta['billing_cycle'] = billingCycle;
          put('price', priceCtrl.text);
          put('payment_method', paymentMethodCtrl.text);
          meta['auto_renew'] = autoRenew;
          break;
        default:
          put('notes', notesCtrl.text);
          break;
      }

      final payload = <String, dynamic>{
        'kind': kind,
        'title': titleCtrl.text.trim(),
        'organization': orgCtrl.text.trim(),
        'location': locCtrl.text.trim(),
        'url': urlCtrl.text.trim(),
        'priority': priority,
        if (itemStartDate != null) 'start_date': _isoDateOnly(itemStartDate!),
        if (itemEndDate != null) 'end_date': _isoDateOnly(itemEndDate!),
        'metadata': meta,
      };

      if (existing == null) {
        // Never force initial_phase_type when user added 0 draft phases!
        final created = await c.createItem(payload);
        if (created != null && draftPhases.isNotEmpty) {
          for (var i = 0; i < draftPhases.length; i++) {
            final dp = draftPhases[i];
            await c.addPhase(
              created.id,
              {
                'phase_type': dp.phaseType,
                'title': dp.titleCtrl.text.trim(),
                'start_at': dp.startAt.toUtc().toIso8601String(),
                if (dp.endAt != null) 'end_at': dp.endAt!.toUtc().toIso8601String(),
                'all_day': true,
                'sort_order': i,
              },
              refresh: i == draftPhases.length - 1,
            );
          }
        }
      } else {
        await c.updateItem(existing.id, payload);
      }
    }
  }

  Future<void> _openItemDetailDialog(TrackedItemModel item) async {
    await showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Row(
          children: [
            Expanded(
              child: Text(item.organization.isNotEmpty ? '${item.organization} — ${item.title}' : item.title),
            ),
            HudIconButton(
              icon: Icons.edit_outlined,
              tooltip: 'Edit',
              onTap: () {
                Navigator.pop(ctx);
                _openItemDialog(existing: item);
              },
            ),
            HudIconButton(
              icon: Icons.delete_outline_rounded,
              tooltip: 'Delete',
              color: HudColors.red,
              onTap: () async {
                Navigator.pop(ctx);
                await c.deleteItem(item.id);
              },
            ),
          ],
        ),
        content: SizedBox(
          width: 500,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                Wrap(
                  spacing: 6,
                  runSpacing: 6,
                  children: [
                    HudBadge(trackedKindLabels[item.kind] ?? item.kind, color: HudColors.sky),
                    HudBadge(trackedStatusLabels[item.overallStatus] ?? item.overallStatus, color: HudColors.teal),
                    if (item.location.isNotEmpty) HudBadge(item.location, color: HudColors.steel),
                    if (item.metadata['salary'] case final s? when s.toString().isNotEmpty)
                      HudBadge(s.toString(), color: HudColors.green),
                  ],
                ),
                const SizedBox(height: 14),
                const Text('Phases Timeline', style: HudText.strong),
                const SizedBox(height: 6),
                for (final p in item.phases)
                  HudCard(
                    margin: const EdgeInsets.only(bottom: 6),
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
                    child: Row(
                      children: [
                        Container(width: 9, height: 9, decoration: BoxDecoration(color: _hex(p.colorHex), shape: BoxShape.circle)),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text('${p.phaseLabel}${p.title.isNotEmpty ? ' — ${p.title}' : ''}', style: HudText.strong),
                              Text(
                                '${_fmtShort(p.startAt)}${p.endAt != null ? ' → ${_fmtShort(p.endAt!)}' : ''} • ${p.status}',
                                style: HudText.dim,
                              ),
                            ],
                          ),
                        ),
                        HudIconButton(
                          icon: Icons.edit_outlined,
                          tooltip: 'Edit phase',
                          onTap: () {
                            Navigator.pop(ctx);
                            _openPhaseEditorDialog(item, existing: p);
                          },
                        ),
                        HudIconButton(
                          icon: Icons.delete_outline_rounded,
                          tooltip: 'Remove phase',
                          color: HudColors.textDim,
                          onTap: () {
                            Navigator.pop(ctx);
                            c.deletePhase(p.id);
                          },
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
          OutlinedButton.icon(
            icon: const Icon(Icons.add_rounded, size: 16),
            label: const Text('Add Phase'),
            onPressed: () {
              Navigator.pop(ctx);
              _openPhaseEditorDialog(item);
            },
          ),
          FilledButton.icon(
            icon: const Icon(Icons.arrow_forward_rounded, size: 16),
            label: const Text('Advance Phase'),
            onPressed: () {
              Navigator.pop(ctx);
              final kindTemplates = c.templatesOfKind(item.kind);
              final next = kindTemplates.where((t) => t.slug != item.currentPhaseType).firstOrNull;
              if (next != null) _openAdvanceDialog(item, next.slug, next.label);
            },
          ),
        ],
      ),
    );
  }

  Future<void> _openPhaseEditorDialog(TrackedItemModel item, {ItemPhaseModel? existing}) async {
    final templates = c.templatesOfKind(item.kind);
    var phaseType = existing?.phaseType ?? (templates.firstOrNull?.slug ?? 'planned');
    var status = existing?.status ?? 'active';
    final titleCtrl = TextEditingController(text: existing?.title ?? '');
    final locCtrl = TextEditingController(text: existing?.locationOrLink ?? '');
    final noteCtrl = TextEditingController(text: existing?.outcomeNote ?? '');
    var startDate = existing?.startAt ?? DateTime.now();
    DateTime? endDate = existing?.endAt;

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => _DialogScope(
        onDispose: () {
          titleCtrl.dispose();
          locCtrl.dispose();
          noteCtrl.dispose();
        },
        child: StatefulBuilder(
          builder: (context, setD) => AlertDialog(
            title: Text(existing == null ? 'Add Phase to "${item.title}"' : 'Edit Phase'),
            content: SizedBox(
              width: 440,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    if (templates.isNotEmpty)
                      DropdownButtonFormField<String>(
                        initialValue: templates.any((t) => t.slug == phaseType) ? phaseType : templates.first.slug,
                        decoration: const InputDecoration(labelText: 'Phase Type'),
                        items: [
                          for (final t in templates) DropdownMenuItem(value: t.slug, child: Text(t.label)),
                        ],
                        onChanged: (v) {
                          if (v != null) setD(() => phaseType = v);
                        },
                      ),
                    const SizedBox(height: 8),
                    TextField(controller: titleCtrl, decoration: const InputDecoration(labelText: 'Round / Phase title (optional)')),
                    const SizedBox(height: 8),
                    DropdownButtonFormField<String>(
                      initialValue: const ['upcoming', 'active', 'done', 'skipped'].contains(status) ? status : 'active',
                      decoration: const InputDecoration(labelText: 'Status'),
                      items: const [
                        DropdownMenuItem(value: 'upcoming', child: Text('Upcoming')),
                        DropdownMenuItem(value: 'active', child: Text('Active')),
                        DropdownMenuItem(value: 'done', child: Text('Done')),
                        DropdownMenuItem(value: 'skipped', child: Text('Skipped')),
                      ],
                      onChanged: (v) {
                        if (v != null) setD(() => status = v);
                      },
                    ),
                    const SizedBox(height: 8),
                    TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Meeting link or location (optional)')),
                    const SizedBox(height: 8),
                    TextField(controller: noteCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Notes / Outcome')),
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton(
                            onPressed: () async {
                              final p = await showDatePicker(
                                context: context,
                                initialDate: startDate,
                                firstDate: DateTime(2020),
                                lastDate: DateTime(2035),
                              );
                              if (p != null) {
                                setD(() {
                                  startDate = p;
                                  if (endDate != null && endDate!.isBefore(p)) endDate = p;
                                });
                              }
                            },
                            child: Text('Start: ${_fmtShort(startDate)}'),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton(
                            onPressed: () async {
                              final p = await showDatePicker(
                                context: context,
                                initialDate: endDate ?? startDate.add(const Duration(days: 3)),
                                firstDate: startDate,
                                lastDate: DateTime(2035),
                              );
                              if (p != null) setD(() => endDate = p);
                            },
                            child: Text('End: ${endDate == null ? 'Optional' : _fmtShort(endDate!)}'),
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
              FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(existing == null ? 'Add Phase' : 'Save')),
            ],
          ),
        ),
      ),
    );

    if (ok == true) {
      final body = <String, dynamic>{
        'phase_type': phaseType,
        'title': titleCtrl.text.trim(),
        'status': status,
        'start_at': startDate.toUtc().toIso8601String(),
        if (endDate != null) 'end_at': endDate!.toUtc().toIso8601String(),
        'all_day': true,
        'location_or_link': locCtrl.text.trim(),
        'outcome_note': noteCtrl.text.trim(),
      };
      if (existing == null) {
        await c.addPhase(item.id, body);
      } else {
        await c.updatePhase(existing.id, body);
      }
    }
  }

  Future<void> _openReminderDialog({String? reminderId, DateTime? initialDate}) async {
    Map<String, dynamic>? existing;
    if (reminderId != null) {
      existing = await c.getReminder(reminderId);
      if (existing == null || !mounted) return;
    }
    final titleCtrl = TextEditingController(text: existing?['title']?.toString() ?? '');
    final descCtrl = TextEditingController(text: existing?['description']?.toString() ?? '');
    final parsedTrigger = existing?['trigger_at'] != null
        ? DateTime.tryParse(existing!['trigger_at'].toString())?.toLocal()
        : null;
    final base = parsedTrigger ?? initialDate ?? DateTime.now();
    var triggerDate = DateTime(base.year, base.month, base.day);
    var triggerTime = parsedTrigger != null
        ? TimeOfDay(hour: parsedTrigger.hour, minute: parsedTrigger.minute)
        : const TimeOfDay(hour: 9, minute: 0);

    final action = await showDialog<String>(
      context: context,
      builder: (ctx) => _DialogScope(
        onDispose: () {
          titleCtrl.dispose();
          descCtrl.dispose();
        },
        child: StatefulBuilder(
          builder: (context, setD) => AlertDialog(
            title: Text(existing == null ? 'New Reminder' : 'Edit Reminder'),
            content: SizedBox(
              width: 420,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(controller: titleCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Title *')),
                    const SizedBox(height: 8),
                    TextField(controller: descCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Description (optional)')),
                    const SizedBox(height: 12),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.event_rounded, size: 15),
                            label: Text(_fmtDate(triggerDate)),
                            onPressed: () async {
                              final p = await showDatePicker(
                                context: context,
                                initialDate: triggerDate,
                                firstDate: DateTime(2020),
                                lastDate: DateTime(2035),
                              );
                              if (p != null) setD(() => triggerDate = p);
                            },
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.schedule_rounded, size: 15),
                            label: Text(triggerTime.format(context)),
                            onPressed: () async {
                              final p = await showTimePicker(context: context, initialTime: triggerTime);
                              if (p != null) setD(() => triggerTime = p);
                            },
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
            actions: [
              if (existing != null)
                TextButton(
                  style: TextButton.styleFrom(foregroundColor: HudColors.red),
                  onPressed: () => Navigator.pop(ctx, 'delete'),
                  child: const Text('Delete'),
                ),
              TextButton(onPressed: () => Navigator.pop(ctx, 'cancel'), child: const Text('Cancel')),
              FilledButton(
                onPressed: () => Navigator.pop(ctx, 'save'),
                child: Text(existing == null ? 'Create' : 'Save'),
              ),
            ],
          ),
        ),
      ),
    );

    if (action == 'delete' && reminderId != null) {
      await c.deleteReminder(reminderId);
    } else if (action == 'save' && titleCtrl.text.trim().isNotEmpty) {
      final dt = DateTime(triggerDate.year, triggerDate.month, triggerDate.day, triggerTime.hour, triggerTime.minute);
      final body = <String, dynamic>{
        'title': titleCtrl.text.trim(),
        'description': descCtrl.text.trim().isEmpty ? null : descCtrl.text.trim(),
        'trigger_at': dt.toUtc().toIso8601String(),
      };
      if (existing == null) {
        await c.createReminder(body);
      } else if (reminderId != null) {
        await c.updateReminder(reminderId, body);
      }
    }
  }

  Future<void> _openTodoDialog(String todoId) async {
    final existing = await c.getTodo(todoId);
    if (existing == null || !mounted) return;
    final titleCtrl = TextEditingController(text: existing['title']?.toString() ?? '');
    final notesCtrl = TextEditingController(text: existing['notes']?.toString() ?? '');
    var priority = existing['priority']?.toString() ?? 'normal';
    if (!const ['low', 'normal', 'high', 'urgent'].contains(priority)) priority = 'normal';
    DateTime? startDate = existing['start_at'] != null ? DateTime.tryParse(existing['start_at'].toString())?.toLocal() : null;
    DateTime? dueDate = existing['due_at'] != null ? DateTime.tryParse(existing['due_at'].toString())?.toLocal() : null;
    final isDone = existing['status'] == 'done';

    final action = await showDialog<String>(
      context: context,
      builder: (ctx) => _DialogScope(
        onDispose: () {
          titleCtrl.dispose();
          notesCtrl.dispose();
        },
        child: StatefulBuilder(
          builder: (context, setD) => AlertDialog(
            title: const Text('Edit To-Do'),
            content: SizedBox(
              width: 440,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    TextField(controller: titleCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Title *')),
                    const SizedBox(height: 8),
                    TextField(controller: notesCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Notes')),
                    const SizedBox(height: 8),
                    DropdownButtonFormField<String>(
                      initialValue: priority,
                      decoration: const InputDecoration(labelText: 'Priority'),
                      items: const [
                        DropdownMenuItem(value: 'low', child: Text('Low')),
                        DropdownMenuItem(value: 'normal', child: Text('Normal')),
                        DropdownMenuItem(value: 'high', child: Text('High')),
                        DropdownMenuItem(value: 'urgent', child: Text('Urgent')),
                      ],
                      onChanged: (v) {
                        if (v != null) setD(() => priority = v);
                      },
                    ),
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.event_rounded, size: 15),
                            label: Text('Start: ${startDate == null ? 'None' : _fmtShort(startDate!)}'),
                            onPressed: () async {
                              final p = await showDatePicker(
                                context: context,
                                initialDate: startDate ?? DateTime.now(),
                                firstDate: DateTime(2020),
                                lastDate: DateTime(2035),
                              );
                              if (p != null) setD(() => startDate = p);
                            },
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.flag_outlined, size: 15),
                            label: Text('Due: ${dueDate == null ? 'None' : _fmtShort(dueDate!)}'),
                            onPressed: () async {
                              final p = await showDatePicker(
                                context: context,
                                initialDate: dueDate ?? startDate ?? DateTime.now(),
                                firstDate: DateTime(2020),
                                lastDate: DateTime(2035),
                              );
                              if (p != null) setD(() => dueDate = p);
                            },
                          ),
                        ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(
                style: TextButton.styleFrom(foregroundColor: HudColors.red),
                onPressed: () => Navigator.pop(ctx, 'delete'),
                child: const Text('Delete'),
              ),
              if (!isDone)
                OutlinedButton.icon(
                  icon: const Icon(Icons.check_rounded, size: 15),
                  label: const Text('Mark Done'),
                  onPressed: () => Navigator.pop(ctx, 'done'),
                ),
              TextButton(onPressed: () => Navigator.pop(ctx, 'cancel'), child: const Text('Cancel')),
              FilledButton(onPressed: () => Navigator.pop(ctx, 'save'), child: const Text('Save')),
            ],
          ),
        ),
      ),
    );

    if (action == 'delete') {
      await c.deleteTodo(todoId);
    } else if (action == 'done') {
      await c.completeTodo(todoId);
    } else if (action == 'save' && titleCtrl.text.trim().isNotEmpty) {
      await c.updateTodo(todoId, {
        'title': titleCtrl.text.trim(),
        'notes': notesCtrl.text.trim(),
        'priority': priority,
        if (startDate != null) 'start_at': startDate!.toUtc().toIso8601String(),
        if (dueDate != null) 'due_at': dueDate!.toUtc().toIso8601String(),
      });
    }
  }

  Future<void> _openAdvanceDialog(TrackedItemModel item, String toSlug, String toLabel) async {
    final titleCtrl = TextEditingController();
    final noteCtrl = TextEditingController();
    final locCtrl = TextEditingController();
    var startDate = DateTime.now();
    DateTime? endDate;
    var addPrepReminder = false;

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => _DialogScope(
        onDispose: () {
          titleCtrl.dispose();
          noteCtrl.dispose();
          locCtrl.dispose();
        },
        child: StatefulBuilder(
          builder: (context, setD) => AlertDialog(
            title: Text('Move "${item.title}" → $toLabel'),
          content: SizedBox(
            width: 420,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(controller: titleCtrl, decoration: const InputDecoration(labelText: 'Round / Phase title (optional)')),
                const SizedBox(height: 8),
                TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Meeting link or location (optional)')),
                const SizedBox(height: 8),
                TextField(controller: noteCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Notes / Outcome')),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: OutlinedButton(
                        onPressed: () async {
                          final p = await showDatePicker(
                            context: context,
                            initialDate: startDate,
                            firstDate: DateTime(2020),
                            lastDate: DateTime(2035),
                          );
                          if (p != null) setD(() => startDate = p);
                        },
                        child: Text('Start: ${_fmtShort(startDate)}'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: OutlinedButton(
                        onPressed: () async {
                          final p = await showDatePicker(
                            context: context,
                            initialDate: endDate ?? startDate.add(const Duration(days: 3)),
                            firstDate: startDate,
                            lastDate: DateTime(2035),
                          );
                          if (p != null) setD(() => endDate = p);
                        },
                        child: Text('End: ${endDate == null ? 'Optional' : _fmtShort(endDate!)}'),
                      ),
                    ),
                  ],
                ),
                CheckboxListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  value: addPrepReminder,
                  title: const Text('Add prep reminder (24h before start)'),
                  onChanged: (v) => setD(() => addPrepReminder = v ?? false),
                ),
              ],
            ),
          ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
              FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Move Phase')),
            ],
          ),
        ),
      ),
    );
    if (ok == true) {
      await c.advancePhase(item.id, {
        'to_phase_type': toSlug,
        if (titleCtrl.text.trim().isNotEmpty) 'title': titleCtrl.text.trim(),
        'start_at': startDate.toUtc().toIso8601String(),
        if (endDate != null) 'end_at': endDate!.toUtc().toIso8601String(),
        'all_day': true,
        'outcome_note': noteCtrl.text.trim(),
        'location_or_link': locCtrl.text.trim(),
        if (addPrepReminder) 'create_prep_reminder_hours_before': 24,
      });
    }
  }

  Future<void> _openCalendarSyncDialog() async {
    final status = await c.getCalendarSyncStatus() ?? const <String, dynamic>{};
    if (!mounted) return;
    String? feedPath;
    String? authUrl;
    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setD) {
          final configured = status['configured'] == true;
          final connected = status['connected'] == true;
          final calName = status['calendar_name']?.toString() ?? 'AI Workforce';
          final lastSync = status['last_sync_at']?.toString();
          final lastError = status['last_error']?.toString();
          return AlertDialog(
            title: const Text('Calendar Sync & .ics Feed'),
            content: SizedBox(
              width: 480,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    const Text('1. Zero-OAuth .ics Subscription Feed', style: HudText.strong),
                    const SizedBox(height: 4),
                    const Text(
                      'Works immediately in Google Calendar, Apple Calendar, and Outlook without any OAuth setup.',
                      style: HudText.dim,
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      runSpacing: 6,
                      children: [
                        FilledButton.icon(
                          icon: const Icon(Icons.link_rounded, size: 16),
                          label: Text(status['ics_configured'] == true || feedPath != null ? 'Rotate Feed Token' : 'Generate Feed Link'),
                          onPressed: () async {
                            final p = await c.rotateIcsToken();
                            if (p != null) setD(() => feedPath = p);
                          },
                        ),
                        if (feedPath != null)
                          OutlinedButton.icon(
                            icon: const Icon(Icons.copy_rounded, size: 15),
                            label: const Text('Copy Path'),
                            onPressed: () {
                              Clipboard.setData(ClipboardData(text: feedPath!));
                              ScaffoldMessenger.of(context).showSnackBar(
                                const SnackBar(content: Text('Copied .ics feed path to clipboard.')),
                              );
                            },
                          ),
                      ],
                    ),
                    if (feedPath != null) ...[
                      const SizedBox(height: 6),
                      SelectableText(feedPath!, style: HudText.dim.copyWith(color: HudColors.tealSoft)),
                    ],
                    const Divider(height: 24),
                    Row(
                      children: [
                        const Expanded(child: Text('2. Google Calendar (Two-Way)', style: HudText.strong)),
                        HudBadge(
                          connected ? 'Connected' : (configured ? 'Ready' : 'Not configured'),
                          color: connected ? HudColors.green : (configured ? HudColors.sky : HudColors.amber),
                        ),
                      ],
                    ),
                    const SizedBox(height: 4),
                    Text(
                      'Writes PMS items to dedicated secondary calendar "$calName". Primary calendar stays read-only for overlay & free/busy checks.',
                      style: HudText.dim,
                    ),
                    if (lastSync != null && lastSync.isNotEmpty) ...[
                      const SizedBox(height: 4),
                      Text('Last synced: $lastSync', style: HudText.dim),
                    ],
                    if (lastError != null && lastError.isNotEmpty) ...[
                      const SizedBox(height: 4),
                      Text('Last error: $lastError', style: HudText.dim.copyWith(color: HudColors.red)),
                    ],
                    const SizedBox(height: 10),
                    Wrap(
                      spacing: 8,
                      runSpacing: 6,
                      children: [
                        if (!connected)
                          FilledButton.icon(
                            icon: const Icon(Icons.login_rounded, size: 16),
                            label: const Text('Get Connect URL'),
                            onPressed: configured
                                ? () async {
                                    final u = await c.startGoogleConnect();
                                    if (u != null) setD(() => authUrl = u);
                                  }
                                : null,
                          ),
                        if (connected) ...[
                          FilledButton.icon(
                            icon: const Icon(Icons.sync_rounded, size: 16),
                            label: const Text('Sync Now'),
                            onPressed: () async {
                              await c.syncGoogleNow();
                              if (ctx.mounted) Navigator.pop(ctx);
                            },
                          ),
                          OutlinedButton.icon(
                            icon: const Icon(Icons.link_off_rounded, size: 16),
                            label: const Text('Disconnect'),
                            onPressed: () async {
                              await c.disconnectGoogle();
                              if (ctx.mounted) Navigator.pop(ctx);
                            },
                          ),
                        ],
                      ],
                    ),
                    if (authUrl != null) ...[
                      const SizedBox(height: 8),
                      SelectableText(authUrl!, style: HudText.dim.copyWith(color: HudColors.sky)),
                    ],
                    if (!configured) ...[
                      const SizedBox(height: 6),
                      const Text(
                        'Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in backend .env to enable OAuth.',
                        style: HudText.dim,
                      ),
                    ],
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
            ],
          );
        },
      ),
    );
  }

  static const List<String> _phasePalette = [
    '#2DD4BF', '#62B8F5', '#A78BFA', '#F2B84B', '#52CC7E', '#F4737C', '#F472B6',
  ];

  Future<void> _openEditTemplateDialog(PhaseTemplateModel t) async {
    final labelCtrl = TextEditingController(text: t.label);
    var chosenColor = t.colorHex;
    var isTerminal = t.isTerminal;

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => _DialogScope(
        onDispose: labelCtrl.dispose,
        child: StatefulBuilder(
          builder: (context, setD) => AlertDialog(
            title: Text('Edit Phase "${t.label}"'),
          content: SizedBox(
            width: 360,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                TextField(
                  controller: labelCtrl,
                  autofocus: true,
                  decoration: const InputDecoration(labelText: 'Phase label *'),
                ),
                const SizedBox(height: 12),
                Wrap(
                  spacing: 8,
                  children: [
                    for (final hex in _phasePalette)
                      GestureDetector(
                        onTap: () => setD(() => chosenColor = hex),
                        child: Container(
                          width: 24,
                          height: 24,
                          decoration: BoxDecoration(
                            color: _hex(hex),
                            shape: BoxShape.circle,
                            border: Border.all(
                              color: chosenColor.toUpperCase() == hex.toUpperCase() ? Colors.white : Colors.transparent,
                              width: 2,
                            ),
                          ),
                        ),
                      ),
                  ],
                ),
                const SizedBox(height: 8),
                CheckboxListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  value: isTerminal,
                  title: const Text('Terminal / closing phase'),
                  onChanged: (v) => setD(() => isTerminal = v ?? false),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
          ],
        ),
        ),
      ),
    );
    if (ok == true && labelCtrl.text.trim().isNotEmpty) {
      await c.updateTemplate(
        t.id,
        label: labelCtrl.text.trim(),
        colorHex: chosenColor,
        isTerminal: isTerminal,
      );
    }
  }

  Future<void> _openManagePhasesDialog() async {
    final labelCtrl = TextEditingController();
    var managingKind = c.selectedKind;
    var chosenColor = _phasePalette.first;
    var isTerminal = false;
    await showDialog<void>(
      context: context,
      builder: (ctx) => _DialogScope(
        onDispose: labelCtrl.dispose,
        child: ListenableBuilder(
          listenable: c,
          builder: (context, _) => StatefulBuilder(
          builder: (context, setD) {
            final list = c.templatesOfKind(managingKind);
            return AlertDialog(
              title: Row(
                children: [
                  Expanded(child: Text('Phases for ${trackedKindLabels[managingKind] ?? managingKind}')),
                  const SizedBox(width: 8),
                  DropdownButtonHideUnderline(
                    child: DropdownButton<String>(
                      value: managingKind,
                      isDense: true,
                      dropdownColor: HudColors.raised,
                      items: [
                        for (final e in trackedKindLabels.entries)
                          DropdownMenuItem(value: e.key, child: Text(e.value, style: HudText.body)),
                      ],
                      onChanged: (v) {
                        if (v != null) setD(() => managingKind = v);
                      },
                    ),
                  ),
                ],
              ),
              content: SizedBox(
                width: 460,
                child: SingleChildScrollView(
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      if (list.isEmpty)
                        const Padding(
                          padding: EdgeInsets.symmetric(vertical: 12),
                          child: Text('No phases yet for this category. Add one below.', style: HudText.dim),
                        ),
                      for (var idx = 0; idx < list.length; idx++) ...[
                        () {
                          final t = list[idx];
                          return Padding(
                            padding: const EdgeInsets.only(bottom: 4),
                            child: Row(
                              children: [
                                Container(width: 10, height: 10, decoration: BoxDecoration(color: _hex(t.colorHex), shape: BoxShape.circle)),
                                const SizedBox(width: 8),
                                Expanded(child: Text(t.label, style: HudText.body)),
                                if (t.isTerminal) ...[
                                  HudBadge('Final', color: HudColors.steel),
                                  const SizedBox(width: 4),
                                ],
                                HudIconButton(
                                  icon: Icons.arrow_upward_rounded,
                                  tooltip: 'Move up',
                                  onTap: idx == 0 ? null : () => c.swapTemplateOrder(t, list[idx - 1]),
                                ),
                                HudIconButton(
                                  icon: Icons.arrow_downward_rounded,
                                  tooltip: 'Move down',
                                  onTap: idx == list.length - 1 ? null : () => c.swapTemplateOrder(t, list[idx + 1]),
                                ),
                                HudIconButton(
                                  icon: Icons.edit_outlined,
                                  tooltip: 'Edit phase',
                                  onTap: () => _openEditTemplateDialog(t),
                                ),
                                if (!t.isDefault)
                                  HudIconButton(
                                    icon: Icons.delete_outline_rounded,
                                    tooltip: 'Delete phase',
                                    color: HudColors.red,
                                    onTap: () => c.deleteTemplate(t.id),
                                  ),
                              ],
                            ),
                          );
                        }(),
                      ],
                      const Divider(height: 18),
                      TextField(
                        controller: labelCtrl,
                        decoration: const InputDecoration(hintText: 'e.g. Take-Home Task, Final Panel'),
                      ),
                      const SizedBox(height: 8),
                      Wrap(
                        spacing: 8,
                        children: [
                          for (final hex in _phasePalette)
                            GestureDetector(
                              onTap: () => setD(() => chosenColor = hex),
                              child: Container(
                                width: 22,
                                height: 22,
                                decoration: BoxDecoration(
                                  color: _hex(hex),
                                  shape: BoxShape.circle,
                                  border: Border.all(color: chosenColor == hex ? Colors.white : Colors.transparent, width: 2),
                                ),
                              ),
                            ),
                        ],
                      ),
                      CheckboxListTile(
                        dense: true,
                        contentPadding: EdgeInsets.zero,
                        value: isTerminal,
                        title: const Text('Terminal / closing phase'),
                        onChanged: (v) => setD(() => isTerminal = v ?? false),
                      ),
                    ],
                  ),
                ),
              ),
              actions: [
                TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
                FilledButton(
                  onPressed: () async {
                    final lbl = labelCtrl.text.trim();
                    if (lbl.isEmpty) return;
                    await c.createTemplate(managingKind, lbl, chosenColor, list.length, isTerminal: isTerminal);
                    labelCtrl.clear();
                    setD(() => isTerminal = false);
                  },
                  child: const Text('Add Phase'),
                ),
              ],
            );
          },
        ),
      ),
      ),
    );
  }
}

class _DialogScope extends StatefulWidget {
  final Widget child;
  final VoidCallback onDispose;

  const _DialogScope({required this.child, required this.onDispose});

  @override
  State<_DialogScope> createState() => _DialogScopeState();
}

class _DialogScopeState extends State<_DialogScope> {
  @override
  void dispose() {
    widget.onDispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => widget.child;
}

class _DraftPhase {
  String phaseType;
  final TextEditingController titleCtrl = TextEditingController();
  DateTime startAt;
  DateTime? endAt;

  _DraftPhase({
    required this.phaseType,
    required this.startAt,
    this.endAt,
  });

  void dispose() {
    titleCtrl.dispose();
  }
}
