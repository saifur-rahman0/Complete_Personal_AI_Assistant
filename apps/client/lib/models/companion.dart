class CharacterProfileItem {
  final String name;
  final String personaTagline;
  final double warmth;
  final double playfulness;
  final bool proactiveEnabled;
  final bool awarenessEnabled;
  final bool cameraAwarenessEnabled;

  /// The assistant may turn the Screen switch on by itself when it wants to look.
  final bool screenAutoEnabled;

  /// Ask before every chat message instead of only before the first one of a voice conversation.
  final bool confirmEveryMessage;
  final int minCheckinGapMinutes;
  final double longSessionAlertHours;
  final String mood;
  final String customPersona;
  final double bondLevel;
  final int interactionCount;
  final String userStyleNotes;
  final List<String> adaptedTraits;

  const CharacterProfileItem({
    this.name = 'Jarvis',
    this.personaTagline = 'A warm, observant companion living inside your workstation.',
    this.warmth = 0.85,
    this.playfulness = 0.65,
    this.proactiveEnabled = true,
    this.awarenessEnabled = true,
    this.cameraAwarenessEnabled = false,
    this.screenAutoEnabled = true,
    this.confirmEveryMessage = false,
    this.minCheckinGapMinutes = 12,
    this.longSessionAlertHours = 3.0,
    this.mood = 'calm',
    this.customPersona = '',
    this.bondLevel = 0.2,
    this.interactionCount = 0,
    this.userStyleNotes = '',
    this.adaptedTraits = const [],
  });

  factory CharacterProfileItem.fromJson(Map<String, dynamic> json) {
    return CharacterProfileItem(
      name: json['name'] as String? ?? 'Jarvis',
      personaTagline: json['persona_tagline'] as String? ??
          'A warm, observant companion living inside your workstation.',
      warmth: (json['warmth'] as num?)?.toDouble() ?? 0.85,
      playfulness: (json['playfulness'] as num?)?.toDouble() ?? 0.65,
      proactiveEnabled: json['proactive_enabled'] as bool? ?? true,
      awarenessEnabled: json['awareness_enabled'] as bool? ?? true,
      cameraAwarenessEnabled: json['camera_awareness_enabled'] as bool? ?? false,
      screenAutoEnabled: json['screen_auto_enabled'] as bool? ?? true,
      confirmEveryMessage: json['confirm_every_message'] as bool? ?? false,
      minCheckinGapMinutes: (json['min_checkin_gap_minutes'] as num?)?.toInt() ?? 12,
      longSessionAlertHours: (json['long_session_alert_hours'] as num?)?.toDouble() ?? 3.0,
      mood: json['mood'] as String? ?? 'calm',
      customPersona: json['custom_persona'] as String? ?? '',
      bondLevel: (json['bond_level'] as num?)?.toDouble() ?? 0.2,
      interactionCount: (json['interaction_count'] as num?)?.toInt() ?? 0,
      userStyleNotes: json['user_style_notes'] as String? ?? '',
      adaptedTraits: (json['adapted_traits'] as List<dynamic>? ?? const []).map((e) => e.toString()).toList(),
    );
  }
}

class AgentWorkerItem {
  final String role;
  final String label;
  final String state;
  final String? currentTaskId;
  final String? currentTaskTitle;
  final int queuedCount;
  final int completedCount;
  final String? lastSummary;

  const AgentWorkerItem({
    required this.role,
    required this.label,
    required this.state,
    this.currentTaskId,
    this.currentTaskTitle,
    this.queuedCount = 0,
    this.completedCount = 0,
    this.lastSummary,
  });

  factory AgentWorkerItem.fromJson(Map<String, dynamic> json) {
    return AgentWorkerItem(
      role: json['role'] as String? ?? 'file_agent',
      label: json['label'] as String? ?? 'Worker Agent',
      state: json['state'] as String? ?? 'idle',
      currentTaskId: json['current_task_id'] as String?,
      currentTaskTitle: json['current_task_title'] as String?,
      queuedCount: (json['queued_count'] as num?)?.toInt() ?? 0,
      completedCount: (json['completed_count'] as num?)?.toInt() ?? 0,
      lastSummary: json['last_summary'] as String?,
    );
  }

  bool get isWorking => state == 'working';
  bool get isWaitingApproval => state == 'waiting_approval';
}

class DeviceActivityItem {
  final String activeWindowTitle;
  final String activeAppCategory;
  final double continuousActiveMinutes;
  final double idleSeconds;
  final double cpuPercent;
  final double ramPercent;
  final int? batteryPercent;
  final bool? isCharging;
  final int downloadsFileCount;

  const DeviceActivityItem({
    this.activeWindowTitle = '',
    this.activeAppCategory = 'general',
    this.continuousActiveMinutes = 0.0,
    this.idleSeconds = 0.0,
    this.cpuPercent = 0.0,
    this.ramPercent = 0.0,
    this.batteryPercent,
    this.isCharging,
    this.downloadsFileCount = 0,
  });

