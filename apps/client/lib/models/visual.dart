enum VisualKind { flow, cycle, mindmap, timeline, comparison, bars }

class VisualItem {
  final String label;
  final String detail;

  /// Branch (mindmap), column (comparison) or date (timeline).
  final String group;
  final double value;

  const VisualItem({required this.label, this.detail = '', this.group = '', this.value = 0});
}

/// An arrow between two items, given by their positions in the list.
class VisualLink {
  final int source;
  final int target;
  final String label;

  const VisualLink(this.source, this.target, {this.label = ''});
}

/// A diagram made by the assistant.
class VisualDiagram {
  final String id;
  final VisualKind kind;
  final String title;
  final String summary;
  final String unit;
  final List<VisualItem> items;
  final List<VisualLink> links;

  const VisualDiagram({
    required this.id,
    required this.kind,
    required this.title,
    required this.items,
    this.summary = '',
    this.unit = '',
    this.links = const [],
  });

  /// Returns null for a kind this version of the app cannot draw, or for damaged data.
  static VisualDiagram? tryParse(Object? json) {
    if (json is! Map<String, dynamic>) return null;
    final kind = VisualKind.values.asNameMap()[json['kind']];
    final id = json['id'];
    final rawItems = json['items'];
    if (kind == null || id is! String || rawItems is! List) return null;
    String text(Map<String, dynamic> map, String key) => map[key] is String ? map[key] as String : '';

    final items = [
      for (final raw in rawItems.whereType<Map<String, dynamic>>())
        VisualItem(
          label: text(raw, 'label'),
          detail: text(raw, 'detail'),
          group: text(raw, 'group'),
          value: raw['value'] is num ? (raw['value'] as num).toDouble() : 0,
        ),
    ];
    if (items.isEmpty || items.length != rawItems.length) return null;
    final rawLinks = json['links'];
    return VisualDiagram(
      id: id,
      kind: kind,
      title: text(json, 'title'),
      summary: text(json, 'summary'),
      unit: text(json, 'unit'),
      items: items,
      links: [
        for (final raw in (rawLinks is List ? rawLinks : const []).whereType<Map<String, dynamic>>())
          if (raw case {'source': final int source, 'target': final int target}
              when source >= 0 && target >= 0 && source < items.length && target < items.length && source != target)
            VisualLink(source, target, label: text(raw, 'label')),
      ],
    );
  }
}
