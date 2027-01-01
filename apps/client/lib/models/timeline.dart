/// Typed Flutter models for Job Applications, multi-phase Date Ranges, and the Unified Calendar.
library;

const Map<String, String> trackedKindLabels = {
  'job_application': 'Jobs',
  'exam': 'Exams',
  'project': 'Projects',
  'trip': 'Trips',
  'subscription': 'Subscriptions',
  'other': 'Other',
};

const Map<String, String> trackedStatusLabels = {
  'active': 'Active',
  'waiting': 'Waiting',
  'offer': 'Offer',
  'accepted': 'Accepted',
  'rejected': 'Rejected',
  'withdrawn': 'Withdrawn',
  'completed': 'Completed',
  'archived': 'Archived',
};

const Map<String, String> calendarSourceLabels = {
  'job_phase': 'Jobs & Ranges',
  'movie_release': 'Movies',
  'season_release': 'Seasons',
  'entertainment_reminder': 'Watch Reminders',
  'reminder': 'Reminders',
  'todo': 'To-Dos',
  'agent_task': 'Task Queue',
  'google_event': 'Google Calendar',
};

const Map<String, String> calendarSourceColors = {
  'job_phase': '#2DD4BF',
  'movie_release': '#A78BFA',
  'season_release': '#C084FC',
  'entertainment_reminder': '#E879F9',
  'reminder': '#F2B84B',
  'todo': '#62B8F5',
  'agent_task': '#52CC7E',
  'google_event': '#F4737C',
};

DateTime? _parseIso(dynamic raw) {
  if (raw == null) return null;
  final s = raw.toString().trim();
  if (s.isEmpty) return null;
  return DateTime.tryParse(s)?.toLocal();
}

class PhaseTemplateModel {
  final String id;
  final String kind;
  final String slug;
  final String label;
  final String colorHex;
  final int sortOrder;
  final bool isTerminal;
  final bool isDefault;

  const PhaseTemplateModel({
    required this.id,
    required this.kind,
    required this.slug,
    required this.label,
    this.colorHex = '#2DD4BF',
    this.sortOrder = 0,
    this.isTerminal = false,
    this.isDefault = false,
  });

  factory PhaseTemplateModel.fromJson(Map<String, dynamic> j) => PhaseTemplateModel(
        id: j['id'] as String? ?? '',
        kind: j['kind'] as String? ?? 'job_application',
        slug: j['slug'] as String? ?? '',
        label: j['label'] as String? ?? '',
        colorHex: j['color_hex'] as String? ?? '#2DD4BF',
        sortOrder: (j['sort_order'] as num?)?.toInt() ?? 0,
        isTerminal: j['is_terminal'] as bool? ?? false,
        isDefault: j['is_default'] as bool? ?? false,
      );
}

class ItemPhaseModel {
  final String id;
  final String itemId;
  final String phaseType;
  final String phaseLabel;
  final String colorHex;
  final String title;
  final DateTime startAt;
  final DateTime? endAt;
  final bool allDay;
  final String status;
  final int sortOrder;
  final String outcomeNote;
  final String locationOrLink;
  final String? calendarEventId;

  const ItemPhaseModel({
    required this.id,
    required this.itemId,
    required this.phaseType,
    this.phaseLabel = '',
    this.colorHex = '#2DD4BF',
    this.title = '',
    required this.startAt,
    this.endAt,
    this.allDay = false,
    this.status = 'active',
    this.sortOrder = 0,
    this.outcomeNote = '',
    this.locationOrLink = '',
    this.calendarEventId,
  });

