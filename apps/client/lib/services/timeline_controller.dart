import 'package:flutter/foundation.dart';
import 'package:personal_ai_assistant_apps/models/timeline.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';

/// State controller for Job Applications, multi-phase Date Ranges, Gantt, and the Unified Calendar.
class TimelineController extends ChangeNotifier {
  final PlannerRequest _request;

  bool isLoading = false;
  String? error;
  String? notice;

  String selectedKind = 'job_application';
  String searchQuery = '';
  String? filterStatus;
  String? filterPhase;
  String? filterPriority;
  List<PhaseTemplateModel> templates = [];
  List<TrackedItemModel> items = [];
  TimelineMetricsModel metrics = const TimelineMetricsModel();

  DateTime focusedMonth = DateTime(DateTime.now().year, DateTime.now().month, 1);
  DateTime selectedDay = DateTime(DateTime.now().year, DateTime.now().month, DateTime.now().day);
  String calendarMode = 'month'; // month | week | agenda
  String ganttZoom = 'week'; // day | week | month
  bool includeCompletedMovies = false;

  Set<String> enabledSources = {
    'job_phase',
    'movie_release',
    'season_release',
    'entertainment_reminder',
    'reminder',
    'todo',
    'agent_task',
    'google_event',
  };

  List<CalendarEventModel> calendarEvents = [];
  Map<String, int> calendarCounts = {};
  List<String> calendarWarnings = [];

  bool _disposed = false;

  TimelineController(this._request);

  List<PhaseTemplateModel> templatesOfKind(String kind) =>
      templates.where((t) => t.kind == kind).toList()
        ..sort((a, b) => a.sortOrder.compareTo(b.sortOrder));

  List<PhaseTemplateModel> get templatesForKind => templatesOfKind(selectedKind);

  bool get hasActiveFilters =>
      searchQuery.trim().isNotEmpty ||
      (filterStatus != null && filterStatus!.isNotEmpty) ||
      (filterPhase != null && filterPhase!.isNotEmpty) ||
      (filterPriority != null && filterPriority!.isNotEmpty);

  void setFilters({
    String? query,
    String? status,
    bool clearStatus = false,
    String? phase,
    bool clearPhase = false,
    String? priority,
    bool clearPriority = false,
  }) {
    if (query != null) searchQuery = query;
    if (clearStatus) {
      filterStatus = null;
    } else if (status != null) {
      filterStatus = status;
    }
    if (clearPhase) {
      filterPhase = null;
    } else if (phase != null) {
      filterPhase = phase;
    }
    if (clearPriority) {
      filterPriority = null;
    } else if (priority != null) {
      filterPriority = priority;
    }
    _notify();
  }

  void clearFilters() {
    searchQuery = '';
    filterStatus = null;
    filterPhase = null;
    filterPriority = null;
    _notify();
  }

  List<TrackedItemModel> get filteredItems {
    final q = searchQuery.trim().toLowerCase();
    return items.where((item) {
      if (filterStatus != null && item.overallStatus != filterStatus) return false;
      if (filterPhase != null && item.currentPhaseType != filterPhase) return false;
      if (filterPriority != null && item.priority.toLowerCase() != filterPriority!.toLowerCase()) return false;
      if (q.isNotEmpty) {
        final hay = [
          item.title,
          item.organization,
          item.location,
          item.currentPhaseLabel ?? '',
          item.metadata.values.join(' '),
          for (final p in item.phases) '${p.title} ${p.phaseLabel} ${p.outcomeNote} ${p.locationOrLink}',
        ].join(' ').toLowerCase();
        if (!hay.contains(q)) return false;
      }
      return true;
    }).toList();
  }

  List<CalendarEventModel> get filteredCalendarEvents {
    final q = searchQuery.trim().toLowerCase();
    return calendarEvents.where((ev) {
      if (q.isNotEmpty) {
        final hay = '${ev.title} ${ev.subtitle} ${ev.source} ${ev.status}'.toLowerCase();
        if (!hay.contains(q)) return false;
      }
      return true;
    }).toList();
  }

