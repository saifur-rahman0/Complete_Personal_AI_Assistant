import 'dart:ui' show Color;

enum VisualKind { flow, cycle, mindmap, timeline, comparison, bars, drawing }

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

/// One outline or one line of words of a drawing. A missing colour means that part is not painted.
class VisualShape {
  final String path;
  final String text;
  final double x;
  final double y;
  final double size;
  final String anchor;
  final bool bold;
  final Color? fill;
  final double fillOpacity;
  final Color? stroke;
  final double strokeWidth;
  final double strokeOpacity;

  const VisualShape({
    this.path = '',
    this.text = '',
    this.x = 0,
    this.y = 0,
    this.size = 12,
    this.anchor = 'start',
    this.bold = false,
    this.fill,
    this.fillOpacity = 1,
    this.stroke,
    this.strokeWidth = 0,
    this.strokeOpacity = 1,
  });

  factory VisualShape.fromJson(Map<String, dynamic> json) {
    double number(String key, double fallback) => json[key] is num ? (json[key] as num).toDouble() : fallback;
    String text(String key) => json[key] is String ? json[key] as String : '';
    Color? color(String key) {
      final value = text(key);
      final rgb = value.length == 7 ? int.tryParse(value.substring(1), radix: 16) : null;
      return rgb == null ? null : Color(0xFF000000 | rgb);
    }

    return VisualShape(
      path: text('path'),
      text: text('text'),
      x: number('x', 0),
      y: number('y', 0),
      size: number('size', 12),
      anchor: text('anchor'),
      bold: json['bold'] == true,
      fill: color('fill'),
      fillOpacity: number('fill_opacity', 1).clamp(0, 1),
      stroke: color('stroke'),
      strokeWidth: number('stroke_width', 0),
      strokeOpacity: number('stroke_opacity', 1).clamp(0, 1),
    );
  }
}

/// A diagram or picture made by the assistant.
class VisualDiagram {
  final String id;
  final VisualKind kind;
  final String title;
  final String summary;
  final String unit;
  final List<VisualItem> items;
  final List<VisualLink> links;

  /// The picture of a [VisualKind.drawing], from back to front.
  final List<VisualShape> shapes;

  const VisualDiagram({
    required this.id,
    required this.kind,
    required this.title,
    this.items = const [],
    this.summary = '',
    this.unit = '',
    this.links = const [],
    this.shapes = const [],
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
    if (items.length != rawItems.length) return null;
    final rawShapes = json['shapes'];
    final shapes = [
      for (final raw in (rawShapes is List ? rawShapes : const []).whereType<Map<String, dynamic>>()) VisualShape.fromJson(raw),
    ];
    if (kind == VisualKind.drawing ? shapes.isEmpty : items.isEmpty) return null;
    final rawLinks = json['links'];
    return VisualDiagram(
      id: id,
      kind: kind,
      title: text(json, 'title'),
      summary: text(json, 'summary'),
      unit: text(json, 'unit'),
      items: items,
      shapes: shapes,
      links: [
        for (final raw in (rawLinks is List ? rawLinks : const []).whereType<Map<String, dynamic>>())
          if (raw case {'source': final int source, 'target': final int target}
              when source >= 0 && target >= 0 && source < items.length && target < items.length && source != target)
            VisualLink(source, target, label: text(raw, 'label')),
      ],
    );
  }
}