  factory ItemPhaseModel.fromJson(Map<String, dynamic> j) => ItemPhaseModel(
        id: j['id'] as String? ?? '',
        itemId: j['item_id'] as String? ?? '',
        phaseType: j['phase_type'] as String? ?? '',
        phaseLabel: j['phase_label'] as String? ?? '',
        colorHex: j['color_hex'] as String? ?? '#2DD4BF',
        title: j['title'] as String? ?? '',
        startAt: _parseIso(j['start_at']) ?? DateTime.now(),
        endAt: _parseIso(j['end_at']),
        allDay: j['all_day'] as bool? ?? false,
        status: j['status'] as String? ?? 'active',
        sortOrder: (j['sort_order'] as num?)?.toInt() ?? 0,
        outcomeNote: j['outcome_note'] as String? ?? '',
        locationOrLink: j['location_or_link'] as String? ?? '',
        calendarEventId: j['calendar_event_id'] as String?,
      );
}

class TrackedItemModel {
  final String id;
  final String kind;
  final String title;
  final String organization;
  final String url;
  final String location;
  final String overallStatus;
  final String priority;
  final String? startDate;
  final String? endDate;
  final String? noteId;
  final Map<String, dynamic> metadata;
  final String? currentPhaseType;
  final String? currentPhaseLabel;
  final String currentPhaseColor;
  final DateTime? nextDeadline;
  final int? daysRemaining;
  final int phaseCount;
  final List<ItemPhaseModel> phases;

  const TrackedItemModel({
    required this.id,
    required this.kind,
    required this.title,
    this.organization = '',
    this.url = '',
    this.location = '',
    this.overallStatus = 'active',
    this.priority = 'normal',
    this.startDate,
    this.endDate,
    this.noteId,
    this.metadata = const {},
    this.currentPhaseType,
    this.currentPhaseLabel,
    this.currentPhaseColor = '#2DD4BF',
    this.nextDeadline,
    this.daysRemaining,
    this.phaseCount = 0,
    this.phases = const [],
  });

  factory TrackedItemModel.fromJson(Map<String, dynamic> j) => TrackedItemModel(
        id: j['id'] as String? ?? '',
        kind: j['kind'] as String? ?? 'job_application',
        title: j['title'] as String? ?? '',
        organization: j['organization'] as String? ?? '',
        url: j['url'] as String? ?? '',
        location: j['location'] as String? ?? '',
        overallStatus: j['overall_status'] as String? ?? 'active',
        priority: j['priority'] as String? ?? 'normal',
        startDate: j['start_date'] as String?,
        endDate: j['end_date'] as String?,
        noteId: j['note_id'] as String?,
        metadata: (j['metadata'] as Map<String, dynamic>?) ?? const {},
        currentPhaseType: j['current_phase_type'] as String?,
        currentPhaseLabel: j['current_phase_label'] as String?,
        currentPhaseColor: j['current_phase_color'] as String? ?? '#2DD4BF',
        nextDeadline: _parseIso(j['next_deadline']),
        daysRemaining: (j['days_remaining'] as num?)?.toInt(),
        phaseCount: (j['phase_count'] as num?)?.toInt() ?? 0,
        phases: [
          for (final p in j['phases'] as List<dynamic>? ?? const [])
            ItemPhaseModel.fromJson(p as Map<String, dynamic>),
        ],
      );
}

class CalendarEventModel {
  final String id;
  final String source;
  final String sourceId;
  final String title;
  final String subtitle;
  final DateTime startAt;
  final DateTime? endAt;
  final bool allDay;
  final String colorHex;
  final String status;
  final bool isRange;
  final bool isOverdue;
  final String deepLinkTab;
  final String deepLinkId;

  const CalendarEventModel({
    required this.id,
    required this.source,
    required this.sourceId,
    required this.title,
    this.subtitle = '',
    required this.startAt,
    this.endAt,
    this.allDay = false,
    this.colorHex = '#2DD4BF',
    this.status = '',
    this.isRange = false,
    this.isOverdue = false,
    this.deepLinkTab = '',
    this.deepLinkId = '',
  });

  bool occursOnDate(DateTime day) {
    final d = DateTime(day.year, day.month, day.day);
    final s = DateTime(startAt.year, startAt.month, startAt.day);
    final e = endAt == null ? s : DateTime(endAt!.year, endAt!.month, endAt!.day);
    return !d.isBefore(s) && !d.isAfter(e);
  }