  Future<void> refreshAll() async {
    isLoading = true;
    error = null;
    _notify();
    try {
      final results = await Future.wait([
        _request('GET', 'timeline/templates'),
        _request('GET', Uri(path: 'timeline/items', queryParameters: {'kind': selectedKind}).toString()),
        _request('GET', Uri(path: 'timeline/metrics', queryParameters: {'kind': selectedKind}).toString()),
      ]);
      if (_disposed) return;
      templates = [
        for (final x in results[0] as List<dynamic>)
          PhaseTemplateModel.fromJson(x as Map<String, dynamic>),
      ];
      items = [
        for (final x in results[1] as List<dynamic>)
          TrackedItemModel.fromJson(x as Map<String, dynamic>),
      ];
      metrics = TimelineMetricsModel.fromJson(results[2] as Map<String, dynamic>);
      await fetchCalendar();
    } catch (e) {
      error = 'Could not load timeline & calendar: $e';
    } finally {
      isLoading = false;
      _notify();
    }
  }

  Future<void> setKind(String kind) async {
    if (selectedKind == kind) return;
    selectedKind = kind;
    filterPhase = null;
    await refreshAll();
  }

  Future<void> fetchCalendar() async {
    final start = DateTime.utc(focusedMonth.year, focusedMonth.month, 1).subtract(const Duration(days: 7));
    final end = DateTime.utc(focusedMonth.year, focusedMonth.month + 1, 1).add(const Duration(days: 14));
    final srcParam = enabledSources.isEmpty ? 'job_phase' : enabledSources.join(',');
    try {
      final path = Uri(
        path: 'timeline/calendar',
        queryParameters: {
          'start': start.toIso8601String(),
          'end': end.toIso8601String(),
          'sources': srcParam,
          if (includeCompletedMovies) 'include_completed_movies': 'true',
        },
      ).toString();
      final res = await _request('GET', path) as Map<String, dynamic>;
      if (_disposed) return;
      calendarEvents = [
        for (final e in res['items'] as List<dynamic>? ?? const [])
          CalendarEventModel.fromJson(e as Map<String, dynamic>),
      ];
      final rawCounts = res['counts_by_source'] as Map<String, dynamic>? ?? const {};
      calendarCounts = {for (final e in rawCounts.entries) e.key: (e.value as num).toInt()};
      calendarWarnings = [for (final w in res['warnings'] as List<dynamic>? ?? const []) w.toString()];
    } catch (e) {
      error = 'Could not load calendar events: $e';
    }
    _notify();
  }

  Future<void> toggleSource(String source) async {
    if (enabledSources.contains(source)) {
      if (enabledSources.length > 1) enabledSources.remove(source);
    } else {
      enabledSources.add(source);
    }
    _notify();
    await fetchCalendar();
  }

  Future<void> toggleCompletedMovies(bool value) async {
    includeCompletedMovies = value;
    _notify();
    await fetchCalendar();
  }

  Future<void> shiftMonth(int delta) async {
    focusedMonth = DateTime(focusedMonth.year, focusedMonth.month + delta, 1);
    _notify();
    await fetchCalendar();
  }

  void selectDay(DateTime day) {
    selectedDay = DateTime(day.year, day.month, day.day);
    _notify();
  }

  Future<void> goToday() async {
    final now = DateTime.now();
    focusedMonth = DateTime(now.year, now.month, 1);
    selectedDay = DateTime(now.year, now.month, now.day);
    _notify();
    await fetchCalendar();
  }

  Future<TrackedItemModel?> getItemById(String itemId) async {
    try {
      final res = await _request('GET', 'timeline/items/$itemId') as Map<String, dynamic>;
      return TrackedItemModel.fromJson(res);
    } catch (e) {
      error = 'Could not load item: $e';
      _notify();
      return null;
    }
  }

