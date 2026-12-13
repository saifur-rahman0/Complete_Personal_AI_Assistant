class MemoryEntryItem {
  final String id;
  final String content;
  final String category;
  final Map<String, dynamic> metadata;
  final double? similarity;
  final DateTime createdAt;

  const MemoryEntryItem({
    required this.id,
    required this.content,
    required this.category,
    this.metadata = const {},
    this.similarity,
    required this.createdAt,
  });

  factory MemoryEntryItem.fromJson(Map<String, dynamic> json) {
    return MemoryEntryItem(
      id: json['id'] as String? ?? '',
      content: json['content'] as String? ?? '',
      category: json['category'] as String? ?? 'note',
      metadata: (json['metadata'] as Map<String, dynamic>?) ?? {},
      similarity: (json['similarity'] as num?)?.toDouble(),
      createdAt: DateTime.tryParse(json['created_at'] as String? ?? '') ?? DateTime.now(),
    );
  }
}
