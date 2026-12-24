enum NoteState { active, archived, deleted }

enum NoteColor { none, blue, green, amber, red, purple }

/// One note. In lists only the [preview] is known; [content] comes with the opened note.
class Note {
  /// Empty while the note was not saved yet.
  final String id;
  final String title;
  final String content;
  final String preview;
  final String notebook;
  final List<String> tags;
  final NoteColor color;
  final bool pinned;

  /// Hidden from Jarvis and never sent to a language model.
  final bool isPrivate;
  final NoteState state;
  final int version;
  final bool byAssistant;
  final DateTime updatedAt;
  final int stepsDone;
  final int stepsTotal;

  const Note({
    this.id = '',
    this.title = '',
    this.content = '',
    this.preview = '',
    this.notebook = defaultNotebook,
    this.tags = const [],
    this.color = NoteColor.none,
    this.pinned = false,
    this.isPrivate = false,
    this.state = NoteState.active,
    this.version = 0,
    this.byAssistant = false,
    required this.updatedAt,
    this.stepsDone = 0,
    this.stepsTotal = 0,
  });

  static const defaultNotebook = 'Notes';

  factory Note.fromJson(Map<String, dynamic> json) => Note(
        id: json['id'] as String,
        title: json['title'] as String? ?? '',
        content: json['content'] as String? ?? '',
        preview: json['preview'] as String? ?? '',
        notebook: json['notebook'] as String? ?? defaultNotebook,
        tags: [for (final tag in json['tags'] as List<dynamic>? ?? const []) '$tag'],
        color: NoteColor.values.asNameMap()[json['color']] ?? NoteColor.none,
        pinned: json['pinned'] as bool? ?? false,
        isPrivate: json['private'] as bool? ?? false,
        state: NoteState.values.asNameMap()[json['state']] ?? NoteState.active,
        version: (json['version'] as num?)?.toInt() ?? 1,
        byAssistant: json['changed_by'] == 'assistant',
        updatedAt: DateTime.tryParse('${json['updated_at']}')?.toLocal() ?? DateTime.now(),
        stepsDone: (json['steps_done'] as num?)?.toInt() ?? 0,
        stepsTotal: (json['steps_total'] as num?)?.toInt() ?? 0,
      );

  bool get isDraft => id.isEmpty;
  bool get isEmpty => title.trim().isEmpty && content.trim().isEmpty;

  /// The title, or the beginning of the text when there is none.
  String get name {
    if (title.trim().isNotEmpty) return title.trim();
    final text = (preview.isNotEmpty ? preview : content).trim();
    return text.isEmpty ? 'Untitled' : text.split('\n').first;
  }

  /// The same note with the fields the user changed, named as the service names them.
  Note withChanges(Map<String, dynamic> changes) => Note(
        id: id,
        title: changes['title'] as String? ?? title,
        content: changes['content'] as String? ?? content,
        preview: preview,
        notebook: changes['notebook'] as String? ?? notebook,
        tags: changes['tags'] as List<String>? ?? tags,
        color: changes.containsKey('color') ? NoteColor.values.byName(changes['color'] as String) : color,
        pinned: changes['pinned'] as bool? ?? pinned,
        isPrivate: changes['private'] as bool? ?? isPrivate,
        state: state,
        version: version,
        byAssistant: byAssistant,
        updatedAt: updatedAt,
        stepsDone: stepsDone,
        stepsTotal: stepsTotal,
      );
}

/// How a note looked before a change.
class NoteRevision {
  final int version;
  final String title;
  final String content;
  final bool byAssistant;
  final DateTime updatedAt;

  NoteRevision.fromJson(Map<String, dynamic> json)
      : version = (json['version'] as num).toInt(),
        title = json['title'] as String? ?? '',
        content = json['content'] as String? ?? '',
        byAssistant = json['changed_by'] == 'assistant',
        updatedAt = DateTime.parse('${json['updated_at']}').toLocal();
}

/// Names of notebooks or tags with their number of notes.
typedef NameCount = ({String name, int count});

class NotesOverview {
  final int active;
  final int archived;
  final int deleted;
  final List<NameCount> notebooks;
  final List<NameCount> tags;

  const NotesOverview({this.active = 0, this.archived = 0, this.deleted = 0, this.notebooks = const [], this.tags = const []});

  factory NotesOverview.fromJson(Map<String, dynamic> json) {
    List<NameCount> names(String key) =>
        [for (final n in json[key] as List<dynamic>? ?? const []) (name: '${n['name']}', count: (n['count'] as num).toInt())];
    int count(String key) => (json[key] as num?)?.toInt() ?? 0;
    return NotesOverview(
      active: count('active'),
      archived: count('archived'),
      deleted: count('deleted'),
      notebooks: names('notebooks'),
      tags: names('tags'),
    );
  }
}