  Future<TrackedItemModel?> createItem(Map<String, dynamic> body) async {
    try {
      final res = await _request('POST', 'timeline/items', body: body) as Map<String, dynamic>;
      final created = TrackedItemModel.fromJson(res);
      notice = 'Added "${created.title}".';
      await refreshAll();
      return created;
    } catch (e) {
      error = 'Could not create item: $e';
      _notify();
      return null;
    }
  }

  Future<void> updateItem(String itemId, Map<String, dynamic> body) async {
    try {
      await _request('PATCH', 'timeline/items/$itemId', body: body);
      notice = 'Saved changes.';
      await refreshAll();
    } catch (e) {
      error = 'Could not update item: $e';
      _notify();
    }
  }

  Future<void> deleteItem(String itemId) async {
    try {
      await _request('DELETE', 'timeline/items/$itemId');
      notice = 'Deleted item.';
      await refreshAll();
    } catch (e) {
      error = 'Could not delete item: $e';
      _notify();
    }
  }

  Future<void> addPhase(String itemId, Map<String, dynamic> body, {bool refresh = true}) async {
    try {
      await _request('POST', 'timeline/items/$itemId/phases', body: body);
      if (refresh) {
        notice = 'Added phase.';
        await refreshAll();
      }
    } catch (e) {
      error = 'Could not add phase: $e';
      _notify();
    }
  }

  Future<void> updatePhase(String phaseId, Map<String, dynamic> body) async {
    try {
      await _request('PATCH', 'timeline/phases/$phaseId', body: body);
      notice = 'Updated phase.';
      await refreshAll();
    } catch (e) {
      error = 'Could not update phase: $e';
      _notify();
    }
  }

  Future<void> deletePhase(String phaseId) async {
    try {
      await _request('DELETE', 'timeline/phases/$phaseId');
      await refreshAll();
    } catch (e) {
      error = 'Could not delete phase: $e';
      _notify();
    }
  }

  Future<void> advancePhase(String itemId, Map<String, dynamic> body) async {
    try {
      await _request('POST', 'timeline/items/$itemId/advance', body: body);
      notice = 'Moved to "${body['to_phase_type']}".';
      await refreshAll();
    } catch (e) {
      error = 'Could not move phase: $e';
      _notify();
    }
  }

  Future<void> createTemplate(String kind, String label, String colorHex, int sortOrder, {bool isTerminal = false}) async {
    try {
      await _request('POST', 'timeline/templates', body: {
        'kind': kind,
        'label': label,
        'color_hex': colorHex,
        'sort_order': sortOrder,
        'is_terminal': isTerminal,
      });
      notice = 'Added phase "$label".';
      await refreshAll();
    } catch (e) {
      error = 'Could not add phase: $e';
      _notify();
    }
  }

  Future<void> updateTemplate(
    String templateId, {
    String? label,
    String? colorHex,
    int? sortOrder,
    bool? isTerminal,
  }) async {
    try {
      await _request('PATCH', 'timeline/templates/$templateId', body: {
        'label': ?label,
        'color_hex': ?colorHex,
        'sort_order': ?sortOrder,
        'is_terminal': ?isTerminal,
      });
      notice = 'Updated phase.';
      await refreshAll();
    } catch (e) {
      error = 'Could not update phase: $e';
      _notify();
    }
  }

  Future<void> swapTemplateOrder(PhaseTemplateModel a, PhaseTemplateModel b) async {
    try {
      await Future.wait([
        _request('PATCH', 'timeline/templates/${a.id}', body: {'sort_order': b.sortOrder}),
        _request('PATCH', 'timeline/templates/${b.id}', body: {'sort_order': a.sortOrder}),
      ]);
      await refreshAll();
    } catch (e) {
      error = 'Could not reorder phases: $e';
      _notify();
    }
  }

  Future<void> deleteTemplate(String templateId) async {
    try {
      await _request('DELETE', 'timeline/templates/$templateId');
      await refreshAll();
    } catch (e) {
      error = 'Could not delete phase: $e';
      _notify();
    }
  }

  // Inline Reminder & To-Do editing from Unified Calendar
  Future<Map<String, dynamic>?> getReminder(String id) async {
    try {
      return await _request('GET', 'reminders/$id') as Map<String, dynamic>;
    } catch (e) {
      error = 'Could not load reminder: $e';
      _notify();
      return null;
    }
  }