  factory DeviceActivityItem.fromJson(Map<String, dynamic> json) {
    return DeviceActivityItem(
      activeWindowTitle: json['active_window_title'] as String? ?? '',
      activeAppCategory: json['active_app_category'] as String? ?? 'general',
      continuousActiveMinutes: (json['continuous_active_minutes'] as num?)?.toDouble() ?? 0.0,
      idleSeconds: (json['idle_seconds'] as num?)?.toDouble() ?? 0.0,
      cpuPercent: (json['cpu_percent'] as num?)?.toDouble() ?? 0.0,
      ramPercent: (json['ram_percent'] as num?)?.toDouble() ?? 0.0,
      batteryPercent: (json['battery_percent'] as num?)?.toInt(),
      isCharging: json['is_charging'] as bool?,
      downloadsFileCount: (json['downloads_file_count'] as num?)?.toInt() ?? 0,
    );
  }
}

class FileIndexStatsItem {
  final String backend;
  final int totalFiles;
  final int totalChunks;
  final int cloudEmbeddedChunks;
  final int pendingCloudChunks;

  /// Pictures, videos and documents that still wait to be read.
  final int unreadFiles;

  /// Pictures in which words were found.
  final int imageTextFiles;
  final List<String> drives;
  final Map<String, int> mediaCounts;
  final String? lastIndexedAt;
  final bool paused;
  final bool onlineEmbeddingEnabled;
  final List<String> includePaths;
  final List<String> excludePaths;
  final bool rescanRequested;

  const FileIndexStatsItem({
    this.backend = 'sqlite_fts5',
    this.totalFiles = 0,
    this.totalChunks = 0,
    this.cloudEmbeddedChunks = 0,
    this.pendingCloudChunks = 0,
    this.unreadFiles = 0,
    this.imageTextFiles = 0,
    this.drives = const [],
    this.mediaCounts = const {},
    this.lastIndexedAt,
    this.paused = false,
    this.onlineEmbeddingEnabled = true,
    this.includePaths = const [],
    this.excludePaths = const [],
    this.rescanRequested = false,
  });

  factory FileIndexStatsItem.fromJson(Map<String, dynamic> json) {
    final rawCounts = json['media_counts'] as Map<String, dynamic>? ?? const {};
    return FileIndexStatsItem(
      backend: json['backend'] as String? ?? 'sqlite_fts5',
      totalFiles: (json['total_files'] as num?)?.toInt() ?? 0,
      totalChunks: (json['total_chunks'] as num?)?.toInt() ?? 0,
      cloudEmbeddedChunks: (json['cloud_embedded_chunks'] as num?)?.toInt() ?? 0,
      pendingCloudChunks: (json['pending_cloud_chunks'] as num?)?.toInt() ?? 0,
      unreadFiles: (json['unread_files'] as num?)?.toInt() ?? 0,
      imageTextFiles: (json['image_text_files'] as num?)?.toInt() ?? 0,
      drives: (json['drives'] as List<dynamic>? ?? const []).map((e) => e.toString()).toList(),
      mediaCounts: rawCounts.map((k, v) => MapEntry(k, (v as num?)?.toInt() ?? 0)),
      lastIndexedAt: json['last_indexed_at'] as String?,
      paused: json['paused'] as bool? ?? false,
      onlineEmbeddingEnabled: json['online_embedding_enabled'] as bool? ?? false,
      includePaths: (json['include_paths'] as List<dynamic>? ?? const []).map((e) => e.toString()).toList(),
      excludePaths: (json['exclude_paths'] as List<dynamic>? ?? const []).map((e) => e.toString()).toList(),
      rescanRequested: json['rescan_requested'] as bool? ?? false,
    );
  }
}

class AgentTraceItem {
  final String id;
  final DateTime ts;
  final String agentRole;
  final String kind;
  final String title;
  final String detail;
  final String? targetRole;
  final String? correlationId;

  const AgentTraceItem({
    required this.id,
    required this.ts,
    required this.agentRole,
    required this.kind,
    required this.title,
    this.detail = '',
    this.targetRole,
    this.correlationId,
  });

  factory AgentTraceItem.fromJson(Map<String, dynamic> json) {
    return AgentTraceItem(
      id: json['id'] as String? ?? '',
      ts: DateTime.tryParse(json['ts'] as String? ?? '') ?? DateTime.now(),
      agentRole: json['agent_role'] as String? ?? 'supervisor',
      kind: json['kind'] as String? ?? 'thought',
      title: json['title'] as String? ?? '',
      detail: json['detail'] as String? ?? '',
      targetRole: json['target_role'] as String?,
      correlationId: json['correlation_id'] as String?,
    );
  }
}

class AgentMessageItem {
  final String id;
  final DateTime ts;
  final String fromRole;
  final String toRole;
  final String kind;
  final String content;
  final String? correlationId;

  const AgentMessageItem({
    required this.id,
    required this.ts,
    required this.fromRole,
    required this.toRole,
    required this.kind,
    required this.content,
    this.correlationId,
  });

  factory AgentMessageItem.fromJson(Map<String, dynamic> json) {
    return AgentMessageItem(
      id: json['id'] as String? ?? '',
      ts: DateTime.tryParse(json['ts'] as String? ?? '') ?? DateTime.now(),
      fromRole: json['from_role'] as String? ?? 'supervisor',
      toRole: json['to_role'] as String? ?? 'file_agent',
      kind: json['kind'] as String? ?? 'handoff',
      content: json['content'] as String? ?? '',
      correlationId: json['correlation_id'] as String?,
    );
  }
}
