import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';

class FileIndexExplorerView extends StatefulWidget {
  final ValueChanged<String>? onDispatchCommand;

  const FileIndexExplorerView({
    super.key,
    this.onDispatchCommand,
  });

  @override
  State<FileIndexExplorerView> createState() => _FileIndexExplorerViewState();
}

class _FileIndexExplorerViewState extends State<FileIndexExplorerView> {
  final TextEditingController _searchController = TextEditingController();
  FileIndexStatsItem? _stats;
  List<Map<String, dynamic>> _items = [];
  int _total = 0;
  String _selectedDrive = '';
  String _selectedKind = 'all';
  bool _hybridMode = false;
  bool _loading = false;
  String? _error;

  static const List<String> _mediaKinds = [
    'all',
    'document',
    'code',
    'video',
    'audio',
    'image',
    'archive',
  ];

  @override
  void initState() {
    super.initState();
    _loadAll();
  }

  @override
  void dispose() {
    _searchController.dispose();
    super.dispose();
  }

  Future<void> _loadAll() async {
    setState(() {
      _loading = true;
      _error = null;
    });
    try {
      final stats = await apiService.getFileIndexStats();
      final q = _searchController.text.trim();
      if (_hybridMode && q.isNotEmpty) {
        final res = await apiService.searchFileIndexHybrid(q, limit: 35);
        final rawMatches = (res['results'] as List<dynamic>?) ?? [];
        final mapped = rawMatches.map((m) {
          final map = m as Map<String, dynamic>;
          final file = (map['file'] as Map<String, dynamic>?) ?? {};
          return <String, dynamic>{
            ...file,
            'score': map['score'],
            'match_reasons': map['match_reasons'],
            'matched_chunk': map['matched_chunk'],
          };
        }).toList();
        if (!mounted) return;
        setState(() {
          _stats = stats;
          _items = mapped;
          _total = mapped.length;
          _loading = false;
        });
      } else {
        final res = await apiService.browseFileIndex(
          driveLetter: _selectedDrive,
          mediaKind: _selectedKind,
          query: q,
          limit: 80,
        );
        final raw = (res['items'] as List<dynamic>?) ?? [];
        if (!mounted) return;
        setState(() {
          _stats = stats;
          _items = raw.cast<Map<String, dynamic>>();
          _total = (res['total'] as num?)?.toInt() ?? raw.length;
          _loading = false;
        });
      }
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = 'Failed to load file index: $e';
      });
    }
  }

  Future<void> _triggerRescan() async {
    final updated = await apiService.updateFileIndexConfig({'trigger_rescan': true});
    if (!mounted) return;
    if (updated != null) {
      setState(() => _stats = updated);
    }
    ScaffoldMessenger.of(context).showSnackBar(
      const SnackBar(
        content: Text('Background prioritized rescan requested.'),
        duration: Duration(seconds: 2),
      ),
    );
  }

  Future<void> _openChunksDialog(Map<String, dynamic> file) async {
    final fileId = (file['id'] ?? '').toString();
    final fileName = (file['file_name'] ?? 'File').toString();
    final filePath = (file['file_path'] ?? '').toString();
    List<Map<String, dynamic>> chunks = [];
    String? loadErr;
    if (fileId.isNotEmpty) {
      try {
        chunks = await apiService.getFileChunks(fileId);
      } catch (e) {
        loadErr = e.toString();
      }
    }
    if (!mounted) return;
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: HudColors.field,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        title: Row(
          children: [
            const Icon(Icons.description_outlined, color: HudColors.teal, size: 20),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                fileName,
                style: const TextStyle(color: Colors.white, fontSize: 15, fontWeight: FontWeight.w600),
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
        content: SizedBox(
          width: 640,
          height: 420,
          child: ListView(
            children: [
              SelectableText(
                filePath,
                style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5),
              ),
              for (final (name, value) in _describeMetadata(file['metadata']))
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: SelectableText.rich(TextSpan(
                    style: const TextStyle(color: HudColors.text, fontSize: 12.5),
                    children: [TextSpan(text: '$name  ', style: const TextStyle(color: HudColors.textDim)), TextSpan(text: value)],
                  )),
                ),
              const SizedBox(height: 12),
              if (loadErr != null)
                Text('Error loading chunks: $loadErr', style: const TextStyle(color: Colors.redAccent))
              else if (chunks.isEmpty)
                Container(
                  padding: const EdgeInsets.all(14),
                  decoration: BoxDecoration(
                    color: HudColors.panel,
                    borderRadius: BorderRadius.circular(10),
                  ),
                  child: Text(
                    file['matched_chunk'] != null
                        ? file['matched_chunk'].toString()
                        : 'Metadata-only entry (no extracted text chunks stored for this file type).',
                    style: TextStyle(color: Colors.grey.shade300, fontSize: 12.5),
                  ),
                )
              else
                ...chunks.map((c) {
                  final embStatus = (c['embedding_status'] ?? 'local_only').toString();
                  final isReady = embStatus == 'ready';
                  final isPending = embStatus == 'pending_cloud';
                  final badgeColor = isReady
                      ? HudColors.green
                      : (isPending ? Colors.amberAccent : Colors.grey.shade400);
                  return Container(
                    margin: const EdgeInsets.only(bottom: 10),
                    padding: const EdgeInsets.all(12),
                    decoration: BoxDecoration(
                      color: HudColors.panel,
                      borderRadius: BorderRadius.circular(10),
                      border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
                    ),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Text(
                              'Chunk #${c['chunk_index'] ?? 0}',
                              style: const TextStyle(color: Colors.white, fontSize: 11.5, fontWeight: FontWeight.w600),
                            ),
                            const Spacer(),
                            Container(
                              padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 2),
                              decoration: BoxDecoration(
                                color: badgeColor.withValues(alpha: 0.14),
                                borderRadius: BorderRadius.circular(8),
                              ),
                              child: Text(
                                '${c['embedding_provider'] ?? 'local'} • $embStatus',
                                style: TextStyle(color: badgeColor, fontSize: 10, fontWeight: FontWeight.w600),
                              ),
                            ),
                          ],
                        ),
                        const SizedBox(height: 6),
                        SelectableText(
                          (c['chunk_text'] ?? '').toString(),
                          style: TextStyle(color: Colors.grey.shade300, fontSize: 12, height: 1.4),
                        ),
                      ],
                    ),
                  );
                }),
            ],
          ),
        ),
        actions: [
          if (widget.onDispatchCommand != null && filePath.isNotEmpty)
            TextButton.icon(
              onPressed: () {
                Navigator.of(ctx).pop();
                widget.onDispatchCommand!('Open file $filePath');
              },
              icon: const Icon(Icons.open_in_new_rounded, size: 16),
              label: const Text('Open'),
            ),
          TextButton(onPressed: () => Navigator.of(ctx).pop(), child: const Text('Close')),
        ],
      ),
    );
  }

  /// What the file says about itself, in words.
  static List<(String, String)> _describeMetadata(Object? raw) {
    if (raw is! Map<String, dynamic>) return const [];
    const names = {
      'description': 'Shows', 'kind': 'Kind', 'tags': 'Tags', 'taken_at': 'Taken', 'camera': 'Camera', 'pages': 'Pages', 'title': 'Title',
      'author': 'Author', 'artist': 'Artist', 'album': 'Album', 'created': 'Created', 'last_changed_by': 'Last changed by',
    };
    final seconds = (raw['seconds'] as num?)?.toInt();
    return [
      for (final MapEntry(:key, value: name) in names.entries)
        if (raw[key] != null) (name, raw[key] is List ? (raw[key] as List).join(', ') : '${raw[key]}'.replaceFirst('T', ' ')),
      if (raw['width'] != null && raw['height'] != null) ('Size', '${raw['width']} × ${raw['height']}'),
      if (seconds != null) ('Length', '${seconds ~/ 60} min ${seconds % 60} s'),
      if (raw['latitude'] != null && raw['longitude'] != null) ('Place', '${raw['latitude']}, ${raw['longitude']}'),
      if (raw['read_by'] != null) ('Text read by', raw['read_by'] == 'gemini' ? 'Gemini' : 'Windows, on this PC'),
    ];
  }

  String _formatSize(int bytes) {
    if (bytes < 1024) return '$bytes B';
    if (bytes < 1024 * 1024) return '${(bytes / 1024).toStringAsFixed(1)} KB';
    if (bytes < 1024 * 1024 * 1024) return '${(bytes / (1024 * 1024)).toStringAsFixed(1)} MB';
    return '${(bytes / (1024 * 1024 * 1024)).toStringAsFixed(2)} GB';
  }

  IconData _iconForKind(String kind) {
    switch (kind.toLowerCase()) {
      case 'document':
        return Icons.description_outlined;
      case 'code':
        return Icons.code_rounded;
      case 'video':
        return Icons.movie_outlined;
      case 'audio':
        return Icons.audio_file_outlined;
      case 'image':
        return Icons.image_outlined;
      case 'archive':
        return Icons.folder_zip_outlined;
      default:
        return Icons.insert_drive_file_outlined;
    }
  }

  @override
  Widget build(BuildContext context) {
    final s = _stats;
    final drives = s?.drives ?? const <String>[];

    return Padding(
      padding: const EdgeInsets.all(18),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          // Stats header strip
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: HudColors.panel,
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
            ),
            child: Wrap(
              spacing: 10,
              runSpacing: 8,
              crossAxisAlignment: WrapCrossAlignment.center,
              children: [
                _StatChip(label: 'Files', value: '${s?.totalFiles ?? 0}', color: HudColors.teal),
                _StatChip(label: 'Chunks', value: '${s?.totalChunks ?? 0}', color: HudColors.tealSoft),
                _StatChip(label: 'Vectors', value: '${s?.cloudEmbeddedChunks ?? 0}', color: HudColors.green),
                _StatChip(label: 'Pending', value: '${s?.pendingCloudChunks ?? 0}', color: Colors.amberAccent),
                _StatChip(label: 'Pictures with text', value: '${s?.imageTextFiles ?? 0}', color: HudColors.green),
                _StatChip(label: 'Still to read', value: '${s?.unreadFiles ?? 0}', color: Colors.amberAccent),
                _StatChip(
                  label: 'Drives',
                  value: drives.isEmpty ? '—' : drives.join(', '),
                  color: HudColors.sky,
                ),
                const SizedBox(width: 8),
                OutlinedButton.icon(
                  onPressed: _loading ? null : _loadAll,
                  icon: const Icon(Icons.refresh_rounded, size: 15),
                  label: const Text('Refresh', style: TextStyle(fontSize: 12)),
                ),
                ElevatedButton.icon(
                  onPressed: _triggerRescan,
                  icon: const Icon(Icons.radar_rounded, size: 15),
                  label: const Text('Rescan', style: TextStyle(fontSize: 12)),
                  style: ElevatedButton.styleFrom(
                    backgroundColor: const Color(0xFF0E7490),
                    foregroundColor: Colors.white,
                  ),
                ),
              ],
            ),
          ),
          const SizedBox(height: 12),

          // Search + Mode toggle
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _searchController,
                  style: const TextStyle(color: Colors.white, fontSize: 13),
                  onSubmitted: (_) => _loadAll(),
                  decoration: InputDecoration(
                    hintText: _hybridMode
                        ? 'Hybrid search across names, folders, FTS5 & vectors...'
                        : 'Filter indexed files by name or folder...',
                    hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 12.5),
                    prefixIcon: const Icon(Icons.search_rounded, size: 18, color: HudColors.teal),
                    filled: true,
                    fillColor: HudColors.bar,
                    contentPadding: const EdgeInsets.symmetric(vertical: 10, horizontal: 12),
                    border: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.08)),
                    ),
                    enabledBorder: OutlineInputBorder(
                      borderRadius: BorderRadius.circular(12),
                      borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.08)),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              ChoiceChip(
                label: Text(_hybridMode ? 'Hybrid Search' : 'Browse', style: const TextStyle(fontSize: 11.5)),
                selected: _hybridMode,
                selectedColor: HudColors.tealDeep.withValues(alpha: 0.35),
                onSelected: (val) {
                  setState(() => _hybridMode = val);
                  _loadAll();
                },
              ),
              const SizedBox(width: 8),
              FilledButton(
                onPressed: _loading ? null : _loadAll,
                style: FilledButton.styleFrom(backgroundColor: HudColors.tealDeep),
                child: const Text('Go'),
              ),
            ],
          ),
          const SizedBox(height: 10),

          // Filter chips
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                if (!_hybridMode) ...[
                  ..._mediaKinds.map((kind) => Padding(
                        padding: const EdgeInsets.only(right: 6),
                        child: ChoiceChip(
                          label: Text(kind.toUpperCase(), style: const TextStyle(fontSize: 10.5)),
                          selected: _selectedKind == kind,
                          selectedColor: HudColors.teal.withValues(alpha: 0.25),
                          onSelected: (_) {
                            setState(() => _selectedKind = kind);
                            _loadAll();
                          },
                        ),
                      )),
                  if (drives.isNotEmpty) ...[
                    const SizedBox(width: 8),
                    ChoiceChip(
                      label: const Text('All Drives', style: TextStyle(fontSize: 10.5)),
                      selected: _selectedDrive.isEmpty,
                      onSelected: (_) {
                        setState(() => _selectedDrive = '');
                        _loadAll();
                      },
                    ),
                    const SizedBox(width: 6),
                    ...drives.map((d) => Padding(
                          padding: const EdgeInsets.only(right: 6),
                          child: ChoiceChip(
                            label: Text('$d:\\', style: const TextStyle(fontSize: 10.5)),
                            selected: _selectedDrive == d,
                            onSelected: (_) {
                              setState(() => _selectedDrive = d);
                              _loadAll();
                            },
                          ),
                        )),
                  ],
                ],
                const SizedBox(width: 10),
                Text(
                  '$_total match(es)',
                  style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5),
                ),
              ],
            ),
          ),
          const SizedBox(height: 10),

          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(_error!, style: const TextStyle(color: Colors.redAccent, fontSize: 12)),
            ),

          // Results list
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : _items.isEmpty
                    ? Center(
                        child: Text(
                          'No indexed files match this filter yet.',
                          style: TextStyle(color: Colors.grey.shade500, fontSize: 13),
                        ),
                      )
                    : ListView.separated(
                        itemCount: _items.length,
                        separatorBuilder: (_, _) => const SizedBox(height: 6),
                        itemBuilder: (context, idx) {
                          final item = _items[idx];
                          final name = (item['file_name'] ?? '').toString();
                          final parent = (item['parent_dir'] ?? '').toString();
                          final kind = (item['media_kind'] ?? 'other').toString();
                          final sizeBytes = (item['size_bytes'] as num?)?.toInt() ?? 0;
                          final chunkCount = (item['chunk_count'] as num?)?.toInt() ?? 0;
                          final vecCount = (item['vector_count'] as num?)?.toInt() ?? 0;
                          final score = item['score'];
                          final reasons = (item['match_reasons'] as List<dynamic>?)?.join(', ');

                          return InkWell(
                            borderRadius: BorderRadius.circular(11),
                            onTap: () => _openChunksDialog(item),
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                              decoration: BoxDecoration(
                                color: HudColors.panel,
                                borderRadius: BorderRadius.circular(11),
                                border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
                              ),
                              child: Row(
                                children: [
                                  Icon(_iconForKind(kind), color: HudColors.tealSoft, size: 20),
                                  const SizedBox(width: 12),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                          name,
                                          style: const TextStyle(color: Colors.white, fontSize: 13, fontWeight: FontWeight.w500),
                                          overflow: TextOverflow.ellipsis,
                                        ),
                                        const SizedBox(height: 2),
                                        Text(
                                          '$parent • ${_formatSize(sizeBytes)}'
                                          '${reasons != null && reasons.isNotEmpty ? ' • [$reasons]' : ''}',
                                          style: TextStyle(color: Colors.grey.shade400, fontSize: 11),
                                          overflow: TextOverflow.ellipsis,
                                        ),
                                      ],
                                    ),
                                  ),
                                  if (score != null)
                                    Container(
                                      margin: const EdgeInsets.only(right: 6),
                                      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                                      decoration: BoxDecoration(
                                        color: HudColors.tealDeep.withValues(alpha: 0.2),
                                        borderRadius: BorderRadius.circular(8),
                                      ),
                                      child: Text(
                                        'score ${(score as num).toStringAsFixed(2)}',
                                        style: const TextStyle(color: HudColors.tealSoft, fontSize: 10),
                                      ),
                                    ),
                                  if (chunkCount > 0)
                                    Container(
                                      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                                      decoration: BoxDecoration(
                                        color: (vecCount > 0 ? HudColors.green : Colors.amberAccent)
                                            .withValues(alpha: 0.14),
                                        borderRadius: BorderRadius.circular(8),
                                      ),
                                      child: Text(
                                        '$chunkCount ch • $vecCount vec',
                                        style: TextStyle(
                                          color: vecCount > 0 ? HudColors.green : Colors.amberAccent,
                                          fontSize: 10,
                                          fontWeight: FontWeight.w600,
                                        ),
                                      ),
                                    ),
                                ],
                              ),
                            ),
                          );
                        },
                      ),
          ),
        ],
      ),
    );
  }
}

class _StatChip extends StatelessWidget {
  final String label;
  final String value;
  final Color color;

  const _StatChip({
    required this.label,
    required this.value,
    required this.color,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(18),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Text(
        '$label: $value',
        style: TextStyle(color: color, fontSize: 11.5, fontWeight: FontWeight.w600),
      ),
    );
  }
}
