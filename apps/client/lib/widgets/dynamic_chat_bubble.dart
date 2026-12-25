import 'dart:io';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:flutter/services.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';

class DynamicChatBubble extends StatefulWidget {
  final Map<String, String> message;
  final Function(String path, bool reveal)? onOpenFile;
  final VoidCallback? onSpeakMessage;

  const DynamicChatBubble({
    super.key,
    required this.message,
    this.onOpenFile,
    this.onSpeakMessage,
  });

  @override
  State<DynamicChatBubble> createState() => _DynamicChatBubbleState();
}

class _DynamicChatBubbleState extends State<DynamicChatBubble> {
  final TextEditingController _filterController = TextEditingController();
  String _filterQuery = '';

  @override
  void dispose() {
    _filterController.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final role = widget.message['role'] ?? 'assistant';
    final text = widget.message['text'] ?? '';
    final timestamp = _formatTimestamp(widget.message['created_at']);
    final isUser = role == 'user';

    return Align(
      alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
      child: Container(
        margin: const EdgeInsets.symmetric(vertical: 6),
        constraints: const BoxConstraints(maxWidth: 680),
        decoration: BoxDecoration(
          color: isUser ? HudColors.tealDeep.withValues(alpha: 0.4) : HudColors.raised,
          borderRadius: HudRadius.large,
        ),
        padding: const EdgeInsets.all(14),
        child: isUser
            ? Column(
                crossAxisAlignment: CrossAxisAlignment.end,
                mainAxisSize: MainAxisSize.min,
                children: [
                  Text(
                    text,
                    style: const TextStyle(
                      color: HudColors.text,
                      fontSize: 14,
                      fontWeight: FontWeight.w500,
                      height: 1.4,
                    ),
                  ),
                  if (timestamp.isNotEmpty) ...[
                    const SizedBox(height: 4),
                    Text(
                      timestamp,
                      style: const TextStyle(
                        color: HudColors.textDim,
                        fontSize: 12,
                        fontWeight: FontWeight.w500,
                      ),
                    ),
                  ],
                ],
              )
            : Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                mainAxisSize: MainAxisSize.min,
                children: [
                  _buildAssistantContent(context, text),
                  if (widget.onSpeakMessage != null || timestamp.isNotEmpty) ...[
                    const SizedBox(height: 6),
                    Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        if (timestamp.isNotEmpty)
                          Text(
                            timestamp,
                            style: const TextStyle(color: HudColors.textDim, fontSize: 12),
                          )
                        else
                          const SizedBox.shrink(),
                        if (widget.onSpeakMessage != null)
                          InkWell(
                            onTap: widget.onSpeakMessage,
                            borderRadius: BorderRadius.circular(8),
                            child: Padding(
                              padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(Icons.volume_up_outlined, size: 16, color: HudColors.textDim),
                                  const SizedBox(width: 4),
                                  Text(
                                    'Listen',
                                    style: const TextStyle(color: HudColors.textDim, fontSize: 12),
                                  ),
                                ],
                              ),
                            ),
                          ),
                      ],
                    ),
                  ],
                ],
              ),
      ),
    );
  }

  Widget _buildAssistantContent(BuildContext context, String text) {
    // 1. Check if this message represents a file/folder listing
    final fileItems = _extractFileItems(text);
    if (fileItems.isNotEmpty) {
      return _buildFileListContent(context, text, fileItems);
    }

    // 2. Check if this message represents system telemetry
    if (text.startsWith('System Telemetry:')) {
      return _buildTelemetryContent(context, text);
    }

    // 3. Check if message has a code/content block
    if (text.contains('```')) {
      return _buildCodeOrContent(context, text);
    }

    // 4. Fallback: regular formatted text
    return _buildRichTextWithLinks(context, text);
  }

  // --- File List Parsing & Interactive Rendering ---

  List<_ParsedFileItem> _extractFileItems(String text) {
    final items = <_ParsedFileItem>[];
    final lines = text.split('\n');

    final fileLinkRegex = RegExp(r'\[(.+?)\]\((file://[^)]+)\)(?:\s*[—\-•]\s*`?([^`\n]*)`?)?');
    final genericLinkRegex = RegExp(r'\[([^\]]+)\]\(([^)]+)\)(?:\s*[—\-•]\s*`?([^`\n]*)`?)?');

    for (var i = 0; i < lines.length; i++) {
      final line = lines[i];
      final match = fileLinkRegex.firstMatch(line) ?? genericLinkRegex.firstMatch(line);
      if (match != null) {
        final name = match.group(1) ?? '';
        final path = match.group(2) ?? '';
        final size = match.group(3)?.trim() ?? '';
        final isDir = line.contains('📁') || size.toLowerCase().contains('folder');
        String snippet = '';
        if (i + 1 < lines.length) {
          final nextTrim = lines[i + 1].trim();
          if (nextTrim.startsWith('>')) {
            snippet = nextTrim.replaceFirst(RegExp(r'^>\s*(?:Snippet:\s*)?'), '').trim();
          }
        }

        if (name.isNotEmpty && path.isNotEmpty) {
          items.add(_ParsedFileItem(
            name: name,
            path: path,
            isDir: isDir,
            sizeLabel: size.isEmpty ? (isDir ? 'Folder' : '') : size,
            snippet: snippet,
          ));
        }
      }
    }

    return items;
  }

  Widget _buildFileListContent(
    BuildContext context,
    String fullText,
    List<_ParsedFileItem> files,
  ) {
    // Extract header line
    final firstLine = fullText.split('\n').firstWhere(
          (l) => l.trim().isNotEmpty,
          orElse: () => 'Files:',
        );
    final cleanHeader = firstLine.replaceAll('*', '').replaceAll('`', '');

    // Filter files based on user real-time search
    final displayedFiles = _filterQuery.isEmpty
        ? files
        : files.where((f) {
            return f.name.toLowerCase().contains(_filterQuery) ||
                f.path.toLowerCase().contains(_filterQuery);
          }).toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        // Header Row
        Row(
          children: [
            Container(
              padding: const EdgeInsets.all(6),
              decoration: BoxDecoration(
                color: HudColors.teal.withValues(alpha: 0.15),
                borderRadius: BorderRadius.circular(8),
              ),
              child: const Icon(Icons.folder_open, color: HudColors.teal, size: 18),
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                cleanHeader,
                style: const TextStyle(
                  color: HudColors.text,
                  fontWeight: FontWeight.w600,
                  fontSize: 14,
                ),
              ),
            ),
            // The title already says how many there are.
            if (_filterQuery.isNotEmpty) Text('${displayedFiles.length} of ${files.length}', style: HudText.dim),
          ],
        ),
        const SizedBox(height: 10),

        // Real-time Search / Filter bar inside the card
        if (files.length > 2) ...[
          TextField(
            controller: _filterController,
            onChanged: (value) => setState(() => _filterQuery = value.trim().toLowerCase()),
            style: HudText.body,
            decoration: InputDecoration(
              hintText: 'Filter these files',
              prefixIcon: const Icon(Icons.search_rounded, size: 18),
              suffixIcon: _filterQuery.isEmpty
                  ? null
                  : IconButton(
                      tooltip: 'Clear',
                      icon: const Icon(Icons.close_rounded, size: 18),
                      onPressed: () {
                        _filterController.clear();
                        setState(() => _filterQuery = '');
                      },
                    ),
            ),
          ),
          const SizedBox(height: 8),
        ],

        // Interactive File List
        if (displayedFiles.isEmpty)
          Padding(
            padding: const EdgeInsets.symmetric(vertical: 16),
            child: Center(
              child: Text(
                'No files matching "$_filterQuery"',
                style: const TextStyle(color: HudColors.textDim, fontSize: 12),
              ),
            ),
          )
        else
          ConstrainedBox(
            constraints: const BoxConstraints(maxHeight: 340),
            child: ListView.separated(
              shrinkWrap: true,
              itemCount: displayedFiles.length,
              separatorBuilder: (context, index) => const SizedBox(height: 6),
              itemBuilder: (context, index) {
                final file = displayedFiles[index];
                return _buildFileItemTile(context, file);
              },
            ),
          ),

        const SizedBox(height: 8),
        // Tip footer
        Row(
          children: [
            Icon(Icons.touch_app, size: 16, color: HudColors.textDim),
            const SizedBox(width: 4),
            Expanded(
              child: Text(
                'Click a file to open it on this PC.',
                style: const TextStyle(color: HudColors.textDim, fontSize: 12, fontStyle: FontStyle.italic),
              ),
            ),
          ],
        ),
      ],
    );
  }

  static const _tileButtonStyle = ButtonStyle(
    tapTargetSize: MaterialTapTargetSize.shrinkWrap,
    minimumSize: WidgetStatePropertyAll(Size(30, 30)),
    padding: WidgetStatePropertyAll(EdgeInsets.zero),
  );

  Widget _buildFileItemTile(BuildContext context, _ParsedFileItem file) {
    final iconData = _getIconForFile(file.name, file.isDir);
    final iconColor = _getColorForFile(file.name, file.isDir);

    return InkWell(
      onTap: () => _openFile(context, file.path, reveal: false),
      borderRadius: BorderRadius.circular(8),
      hoverColor: HudColors.lineSoft,
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8),
        decoration: BoxDecoration(
          color: HudColors.bar,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: HudColors.lineSoft),
        ),
        child: Row(
          children: [
            Icon(iconData, color: iconColor, size: 20),
            const SizedBox(width: 10),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    file.name,
                    style: const TextStyle(
                      color: HudColors.text,
                      fontSize: 13,
                      fontWeight: FontWeight.w600,
                    ),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                  if (file.path != file.name)
                    Text(
                      _readablePath(file.path),
                      style: TextStyle(
                        color: HudColors.textDim,
                        fontSize: 12,
                      ),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  // Below the name, because next to it the name has no room left in the narrow chat column.
                  if (file.sizeLabel.isNotEmpty)
                    Text(
                      file.sizeLabel,
                      style: const TextStyle(color: HudColors.textDim, fontSize: 12),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                    ),
                  if (file.snippet.isNotEmpty) ...[
                    const SizedBox(height: 3),
                    Text(
                      file.snippet,
                      style: TextStyle(
                        color: HudColors.teal.withValues(alpha: 0.85),
                        fontSize: 12,
                        fontStyle: FontStyle.italic,
                      ),
                      maxLines: 2,
                      overflow: TextOverflow.ellipsis,
                    ),
                  ],
                ],
              ),
            ),
            const SizedBox(width: 6),
            // Open Button
            IconButton(
              style: _tileButtonStyle,
              icon: const Icon(Icons.open_in_new, size: 16, color: HudColors.teal),
              tooltip: 'Open file',
              constraints: const BoxConstraints(minWidth: 30, minHeight: 30),
              padding: EdgeInsets.zero,
              onPressed: () => _openFile(context, file.path, reveal: false),
            ),
            // Reveal in Folder Button
            IconButton(
              style: _tileButtonStyle,
              icon: Icon(Icons.folder_open_rounded, size: 16, color: HudColors.textDim),
              tooltip: 'Show in Explorer',
              constraints: const BoxConstraints(minWidth: 30, minHeight: 30),
              padding: EdgeInsets.zero,
              onPressed: () => _openFile(context, file.path, reveal: true),
            ),
            // Quick Actions Menu
            PopupMenuButton<String>(
              style: _tileButtonStyle,
              icon: const Icon(Icons.more_vert, size: 16, color: HudColors.textDim),
              tooltip: 'More actions',
              elevation: 8,
              shape: RoundedRectangleBorder(
                borderRadius: BorderRadius.circular(8),
                side: BorderSide(color: HudColors.lineSoft),
              ),
              padding: EdgeInsets.zero,
              constraints: const BoxConstraints(minWidth: 30, minHeight: 30),
              onSelected: (action) => _handleQuickAction(context, file, action),
              itemBuilder: (ctx) => [
                const PopupMenuItem(
                  value: 'preview',
                  height: 36,
                  child: Row(
                    children: [
                      Icon(Icons.visibility, size: 16, color: HudColors.teal),
                      SizedBox(width: 8),
                      Text('Preview', style: TextStyle(color: HudColors.text, fontSize: 13)),
                    ],
                  ),
                ),
                const PopupMenuItem(
                  value: 'copy_path',
                  height: 36,
                  child: Row(
                    children: [
                      Icon(Icons.copy, size: 16, color: HudColors.teal),
                      SizedBox(width: 8),
                      Text('Copy path', style: TextStyle(color: HudColors.text, fontSize: 13)),
                    ],
                  ),
                ),
                const PopupMenuDivider(height: 8),
                const PopupMenuItem(
                  value: 'rename',
                  height: 36,
                  child: Row(
                    children: [
                      Icon(Icons.edit_outlined, size: 16, color: HudColors.amber),
                      SizedBox(width: 8),
                      Text('Rename', style: TextStyle(color: HudColors.text, fontSize: 13)),
                    ],
                  ),
                ),
                const PopupMenuItem(
                  value: 'move',
                  height: 36,
                  child: Row(
                    children: [
                      Icon(Icons.drive_file_move_outlined, size: 16, color: HudColors.sky),
                      SizedBox(width: 8),
                      Text('Move to...', style: TextStyle(color: HudColors.text, fontSize: 13)),
                    ],
                  ),
                ),
                const PopupMenuDivider(height: 8),
                const PopupMenuItem(
                  value: 'delete',
                  height: 36,
                  child: Row(
                    children: [
                      Icon(Icons.delete_outline, size: 16, color: HudColors.red),
                      SizedBox(width: 8),
                      Text('Move to Recycle Bin', style: TextStyle(color: HudColors.red, fontSize: 13)),
                    ],
                  ),
                ),
              ],
            ),
          ],
        ),
      ),
    );
  }

  // --- Telemetry Dashboard Widget ---

  Widget _buildTelemetryContent(BuildContext context, String text) {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        Row(
          children: [
            const Icon(Icons.speed, color: HudColors.teal, size: 20),
            const SizedBox(width: 8),
            const Text(
              'How the PC is doing',
              style: TextStyle(color: HudColors.text, fontWeight: FontWeight.w600, fontSize: 14),
            ),
          ],
        ),
        const SizedBox(height: 10),
        Container(
          width: double.infinity,
          padding: const EdgeInsets.all(12),
          decoration: BoxDecoration(
            color: HudColors.bar,
            borderRadius: BorderRadius.circular(8),
            border: Border.all(color: HudColors.teal.withValues(alpha: 0.3)),
          ),
          child: Text(
            text,
            style: const TextStyle(color: HudColors.teal, fontSize: 13, height: 1.4),
          ),
        ),
      ],
    );
  }

  // --- Code or Content Block ---

  Widget _buildCodeOrContent(BuildContext context, String text) {
    final parts = text.split('```');
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      mainAxisSize: MainAxisSize.min,
      children: [
        for (int i = 0; i < parts.length; i++)
          if (i % 2 == 1)
            Container(
              margin: const EdgeInsets.symmetric(vertical: 6),
              decoration: BoxDecoration(
                color: HudColors.background,
                borderRadius: BorderRadius.circular(8),
                border: Border.all(color: HudColors.lineSoft),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                    decoration: BoxDecoration(
                      color: HudColors.lineSoft,
                      borderRadius: const BorderRadius.vertical(top: Radius.circular(8)),
                    ),
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.spaceBetween,
                      children: [
                        const Text(
                          'Text',
                          style: TextStyle(color: HudColors.textDim, fontSize: 12, fontWeight: FontWeight.w600),
                        ),
                        IconButton(
                          icon: const Icon(Icons.copy, size: 14, color: HudColors.teal),
                          tooltip: 'Copy',
                          constraints: const BoxConstraints(minWidth: 24, minHeight: 24),
                          padding: EdgeInsets.zero,
                          onPressed: () {
                            Clipboard.setData(ClipboardData(text: parts[i]));
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(content: Text('Copied to clipboard'), duration: Duration(seconds: 1)),
                            );
                          },
                        ),
                      ],
                    ),
                  ),
                  Padding(
                    padding: const EdgeInsets.all(10),
                    child: SelectableText(
                      parts[i].trim(),
                      style: const TextStyle(
                        fontFamily: HudText.fontFamily,
                        fontFamilyFallback: HudText.fontFallback,
                        color: HudColors.teal,
                        fontSize: 12,
                        height: 1.4,
                      ),
                    ),
                  ),
                ],
              ),
            )
          else if (parts[i].trim().isNotEmpty)
            _buildRichTextWithLinks(context, parts[i].trim()),
      ],
    );
  }

  // --- Plain Rich Text with Fallback Link Clicks ---

  Widget _buildRichTextWithLinks(BuildContext context, String text) {
    return SelectableText(
      text,
      style: const TextStyle(
        color: HudColors.text,
        fontSize: 14,
        height: 1.45,
      ),
    );
  }

  // --- Helper Methods ---

  /// `file:///C:/Users/me/CV%20new.pdf` reads as `C:/Users/me/CV new.pdf`.
  static String _readablePath(String path) {
    final plain = path.replaceFirst(RegExp(r'^file:/+(?=[A-Za-z]:)'), '');
    try {
      return Uri.decodeFull(plain);
    } on ArgumentError {
      return plain;
    }
  }

  void _openFile(BuildContext context, String path, {bool reveal = true}) {
    if (widget.onOpenFile != null) {
      widget.onOpenFile!(path, reveal);
      return;
    }

    final name = path.split(RegExp(r'[\\/]')).last;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(reveal ? 'Revealing $name in Explorer...' : 'Opening $name...'),
        duration: const Duration(seconds: 2),
      ),
    );

    apiService.openPath(path, reveal: reveal);
  }

  void _handleQuickAction(BuildContext context, _ParsedFileItem file, String action) {
    switch (action) {
      case 'preview':
        _showFilePreviewModal(context, file);
        break;
      case 'copy_path':
        Clipboard.setData(ClipboardData(text: file.path));
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(
            content: Text('Copied path: ${file.path}'),
            duration: const Duration(seconds: 2),
          ),
        );
        break;
      case 'rename':
        _showRenameDialog(context, file);
        break;
      case 'move':
        _showMoveDialog(context, file);
        break;
      case 'delete':
        _showDeleteConfirmDialog(context, file);
        break;
    }
  }

  void _showFilePreviewModal(BuildContext context, _ParsedFileItem file) {
    showDialog(
      context: context,
      builder: (dialogCtx) {
        return Dialog(
          backgroundColor: HudColors.bar,
          shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(8),
            side: BorderSide(color: HudColors.lineSoft),
          ),
          child: Container(
            width: 700,
            height: 520,
            padding: const EdgeInsets.all(16),
            child: FutureBuilder<Map<String, dynamic>?>(
              future: apiService.readFile(file.path),
              builder: (context, snapshot) {
                if (snapshot.connectionState == ConnectionState.waiting) {
                  return const Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        CircularProgressIndicator(color: HudColors.teal),
                        SizedBox(height: 12),
                        Text('Reading file content...', style: TextStyle(color: HudColors.textDim)),
                      ],
                    ),
                  );
                }

                if (snapshot.hasError || snapshot.data == null) {
                  return Center(
                    child: Column(
                      mainAxisSize: MainAxisSize.min,
                      children: [
                        const Icon(Icons.error_outline, color: HudColors.red, size: 36),
                        const SizedBox(height: 10),
                        Text(
                          'Could not preview "${file.name}".',
                          style: const TextStyle(color: HudColors.text, fontWeight: FontWeight.w600),
                        ),
                        const SizedBox(height: 6),
                        const Text(
                          'File might be binary (e.g. PDF/EXE) or access was denied.',
                          style: TextStyle(color: HudColors.textDim, fontSize: 12),
                        ),
                        const SizedBox(height: 16),
                        ElevatedButton.icon(
                          onPressed: () {
                            Navigator.pop(dialogCtx);
                            apiService.openPath(file.path, reveal: false);
                          },
                          icon: const Icon(Icons.open_in_new, size: 14),
                          label: const Text('Open in Default App'),
                        ),
                      ],
                    ),
                  );
                }

                final data = snapshot.data!;
                final content = data['content'] as String? ?? '';
                final isTruncated = data['truncated'] == true;

                return Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    // Header
                    Row(
                      children: [
                        const Icon(Icons.article_outlined, color: HudColors.teal, size: 20),
                        const SizedBox(width: 8),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(
                                file.name,
                                style: const TextStyle(color: HudColors.text, fontWeight: FontWeight.w600, fontSize: 14),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                              Text(
                                file.path,
                                style: const TextStyle(color: HudColors.textDim, fontSize: 12),
                                maxLines: 1,
                                overflow: TextOverflow.ellipsis,
                              ),
                            ],
                          ),
                        ),
                        IconButton(
                          icon: const Icon(Icons.copy, size: 16, color: HudColors.teal),
                          tooltip: 'Copy Content',
                          onPressed: () {
                            Clipboard.setData(ClipboardData(text: content));
                            ScaffoldMessenger.of(context).showSnackBar(
                              const SnackBar(content: Text('Content copied to clipboard'), duration: Duration(seconds: 1)),
                            );
                          },
                        ),
                        IconButton(
                          icon: const Icon(Icons.close, size: 18, color: HudColors.textDim),
                          onPressed: () => Navigator.pop(dialogCtx),
                        ),
                      ],
                    ),
                    const Divider(color: HudColors.textDim, height: 16),
                    // Content
                    Expanded(
                      child: Container(
                        width: double.infinity,
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: HudColors.background,
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: HudColors.lineSoft),
                        ),
                        child: content.isEmpty
                            ? const Center(child: Text('(File is empty)', style: TextStyle(color: HudColors.textDim)))
                            : SingleChildScrollView(
                                child: SelectableText(
                                  content,
                                  style: const TextStyle(
                                    fontFamily: HudText.fontFamily,
                        fontFamilyFallback: HudText.fontFallback,
                                    color: HudColors.teal,
                                    fontSize: 12,
                                    height: 1.45,
                                  ),
                                ),
                              ),
                      ),
                    ),
                    if (isTruncated) ...[
                      const SizedBox(height: 6),
                      Text(
                        'Preview truncated for performance. Total size: ${file.sizeLabel}',
                        style: const TextStyle(color: HudColors.amber, fontSize: 12, fontStyle: FontStyle.italic),
                      ),
                    ],
                  ],
                );
              },
            ),
          ),
        );
      },
    );
  }

  void _showRenameDialog(BuildContext context, _ParsedFileItem file) {
    final controller = TextEditingController(text: file.name);
    showDialog(
      context: context,
      builder: (dialogCtx) {
        return AlertDialog(
          title: const Text('Rename File'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Original: ${file.name}',
                style: const TextStyle(color: HudColors.textDim, fontSize: 12),
              ),
              const SizedBox(height: 12),
              TextField(
                controller: controller,
                autofocus: true,
                style: const TextStyle(color: HudColors.text, fontSize: 13),
                decoration: InputDecoration(
                  labelText: 'New file name',
                ),
              ),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogCtx),
              child: const Text('Cancel', style: TextStyle(color: HudColors.textDim)),
            ),
            ElevatedButton(
              onPressed: () async {
                final newName = controller.text.trim();
                if (newName.isEmpty || newName == file.name) {
                  Navigator.pop(dialogCtx);
                  return;
                }
                Navigator.pop(dialogCtx);
                final res = await apiService.renameFile(file.path, newName);
                if (!context.mounted) return;
                if (res != null) {
                  ScaffoldMessenger.of(context).showSnackBar(
                    SnackBar(
                      content: Text('Renamed to "$newName" successfully!'),
                    ),
                  );
                } else {
                  ScaffoldMessenger.of(context).showSnackBar(
                    const SnackBar(
                      content: Text('Failed to rename file. Check filename or permissions.'),
                      backgroundColor: HudColors.redDeep,
                    ),
                  );
                }
              },
              child: const Text('Rename', style: TextStyle(color: Colors.black, fontWeight: FontWeight.w600)),
            ),
          ],
        );
      },
    );
  }

  void _showMoveDialog(BuildContext context, _ParsedFileItem file) {
    showDialog(
      context: context,
      builder: (dialogCtx) {
        return AlertDialog(
          title: Text('Move "${file.name}"', style: const TextStyle(color: HudColors.text, fontSize: 16)),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Select destination folder:', style: TextStyle(color: HudColors.textDim, fontSize: 12)),
              const SizedBox(height: 12),
              _buildMoveFolderOption(dialogCtx, context, file, 'Documents', 'Documents'),
              const SizedBox(height: 6),
              _buildMoveFolderOption(dialogCtx, context, file, 'Downloads', 'Downloads'),
              const SizedBox(height: 6),
              _buildMoveFolderOption(dialogCtx, context, file, 'Desktop', 'Desktop'),
            ],
          ),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(dialogCtx),
              child: const Text('Cancel', style: TextStyle(color: HudColors.textDim)),
            ),
          ],
        );
      },
    );
  }

  Widget _buildMoveFolderOption(
    BuildContext dialogCtx,
    BuildContext scaffoldCtx,
    _ParsedFileItem file,
    String label,
    String folderName,
  ) {
    return InkWell(
      onTap: () async {
        Navigator.pop(dialogCtx);
        final userProfile = Platform.environment['USERPROFILE'] ?? '';
        final destDir = userProfile.isNotEmpty ? '$userProfile\\$folderName' : folderName;
        final res = await apiService.moveFile(file.path, destDir);
        if (!scaffoldCtx.mounted) return;
        if (res != null) {
          ScaffoldMessenger.of(scaffoldCtx).showSnackBar(
            SnackBar(
              content: Text('Moved "${file.name}" to $folderName!'),
            ),
          );
        } else {
          ScaffoldMessenger.of(scaffoldCtx).showSnackBar(
            SnackBar(
              content: Text('Failed to move "${file.name}".'),
              backgroundColor: HudColors.redDeep,
            ),
          );
        }
      },
      borderRadius: BorderRadius.circular(8),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
        decoration: BoxDecoration(
          color: HudColors.bar,
          borderRadius: BorderRadius.circular(8),
          border: Border.all(color: HudColors.lineSoft),
        ),
        child: Row(
          children: [
            const Icon(Icons.folder, color: HudColors.amber, size: 18),
            const SizedBox(width: 10),
            Text(label, style: const TextStyle(color: HudColors.text, fontSize: 13, fontWeight: FontWeight.w500)),
            const Spacer(),
            const Icon(Icons.arrow_forward_ios, color: HudColors.textDim, size: 12),
          ],
        ),
      ),
    );
  }

  void _showDeleteConfirmDialog(BuildContext context, _ParsedFileItem file) {
    bool permanent = false;
    showDialog(
      context: context,
      builder: (dialogCtx) {
        return StatefulBuilder(
          builder: (context, setDialogState) {
            return AlertDialog(
              title: const Row(
                children: [
                  Icon(Icons.warning_amber_rounded, color: HudColors.red, size: 22),
                  SizedBox(width: 8),
                  Text('Confirm Delete', style: TextStyle(color: HudColors.text, fontSize: 16)),
                ],
              ),
              content: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(
                    'Are you sure you want to delete "${file.name}"?',
                    style: const TextStyle(color: HudColors.text, fontSize: 13),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    file.path,
                    style: const TextStyle(color: HudColors.textDim, fontSize: 12),
                  ),
                  const SizedBox(height: 12),
                  Row(
                    children: [
                      Checkbox(
                        value: permanent,
                        activeColor: HudColors.red,
                        onChanged: (val) {
                          setDialogState(() {
                            permanent = val ?? false;
                          });
                        },
                      ),
                      const Text(
                        'Permanent delete (skip Recycle Bin)',
                        style: TextStyle(color: HudColors.textDim, fontSize: 12),
                      ),
                    ],
                  ),
                ],
              ),
              actions: [
                TextButton(
                  onPressed: () => Navigator.pop(dialogCtx),
                  child: const Text('Cancel', style: TextStyle(color: HudColors.textDim)),
                ),
                ElevatedButton(
                  style: ElevatedButton.styleFrom(backgroundColor: HudColors.redDeep, foregroundColor: HudColors.text),
                  onPressed: () async {
                    Navigator.pop(dialogCtx);
                    final ok = await apiService.deleteFile(file.path, permanent: permanent);
                    if (!context.mounted) return;
                    if (ok) {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(
                          content: Text(permanent ? 'Permanently deleted "${file.name}"' : 'Moved "${file.name}" to Recycle Bin'),
                        ),
                      );
                    } else {
                      ScaffoldMessenger.of(context).showSnackBar(
                        SnackBar(
                          content: Text('Failed to delete "${file.name}".'),
                          backgroundColor: HudColors.redDeep,
                        ),
                      );
                    }
                  },
                  child: const Text('Delete', style: TextStyle(color: HudColors.text, fontWeight: FontWeight.w600)),
                ),
              ],
            );
          },
        );
      },
    );
  }

  IconData _getIconForFile(String name, bool isDir) {
    if (isDir) return Icons.folder;
    final lower = name.toLowerCase();
    if (lower.endsWith('.pdf')) return Icons.picture_as_pdf;
    if (lower.endsWith('.png') || lower.endsWith('.jpg') || lower.endsWith('.jpeg') || lower.endsWith('.gif')) {
      return Icons.image;
    }
    if (lower.endsWith('.mp4') || lower.endsWith('.mkv') || lower.endsWith('.mov') || lower.endsWith('.avi')) {
      return Icons.movie;
    }
    if (lower.endsWith('.mp3') || lower.endsWith('.wav') || lower.endsWith('.flac')) {
      return Icons.audiotrack;
    }
    if (lower.endsWith('.zip') || lower.endsWith('.rar') || lower.endsWith('.7z') || lower.endsWith('.tar')) {
      return Icons.archive;
    }
    if (lower.endsWith('.exe') || lower.endsWith('.msi')) return Icons.system_update_alt;
    if (lower.endsWith('.py') || lower.endsWith('.dart') || lower.endsWith('.json') || lower.endsWith('.js')) {
      return Icons.code;
    }
    return Icons.insert_drive_file;
  }

  String _formatTimestamp(String? rawIso) {
    if (rawIso == null || rawIso.trim().isEmpty) return '';
    final parsed = DateTime.tryParse(rawIso.trim());
    if (parsed == null) return '';
    final local = parsed.toLocal();
    final now = DateTime.now();
    final hour12 = local.hour % 12 == 0 ? 12 : local.hour % 12;
    final minute = local.minute.toString().padLeft(2, '0');
    final period = local.hour >= 12 ? 'PM' : 'AM';
    final timePart = '$hour12:$minute $period';

    final isSameDay =
        local.year == now.year && local.month == now.month && local.day == now.day;
    if (isSameDay) return timePart;

    const months = [
      'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
      'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec',
    ];
    return '${months[local.month - 1]} ${local.day}, $timePart';
  }

  Color _getColorForFile(String name, bool isDir) {
    if (isDir) return HudColors.amber;
    final lower = name.toLowerCase();
    if (lower.endsWith('.pdf')) return HudColors.red;
    if (lower.endsWith('.png') || lower.endsWith('.jpg') || lower.endsWith('.jpeg')) return HudColors.sky;
    if (lower.endsWith('.zip') || lower.endsWith('.rar') || lower.endsWith('.7z')) return HudColors.amber;
    if (lower.endsWith('.exe') || lower.endsWith('.msi')) return HudColors.teal;
    if (lower.endsWith('.py') || lower.endsWith('.dart') || lower.endsWith('.json')) return HudColors.teal;
    return HudColors.sky;
  }
}

class _ParsedFileItem {
  final String name;
  final String path;
  final bool isDir;
  final String sizeLabel;
  final String snippet;

  _ParsedFileItem({
    required this.name,
    required this.path,
    required this.isDir,
    required this.sizeLabel,
    this.snippet = '',
  });
}
