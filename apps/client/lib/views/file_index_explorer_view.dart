import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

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

  static const _kinds = {
    'all': 'All kinds',
    'document': 'Documents',
    'code': 'Code',
    'video': 'Videos',
    'audio': 'Music',
    'image': 'Pictures',
    'archive': 'Archives',
  };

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
    } catch (_) {
      if (!mounted) return;
      setState(() {
        _loading = false;
        _error = 'The files could not be loaded. Are the services running?';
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
      SnackBar(
        content: Text(updated == null ? 'The scan could not be started. Are the services running?' : 'New and changed files are being read now.'),
        duration: const Duration(seconds: 2),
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
        title: Row(
          children: [
            const Icon(Icons.description_outlined, color: HudColors.teal, size: 20),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                fileName,
                style: const TextStyle(color: HudColors.text, fontSize: 14, fontWeight: FontWeight.w600),
                overflow: TextOverflow.ellipsis,
              ),
            ),
          ],
        ),
        content: Container(
          width: 640,
          constraints: const BoxConstraints(maxHeight: 420),
          child: ListView(
            shrinkWrap: true,
            children: [
              SelectableText(
                filePath,
                style: const TextStyle(color: HudColors.textDim, fontSize: 12),
              ),
              for (final (name, value) in _describeMetadata(file['metadata']))
                Padding(
                  padding: const EdgeInsets.only(top: 4),
                  child: SelectableText.rich(TextSpan(
                    style: const TextStyle(color: HudColors.text, fontSize: 13),
                    children: [TextSpan(text: '$name  ', style: const TextStyle(color: HudColors.textDim)), TextSpan(text: value)],
                  )),
                ),
              const SizedBox(height: 12),
              if (loadErr != null)
                Text('The text could not be loaded: $loadErr', style: HudText.body.copyWith(color: HudColors.red))
              else if (chunks.isEmpty)
                Text(
                  file['matched_chunk'] != null
                      ? file['matched_chunk'].toString()
                      : 'No text was read from this file. It can be found by its name and folder.',
                  style: HudText.body,
                )
              else
                for (final chunk in chunks)
                  HudCard(
                    margin: const EdgeInsets.only(bottom: 10),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Row(
                          children: [
                            Expanded(
                              child: Text('Part ${((chunk['chunk_index'] as num?)?.toInt() ?? 0) + 1}', style: HudText.dim),
                            ),
                            switch ((chunk['embedding_status'] ?? '').toString()) {
                              'ready' => HudBadge('Read by ${chunk['embedding_provider'] ?? 'AI'}', color: HudColors.green),
                              'pending_cloud' => const HudBadge('Waiting', color: HudColors.amber),
                              _ => const HudBadge('Only on this PC'),
                            },
                          ],
                        ),
                        const SizedBox(height: 6),
                        SelectableText((chunk['chunk_text'] ?? '').toString(), style: HudText.body),
                      ],
                    ),
                  ),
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

  /// `48211` reads as `48,211`.
  static String _grouped(int count) => '$count'.replaceAllMapped(RegExp(r'(?<=\d)(?=(\d{3})+$)'), (_) => ',');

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
    final stats = _stats;
    final drives = stats?.drives ?? const <String>[];

    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 0),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _searchController,
                  style: HudText.body,
                  onSubmitted: (_) => _loadAll(),
                  decoration: InputDecoration(
                    hintText: _hybridMode ? 'Describe the file, for example "tax form of last year"' : 'Name or folder of a file',
                    prefixIcon: const Icon(Icons.search_rounded, size: 18),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              FilledButton(onPressed: _loading ? null : _loadAll, child: const Text('Search')),
              const SizedBox(width: 4),
              HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Refresh', onTap: _loading ? null : _loadAll),
              HudIconButton(icon: Icons.manage_search_rounded, tooltip: 'Scan the PC for new files', onTap: _triggerRescan),
            ],
          ),
          const SizedBox(height: 10),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            crossAxisAlignment: WrapCrossAlignment.center,
            children: [
              FilterChip(
                label: const Text('Search inside files'),
                tooltip: 'Also looks at the text and the meaning, not only at names',
                selected: _hybridMode,
                onSelected: (value) {
                  setState(() => _hybridMode = value);
                  _loadAll();
                },
              ),
              if (!_hybridMode) ...[
                _buildFilter(
                  value: _selectedKind,
                  options: _kinds,
                  onChanged: (kind) => setState(() => _selectedKind = kind),
                ),
                if (drives.isNotEmpty)
                  _buildFilter(
                    value: _selectedDrive,
                    options: {'': 'All drives', for (final drive in drives) drive: 'Drive $drive:'},
                    onChanged: (drive) => setState(() => _selectedDrive = drive),
                  ),
              ],
              Text(_total == 1 ? '1 file found' : '${_grouped(_total)} files found', style: HudText.dim),
            ],
          ),
          const SizedBox(height: 12),
          if (_error != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Text(_error!, style: HudText.body.copyWith(color: HudColors.red)),
            ),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : _items.isEmpty
                    ? const HudEmpty(icon: Icons.search_off_rounded, message: 'No file was found. Try another word or another kind.')
                    : ListView.separated(
                        padding: const EdgeInsets.only(bottom: 12),
                        itemCount: _items.length,
                        separatorBuilder: (_, _) => const Divider(),
                        itemBuilder: (_, i) => _buildFileRow(_items[i]),
                      ),
          ),
          const Divider(),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 10),
            child: Text(
              '${_grouped(stats?.totalFiles ?? 0)} files known, ${_grouped(stats?.unreadFiles ?? 0)} still to read, '
              '${_grouped(stats?.imageTextFiles ?? 0)} pictures with text',
              style: HudText.dim,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildFilter({
    required String value,
    required Map<String, String> options,
    required ValueChanged<String> onChanged,
  }) {
    return DropdownButton<String>(
      value: value,
      underline: const SizedBox.shrink(),
      borderRadius: HudRadius.medium,
      dropdownColor: HudColors.raised,
      style: Theme.of(context).textTheme.bodyMedium?.merge(HudText.strong),
      items: [
        for (final MapEntry(key: id, value: label) in options.entries) DropdownMenuItem(value: id, child: Text(label)),
      ],
      onChanged: (picked) {
        if (picked == null) return;
        onChanged(picked);
        _loadAll();
      },
    );
  }

  Widget _buildFileRow(Map<String, dynamic> item) {
    final reasons = (item['match_reasons'] as List<dynamic>?)?.join(', ') ?? '';
    final size = _formatSize((item['size_bytes'] as num?)?.toInt() ?? 0);
    return InkWell(
      borderRadius: HudRadius.medium,
      onTap: () => _openChunksDialog(item),
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 10),
        child: Row(
          children: [
            Icon(_iconForKind((item['media_kind'] ?? 'other').toString()), color: HudColors.steel, size: 20),
            const SizedBox(width: 14),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text('${item['file_name'] ?? ''}', maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong),
                  Text(
                    reasons.isEmpty ? '${item['parent_dir'] ?? ''}' : '${item['parent_dir'] ?? ''}. Found by: $reasons',
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: HudText.dim,
                  ),
                ],
              ),
            ),
            const SizedBox(width: 12),
            Text(size, style: HudText.number(color: HudColors.textDim)),
          ],
        ),
      ),
    );
  }
}
