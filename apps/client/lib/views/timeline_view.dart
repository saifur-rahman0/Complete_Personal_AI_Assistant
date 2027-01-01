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

  TimelineController get c => widget.controller;

  @override
  void initState() {
    super.initState();
    c.refreshAll();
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
                    label: Text('New ${trackedKindLabels[c.selectedKind]?.replaceAll(RegExp(r's$'), '') ?? 'Item'}'),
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
        ],
      ),
    );
  }

  // ==================================================================
  // 0. Unified Calendar (Jobs + Movies + Reminders + To-Dos + Queue + Google)
  // ==================================================================

  Widget _buildUnifiedCalendar() {
    final dayEvents = c.calendarEvents.where((e) => e.occursOnDate(c.selectedDay)).toList();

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
        const SizedBox(height: 12),
        if (c.calendarMode == 'month') _buildMonthGrid(),
        if (c.calendarMode == 'week') _buildWeekGrid(),
        if (c.calendarMode == 'agenda') _buildAgendaList(),
        if (c.calendarMode != 'agenda') ...[
          const SizedBox(height: 14),
          HudHeading(
            title: 'Selected: ${_fmtDate(c.selectedDay)}',
            detail: '${dayEvents.length} item(s)',
          ),
          const SizedBox(height: 8),
          if (dayEvents.isEmpty)
            const HudCard(child: Text('Nothing scheduled on this day.', style: HudText.dim))
          else
            for (final ev in dayEvents) _calendarEventTile(ev),
        ],
      ],
    );
  }

  Widget _buildMonthGrid() {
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
                    ),
                  ),
              ],
            ),
        ],
      ),
    );
  }

  Widget _buildDayCell(DateTime day, {required bool inMonth, required bool isToday}) {
    final isSelected = _sameDay(day, c.selectedDay);
    final events = c.calendarEvents.where((e) => e.occursOnDate(day)).toList();

    return InkWell(
      onTap: () => c.selectDay(day),
      borderRadius: HudRadius.small,
      child: Container(
        height: 88,
        margin: const EdgeInsets.all(2),
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(
          color: isSelected
              ? HudColors.teal.withValues(alpha: 0.14)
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
            width: isToday ? 1.4 : 0.8,
          ),
        ),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              '${day.day}',
              maxLines: 1,
              style: TextStyle(
                fontSize: 11,
                fontWeight: isToday ? FontWeight.w700 : FontWeight.w500,
                color: isToday ? HudColors.tealSoft : (inMonth ? HudColors.text : HudColors.textDim),
              ),
            ),
            const SizedBox(height: 2),
            for (final ev in events.take(2))
              Container(
                width: double.infinity,
                margin: const EdgeInsets.only(bottom: 2),
                padding: const EdgeInsets.symmetric(horizontal: 4, vertical: 1),
                decoration: BoxDecoration(
                  color: _hex(ev.colorHex).withValues(alpha: ev.isRange ? 0.28 : 0.18),
                  borderRadius: BorderRadius.circular(4),
                ),
                child: Text(
                  ev.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: TextStyle(
                    fontSize: 10,
                    height: 1.2,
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
                style: const TextStyle(fontSize: 9, height: 1.1, color: HudColors.textDim),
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
            final evs = c.calendarEvents.where((e) => e.occursOnDate(day)).toList();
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
    if (c.calendarEvents.isEmpty) {
      return const HudEmpty(
        icon: Icons.event_available_outlined,
        message: 'No events in this date window across the selected sources.',
      );
    }
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        for (final ev in c.calendarEvents) _calendarEventTile(ev),
      ],
    );
  }

  Widget _calendarEventTile(CalendarEventModel ev) {
    final col = _hex(ev.colorHex);
    final rangeStr = ev.endAt != null && !_sameDay(ev.startAt, ev.endAt!)
        ? '${_fmtShort(ev.startAt)} → ${_fmtShort(ev.endAt!)}'
        : (ev.allDay ? _fmtShort(ev.startAt) : '${_fmtShort(ev.startAt)} • ${_fmtTime(ev.startAt)}');
    return HudCard(
      margin: const EdgeInsets.only(bottom: 6),
      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
      border: ev.isOverdue ? HudColors.red.withValues(alpha: 0.45) : null,
      onTap: () {
        if (ev.source == 'job_phase') {
          final item = c.items.where((i) => i.id == ev.deepLinkId).firstOrNull;
          if (item != null) _openItemDetailDialog(item);
        } else if (ev.deepLinkTab.isNotEmpty) {
          widget.onOpenSource?.call(ev.deepLinkTab, ev.deepLinkId);
        }
      },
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
        ],
      ),
    );
  }

  // ==================================================================
  // 1. Kanban Pipeline (Drag-and-drop between phase columns)
  // ==================================================================

  Widget _buildKanban() {
    final cols = c.templatesForKind;
    if (cols.isEmpty) {
      return const HudEmpty(message: 'No phases configured for this category yet.');
    }
    return SingleChildScrollView(
      scrollDirection: Axis.horizontal,
      padding: const EdgeInsets.all(16),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          for (final col in cols) ...[
            _buildKanbanColumn(col),
            const SizedBox(width: 12),
          ],
        ],
      ),
    );
  }

  Widget _buildKanbanColumn(PhaseTemplateModel col) {
    final colItems = c.items.where((i) => i.currentPhaseType == col.slug).toList();
    final accent = _hex(col.colorHex);
    return DragTarget<TrackedItemModel>(
      onWillAcceptWithDetails: (d) => d.data.currentPhaseType != col.slug,
      onAcceptWithDetails: (d) {
        _openAdvanceDialog(d.data, col.slug, col.label);
      },
      builder: (context, candidates, _) {
        final hovering = candidates.isNotEmpty;
        return Container(
          width: 270,
          constraints: const BoxConstraints(minHeight: 340),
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
                      child: SizedBox(width: 248, child: _kanbanCard(item, accent)),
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
              if (item.phaseCount > 0) HudBadge('${item.phaseCount} phase(s)', color: HudColors.sky),
            ],
          ),
        ],
      ),
    );
  }

  // ==================================================================
  // 2. Gantt / Range Bars (start_at -> end_at timeline)
  // ==================================================================

  Widget _buildGantt() {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    final (daysBefore, daysAfter, pxPerDay) = switch (c.ganttZoom) {
      'day' => (5, 20, 42.0),
      'month' => (30, 150, 10.0),
      _ => (14, 60, 20.0),
    };
    final winStart = today.subtract(Duration(days: daysBefore));
    final totalDays = daysBefore + daysAfter;
    final trackW = totalDays * pxPerDay;
    final todayX = daysBefore * pxPerDay;

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Wrap(
          alignment: WrapAlignment.spaceBetween,
          crossAxisAlignment: WrapCrossAlignment.center,
          spacing: 10,
          runSpacing: 8,
          children: [
            const Text('Start → End Timeline', style: HudText.section),
            Wrap(
              spacing: 6,
              children: [
                for (final z in const ['day', 'week', 'month'])
                  ChoiceChip(
                    label: Text('${z[0].toUpperCase()}${z.substring(1)}'),
                    selected: c.ganttZoom == z,
                    onSelected: (_) => setState(() => c.ganttZoom = z),
                  ),
              ],
            ),
          ],
        ),
        const SizedBox(height: 12),
        if (c.items.isEmpty)
          const HudEmpty(
            icon: Icons.view_timeline_outlined,
            message: 'No date-range items yet. Click "New" to add a job application, exam, project, or trip.',
          )
        else
          HudCard(
            padding: const EdgeInsets.all(12),
            child: SingleChildScrollView(
              scrollDirection: Axis.horizontal,
              child: SizedBox(
                width: 210 + trackW,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    // Date axis header
                    Row(
                      children: [
                        const SizedBox(width: 210, child: Text('Item / Phase', style: HudText.dim)),
                        SizedBox(
                          width: trackW,
                          height: 24,
                          child: Stack(
                            children: [
                              for (var d = 0; d < totalDays; d += (c.ganttZoom == 'month' ? 14 : (c.ganttZoom == 'week' ? 7 : 2)))
                                Positioned(
                                  left: d * pxPerDay,
                                  child: Text(_fmtShort(winStart.add(Duration(days: d))), style: HudText.dim.copyWith(fontSize: 10)),
                                ),
                              Positioned(
                                left: todayX - 16,
                                child: const Text('Today', style: TextStyle(fontSize: 10, color: HudColors.tealSoft, fontWeight: FontWeight.w700)),
                              ),
                            ],
                          ),
                        ),
                      ],
                    ),
                    const Divider(height: 12),
                    for (final item in c.items) ...[
                      for (final p in item.phases)
                        _ganttRow(item, p, winStart, totalDays, pxPerDay, trackW, todayX),
                      if (item.phases.isEmpty)
                        Padding(
                          padding: const EdgeInsets.symmetric(vertical: 6),
                          child: Row(
                            children: [
                              SizedBox(
                                width: 210,
                                child: Text(item.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong),
                              ),
                              const Text('No phases dated yet', style: HudText.dim),
                            ],
                          ),
                        ),
                    ],
                  ],
                ),
              ),
            ),
          ),
      ],
    );
  }

  Widget _ganttRow(
    TrackedItemModel item,
    ItemPhaseModel p,
    DateTime winStart,
    int totalDays,
    double pxPerDay,
    double trackW,
    double todayX,
  ) {
    final sDay = DateTime(p.startAt.year, p.startAt.month, p.startAt.day);
    final eDay = p.endAt == null ? sDay : DateTime(p.endAt!.year, p.endAt!.month, p.endAt!.day);
    final startOffset = sDay.difference(winStart).inDays.toDouble();
    final spanDays = (eDay.difference(sDay).inDays + 1).clamp(1, totalDays).toDouble();
    final barLeft = (startOffset * pxPerDay).clamp(0.0, trackW - 8);
    final barWidth = (spanDays * pxPerDay).clamp(24.0, (trackW - barLeft).clamp(24.0, trackW));
    final color = _hex(p.colorHex);

    return InkWell(
      onTap: () => _openItemDetailDialog(item),
      child: SizedBox(
        height: 36,
        child: Row(
          children: [
            SizedBox(
              width: 210,
              child: Padding(
                padding: const EdgeInsets.only(right: 10),
                child: Column(
                  mainAxisAlignment: MainAxisAlignment.center,
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      item.organization.isNotEmpty ? '${item.organization} — ${item.title}' : item.title,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 12, fontWeight: FontWeight.w600),
                    ),
                    Text(p.title.isNotEmpty ? p.title : p.phaseLabel, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.dim.copyWith(fontSize: 10)),
                  ],
                ),
              ),
            ),
            SizedBox(
              width: trackW,
              height: 36,
              child: Stack(
                children: [
                  Positioned(
                    left: todayX,
                    top: 0,
                    bottom: 0,
                    child: Container(width: 1.5, color: HudColors.teal.withValues(alpha: 0.55)),
                  ),
                  Positioned(
                    left: barLeft,
                    top: 7,
                    width: barWidth,
                    height: 22,
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 6),
                      alignment: Alignment.centerLeft,
                      decoration: BoxDecoration(
                        color: color.withValues(alpha: p.status == 'done' ? 0.22 : 0.36),
                        borderRadius: HudRadius.small,
                        border: Border.all(color: color),
                      ),
                      child: Text(
                        '${p.phaseLabel} (${_fmtShort(sDay)}${p.endAt != null ? '–${_fmtShort(eDay)}' : ''})',
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                        style: TextStyle(fontSize: 10, fontWeight: FontWeight.w600, color: color),
                      ),
                    ),
                  ),
                ],
              ),
            ),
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

  Future<void> _openItemDialog({TrackedItemModel? existing}) async {
    final titleCtrl = TextEditingController(text: existing?.title ?? '');
    final orgCtrl = TextEditingController(text: existing?.organization ?? '');
    final locCtrl = TextEditingController(text: existing?.location ?? '');
    final urlCtrl = TextEditingController(text: existing?.url ?? '');
    final salaryCtrl = TextEditingController(text: existing?.metadata['salary']?.toString() ?? '');
    final cvCtrl = TextEditingController(text: existing?.metadata['cv']?.toString() ?? '');
    var kind = existing?.kind ?? c.selectedKind;
    final defaultPhase = c.templatesForKind.isNotEmpty ? c.templatesForKind.first.slug : 'applied';
    var startDate = DateTime.now();
    DateTime? endDate = DateTime.now().add(const Duration(days: 7));

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setD) => AlertDialog(
          title: Text(existing == null ? 'New ${trackedKindLabels[kind] ?? 'Item'}' : 'Edit "${existing.title}"'),
          content: SizedBox(
            width: 460,
            child: SingleChildScrollView(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  DropdownButtonFormField<String>(
                    initialValue: kind,
                    decoration: const InputDecoration(labelText: 'Category'),
                    items: [for (final e in trackedKindLabels.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
                    onChanged: (v) => setD(() => kind = v ?? kind),
                  ),
                  const SizedBox(height: 8),
                  TextField(
                    controller: titleCtrl,
                    autofocus: true,
                    decoration: InputDecoration(labelText: kind == 'job_application' ? 'Role / Position *' : 'Title *'),
                  ),
                  const SizedBox(height: 8),
                  TextField(
                    controller: orgCtrl,
                    decoration: InputDecoration(labelText: kind == 'job_application' ? 'Company / Organization' : 'Organization / Place'),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(child: TextField(controller: locCtrl, decoration: const InputDecoration(labelText: 'Location / Remote'))),
                      if (kind == 'job_application') ...[
                        const SizedBox(width: 8),
                        Expanded(child: TextField(controller: salaryCtrl, decoration: const InputDecoration(labelText: 'Salary / Range'))),
                      ],
                    ],
                  ),
                  if (kind == 'job_application') ...[
                    const SizedBox(height: 8),
                    TextField(controller: cvCtrl, decoration: const InputDecoration(labelText: 'CV Version used (e.g. cv_ml_v3.pdf)')),
                  ],
                  const SizedBox(height: 8),
                  TextField(controller: urlCtrl, decoration: const InputDecoration(labelText: 'Link / URL')),
                  if (existing == null) ...[
                    const SizedBox(height: 10),
                    Row(
                      children: [
                        Expanded(
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.event_rounded, size: 15),
                            label: Text('Start: ${_fmtShort(startDate)}'),
                            onPressed: () async {
                              final picked = await showDatePicker(
                                context: context,
                                initialDate: startDate,
                                firstDate: DateTime(2020),
                                lastDate: DateTime(2035),
                              );
                              if (picked != null) setD(() => startDate = picked);
                            },
                          ),
                        ),
                        const SizedBox(width: 8),
                        Expanded(
                          child: OutlinedButton.icon(
                            icon: const Icon(Icons.flag_outlined, size: 15),
                            label: Text('End: ${endDate == null ? 'None' : _fmtShort(endDate!)}'),
                            onPressed: () async {
                              final picked = await showDatePicker(
                                context: context,
                                initialDate: endDate ?? startDate.add(const Duration(days: 7)),
                                firstDate: startDate,
                                lastDate: DateTime(2035),
                              );
                              if (picked != null) setD(() => endDate = picked);
                            },
                          ),
                        ),
                      ],
                    ),
                  ],
                ],
              ),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: Text(existing == null ? 'Create' : 'Save')),
          ],
        ),
      ),
    );

    if (ok == true && titleCtrl.text.trim().isNotEmpty) {
      final meta = <String, dynamic>{
        if (existing != null) ...existing.metadata,
        if (salaryCtrl.text.trim().isNotEmpty) 'salary': salaryCtrl.text.trim(),
        if (cvCtrl.text.trim().isNotEmpty) 'cv': cvCtrl.text.trim(),
      };
      if (existing == null) {
        await c.createItem({
          'kind': kind,
          'title': titleCtrl.text.trim(),
          'organization': orgCtrl.text.trim(),
          'location': locCtrl.text.trim(),
          'url': urlCtrl.text.trim(),
          'metadata': meta,
          'initial_phase_type': defaultPhase,
          'initial_phase_start_at': startDate.toUtc().toIso8601String(),
          if (endDate != null) 'initial_phase_end_at': endDate!.toUtc().toIso8601String(),
          'initial_phase_all_day': true,
        });
      } else {
        await c.updateItem(existing.id, {
          'kind': kind,
          'title': titleCtrl.text.trim(),
          'organization': orgCtrl.text.trim(),
          'location': locCtrl.text.trim(),
          'url': urlCtrl.text.trim(),
          'metadata': meta,
        });
      }
    }

    titleCtrl.dispose();
    orgCtrl.dispose();
    locCtrl.dispose();
    urlCtrl.dispose();
    salaryCtrl.dispose();
    cvCtrl.dispose();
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
            label: const Text('Advance Phase'),
            onPressed: () {
              Navigator.pop(ctx);
              final next = c.templatesForKind.where((t) => t.slug != item.currentPhaseType).firstOrNull;
              if (next != null) _openAdvanceDialog(item, next.slug, next.label);
            },
          ),
        ],
      ),
    );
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
      builder: (ctx) => StatefulBuilder(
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
    titleCtrl.dispose();
    noteCtrl.dispose();
    locCtrl.dispose();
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

  Future<void> _openManagePhasesDialog() async {
    const palette = ['#2DD4BF', '#62B8F5', '#A78BFA', '#F2B84B', '#52CC7E', '#F4737C', '#F472B6'];
    final labelCtrl = TextEditingController();
    var chosenColor = palette.first;
    var isTerminal = false;
    await showDialog<void>(
      context: context,
      builder: (ctx) => ListenableBuilder(
        listenable: c,
        builder: (context, _) => StatefulBuilder(
          builder: (context, setD) => AlertDialog(
            title: Text('Phases for ${trackedKindLabels[c.selectedKind]}'),
            content: SizedBox(
              width: 420,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (final t in c.templatesForKind)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Row(
                          children: [
                            Container(width: 10, height: 10, decoration: BoxDecoration(color: _hex(t.colorHex), shape: BoxShape.circle)),
                            const SizedBox(width: 8),
                            Expanded(child: Text(t.label, style: HudText.body)),
                            if (t.isTerminal) HudBadge('Final', color: HudColors.steel),
                            if (!t.isDefault)
                              HudIconButton(
                                icon: Icons.delete_outline_rounded,
                                tooltip: 'Delete phase',
                                color: HudColors.red,
                                onTap: () => c.deleteTemplate(t.id),
                              ),
                          ],
                        ),
                      ),
                    const Divider(height: 18),
                    TextField(controller: labelCtrl, decoration: const InputDecoration(hintText: 'e.g. Take-Home Task, Final Panel')),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      children: [
                        for (final hex in palette)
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
                  await c.createTemplate(c.selectedKind, lbl, chosenColor, c.templatesForKind.length, isTerminal: isTerminal);
                  labelCtrl.clear();
                },
                child: const Text('Add Phase'),
              ),
            ],
          ),
        ),
      ),
    );
    labelCtrl.dispose();
  }
}