  Future<bool> createReminder(Map<String, dynamic> body) async {
    try {
      await _request('POST', 'reminders', body: body);
      notice = 'Added reminder.';
      await fetchCalendar();
      return true;
    } catch (e) {
      error = 'Could not create reminder: $e';
      _notify();
      return false;
    }
  }

  Future<bool> updateReminder(String id, Map<String, dynamic> body) async {
    try {
      await _request('PATCH', 'reminders/$id', body: body);
      notice = 'Updated reminder.';
      await fetchCalendar();
      return true;
    } catch (e) {
      error = 'Could not update reminder: $e';
      _notify();
      return false;
    }
  }

  Future<bool> deleteReminder(String id) async {
    try {
      await _request('DELETE', 'reminders/$id');
      notice = 'Deleted reminder.';
      await fetchCalendar();
      return true;
    } catch (e) {
      error = 'Could not delete reminder: $e';
      _notify();
      return false;
    }
  }

  Future<Map<String, dynamic>?> getTodo(String id) async {
    try {
      return await _request('GET', 'todos/$id') as Map<String, dynamic>;
    } catch (e) {
      error = 'Could not load to-do: $e';
      _notify();
      return null;
    }
  }

  Future<bool> updateTodo(String id, Map<String, dynamic> body) async {
    try {
      await _request('PATCH', 'todos/$id', body: body);
      notice = 'Updated to-do.';
      await fetchCalendar();
      return true;
    } catch (e) {
      error = 'Could not update to-do: $e';
      _notify();
      return false;
    }
  }

  Future<bool> completeTodo(String id) async {
    try {
      await _request('POST', 'todos/$id/complete');
      notice = 'Marked to-do done.';
      await fetchCalendar();
      return true;
    } catch (e) {
      error = 'Could not complete to-do: $e';
      _notify();
      return false;
    }
  }

  Future<bool> deleteTodo(String id) async {
    try {
      await _request('DELETE', 'todos/$id');
      notice = 'Deleted to-do.';
      await fetchCalendar();
      return true;
    } catch (e) {
      error = 'Could not delete to-do: $e';
      _notify();
      return false;
    }
  }

  // Calendar Sync (.ics + Google Calendar)
  Future<Map<String, dynamic>?> getCalendarSyncStatus() async {
    try {
      return await _request('GET', 'calendar/google/status') as Map<String, dynamic>;
    } catch (e) {
      error = 'Could not read sync status: $e';
      _notify();
      return null;
    }
  }

  Future<String?> rotateIcsToken() async {
    try {
      final res = await _request('POST', 'calendar/ics/token') as Map<String, dynamic>;
      notice = 'Generated a new .ics calendar feed link.';
      _notify();
      return res['feed_path'] as String?;
    } catch (e) {
      error = 'Could not create .ics feed: $e';
      _notify();
      return null;
    }
  }

  Future<String?> syncGoogleNow() async {
    try {
      final res = await _request('POST', 'calendar/google/sync') as Map<String, dynamic>;
      final msg = 'Synced Google Calendar (pushed ${res['pushed'] ?? 0}, pulled ${res['pulled'] ?? 0}).';
      notice = msg;
      await refreshAll();
      return msg;
    } catch (e) {
      error = 'Google Calendar sync failed: $e';
      _notify();
      return null;
    }
  }

  Future<String?> startGoogleConnect() async {
    try {
      final res = await _request('POST', 'calendar/google/connect') as Map<String, dynamic>;
      return res['auth_url'] as String?;
    } catch (e) {
      error = 'Could not start Google OAuth: $e';
      _notify();
      return null;
    }
  }

  Future<void> disconnectGoogle() async {
    try {
      await _request('POST', 'calendar/google/disconnect');
      notice = 'Disconnected Google Calendar.';
      await refreshAll();
    } catch (e) {
      error = 'Could not disconnect: $e';
      _notify();
    }
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
