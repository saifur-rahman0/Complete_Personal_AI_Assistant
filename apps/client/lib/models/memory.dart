class MemoryEntryItem {
  final String id;
  final String content;
  final String category;
  final String tier;
  final double importance;
  final double confidence;
  final int recallCount;
  final String source;
  final List<String> tags;
  final bool archived;
  final Map<String, dynamic> metadata;
  final double? similarity;
  final DateTime createdAt;
  final DateTime? updatedAt;
  final DateTime? lastAccessedAt;

  const MemoryEntryItem({
    required this.id,
    required this.content,
    required this.category,
    this.tier = 'long_term',
    this.importance = 0.6,
    this.confidence = 0.85,
    this.recallCount = 0,
    this.source = 'manual',
    this.tags = const [],
    this.archived = false,
    this.metadata = const {},
    this.similarity,
    required this.createdAt,
    this.updatedAt,
    this.lastAccessedAt,
  });

  factory MemoryEntryItem.fromJson(Map<String, dynamic> json) {
    final created = DateTime.tryParse(json['created_at'] as String? ?? '') ?? DateTime.now();
    return MemoryEntryItem(
      id: json['id'] as String? ?? '',
      content: json['content'] as String? ?? '',
      category: json['category'] as String? ?? 'note',
      tier: json['tier'] as String? ?? 'long_term',
      importance: (json['importance'] as num?)?.toDouble() ?? 0.6,
      confidence: (json['confidence'] as num?)?.toDouble() ?? 0.85,
      recallCount: (json['recall_count'] as num?)?.toInt() ?? 0,
      source: json['source'] as String? ?? 'manual',
      tags: ((json['tags'] as List<dynamic>?) ?? []).map((e) => e.toString()).toList(),
      archived: json['archived'] as bool? ?? false,
      metadata: (json['metadata'] as Map<String, dynamic>?) ?? {},
      similarity: (json['similarity'] as num?)?.toDouble(),
      createdAt: created,
      updatedAt: DateTime.tryParse(json['updated_at'] as String? ?? ''),
      lastAccessedAt: DateTime.tryParse(json['last_accessed_at'] as String? ?? ''),
    );
  }
}

class MemoryStatsItem {
  final String backend;
  final int total;
  final int working;
  final int shortTerm;
  final int longTerm;
  final int archival;
  final int autoLearned;
  final int totalRecalls;

  const MemoryStatsItem({
    this.backend = 'sqlite',
    this.total = 0,
    this.working = 0,
    this.shortTerm = 0,
    this.longTerm = 0,
    this.archival = 0,
    this.autoLearned = 0,
    this.totalRecalls = 0,
  });

  factory MemoryStatsItem.fromJson(Map<String, dynamic> json) {
    return MemoryStatsItem(
      backend: json['backend'] as String? ?? 'sqlite',
      total: (json['total'] as num?)?.toInt() ?? 0,
      working: (json['working'] as num?)?.toInt() ?? 0,
      shortTerm: (json['short_term'] as num?)?.toInt() ?? 0,
      longTerm: (json['long_term'] as num?)?.toInt() ?? 0,
      archival: (json['archival'] as num?)?.toInt() ?? 0,
      autoLearned: (json['auto_learned'] as num?)?.toInt() ?? 0,
      totalRecalls: (json['total_recalls'] as num?)?.toInt() ?? 0,
    );
  }
}

class MemoryEventItem {
  final String id;
  final String? memoryId;
  final String eventType;
  final String detail;
  final DateTime createdAt;

  const MemoryEventItem({
    required this.id,
    this.memoryId,
    required this.eventType,
    required this.detail,
    required this.createdAt,
  });

  factory MemoryEventItem.fromJson(Map<String, dynamic> json) {
    return MemoryEventItem(
      id: json['id'] as String? ?? '',
      memoryId: json['memory_id'] as String?,
      eventType: json['event_type'] as String? ?? '',
      detail: json['detail'] as String? ?? '',
      createdAt: DateTime.tryParse(json['created_at'] as String? ?? '') ?? DateTime.now(),
    );
  }
}
