class CharacterProfileItem {
  final String name;
  final String personaTagline;
  final double warmth;
  final double playfulness;
  final bool proactiveEnabled;
  final bool awarenessEnabled;
  final bool cameraAwarenessEnabled;
  final int minCheckinGapMinutes;
  final double longSessionAlertHours;
  final String mood;
  final String customPersona;

  const CharacterProfileItem({
    this.name = 'Jarvis',
    this.personaTagline = 'A warm, observant companion living inside your workstation.',
    this.warmth = 0.85,
    this.playfulness = 0.65,
    this.proactiveEnabled = true,
    this.awarenessEnabled = true,
    this.cameraAwarenessEnabled = false,
    this.minCheckinGapMinutes = 12,
    this.longSessionAlertHours = 3.0,
    this.mood = 'calm',
    this.customPersona = '',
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
      minCheckinGapMinutes: (json['min_checkin_gap_minutes'] as num?)?.toInt() ?? 12,
      longSessionAlertHours: (json['long_session_alert_hours'] as num?)?.toDouble() ?? 3.0,
      mood: json['mood'] as String? ?? 'calm',
      customPersona: json['custom_persona'] as String? ?? '',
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
      drives: (json['drives'] as List<dynamic>? ?? const []).map((e) => e.toString()).toList(),
      mediaCounts: rawCounts.map((k, v) => MapEntry(k, (v as num?)?.toInt() ?? 0)),
      lastIndexedAt: json['last_indexed_at'] as String?,
      paused: json['paused'] as bool? ?? false,
      onlineEmbeddingEnabled: json['online_embedding_enabled'] as bool? ?? true,
      includePaths: (json['include_paths'] as List<dynamic>? ?? const []).map((e) => e.toString()).toList(),
      excludePaths: (json['exclude_paths'] as List<dynamic>? ?? const []).map((e) => e.toString()).toList(),
      rescanRequested: json['rescan_requested'] as bool? ?? false,
    );
  }
}