  factory CalendarEventModel.fromJson(Map<String, dynamic> j) => CalendarEventModel(
        id: j['id'] as String? ?? '',
        source: j['source'] as String? ?? 'reminder',
        sourceId: j['source_id'] as String? ?? '',
        title: j['title'] as String? ?? '',
        subtitle: j['subtitle'] as String? ?? '',
        startAt: _parseIso(j['start_at']) ?? DateTime.now(),
        endAt: _parseIso(j['end_at']),
        allDay: j['all_day'] as bool? ?? false,
        colorHex: j['color_hex'] as String? ?? '#2DD4BF',
        status: j['status'] as String? ?? '',
        isRange: j['is_range'] as bool? ?? false,
        isOverdue: j['is_overdue'] as bool? ?? false,
        deepLinkTab: j['deep_link_tab'] as String? ?? '',
        deepLinkId: j['deep_link_id'] as String? ?? '',
      );
}

class FunnelStepModel {
  final String slug;
  final String label;
  final String colorHex;
  final int reachedCount;
  final int currentCount;
  final double? conversionPct;

  const FunnelStepModel({
    required this.slug,
    required this.label,
    required this.colorHex,
    required this.reachedCount,
    required this.currentCount,
    this.conversionPct,
  });

  factory FunnelStepModel.fromJson(Map<String, dynamic> j) => FunnelStepModel(
        slug: j['slug'] as String? ?? '',
        label: j['label'] as String? ?? '',
        colorHex: j['color_hex'] as String? ?? '#2DD4BF',
        reachedCount: (j['reached_count'] as num?)?.toInt() ?? 0,
        currentCount: (j['current_count'] as num?)?.toInt() ?? 0,
        conversionPct: (j['conversion_pct'] as num?)?.toDouble(),
      );
}

class TimelineMetricsModel {
  final String? kind;
  final int totalItems;
  final int totalActive;
  final int waitingResponse;
  final int offers;
  final int interviewsThisWeek;
  final int deadlinesNext7d;
  final int overdueCount;
  final double? responseRatePct;
  final List<FunnelStepModel> funnelSteps;
  final List<CalendarEventModel> upcomingDeadlines;

  const TimelineMetricsModel({
    this.kind,
    this.totalItems = 0,
    this.totalActive = 0,
    this.waitingResponse = 0,
    this.offers = 0,
    this.interviewsThisWeek = 0,
    this.deadlinesNext7d = 0,
    this.overdueCount = 0,
    this.responseRatePct,
    this.funnelSteps = const [],
    this.upcomingDeadlines = const [],
  });

  factory TimelineMetricsModel.fromJson(Map<String, dynamic> j) => TimelineMetricsModel(
        kind: j['kind'] as String?,
        totalItems: (j['total_items'] as num?)?.toInt() ?? 0,
        totalActive: (j['total_active'] as num?)?.toInt() ?? 0,
        waitingResponse: (j['waiting_response'] as num?)?.toInt() ?? 0,
        offers: (j['offers'] as num?)?.toInt() ?? 0,
        interviewsThisWeek: (j['interviews_this_week'] as num?)?.toInt() ?? 0,
        deadlinesNext7d: (j['deadlines_next_7d'] as num?)?.toInt() ?? 0,
        overdueCount: (j['overdue_count'] as num?)?.toInt() ?? 0,
        responseRatePct: (j['response_rate_pct'] as num?)?.toDouble(),
        funnelSteps: [
          for (final s in j['funnel_steps'] as List<dynamic>? ?? const [])
            FunnelStepModel.fromJson(s as Map<String, dynamic>),
        ],
        upcomingDeadlines: [
          for (final e in j['upcoming_deadlines'] as List<dynamic>? ?? const [])
            CalendarEventModel.fromJson(e as Map<String, dynamic>),
        ],
      );
}
