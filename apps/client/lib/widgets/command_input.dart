import 'package:flutter/material.dart';

class CommandInput extends StatefulWidget {
  final Function(String command) onSubmitted;
  final bool isLoading;
  final bool showQuickChips;
  final VoidCallback? onMicPressed;
  final VoidCallback? onVoiceSettingsPressed;
  final bool isListening;
  final bool isSpeaking;

  const CommandInput({
    super.key,
    required this.onSubmitted,
    this.isLoading = false,
    this.showQuickChips = true,
    this.onMicPressed,
    this.onVoiceSettingsPressed,
    this.isListening = false,
    this.isSpeaking = false,
  });

  @override
  State<CommandInput> createState() => _CommandInputState();
}

class _CommandInputState extends State<CommandInput> {
  final TextEditingController _controller = TextEditingController();
  bool _deepThinkMode = false;

  final List<Map<String, dynamic>> suggestions = [
    {'icon': Icons.folder_open_rounded, 'label': 'Organize Downloads', 'cmd': 'Organize my Downloads folder'},
    {'icon': Icons.picture_as_pdf_rounded, 'label': 'Find PDFs', 'cmd': 'Find all PDF files in Downloads'},
    {'icon': Icons.monitor_heart_outlined, 'label': 'CPU & Telemetry', 'cmd': 'Show system telemetry'},
    {'icon': Icons.alarm_outlined, 'label': 'Backup Reminder', 'cmd': 'Remind me to backup files at 6 PM'},
  ];

  @override
  void dispose() {
    _controller.dispose();
    super.dispose();
  }

  void _submit() {
    var text = _controller.text.trim();
    if (text.isEmpty || widget.isLoading) return;

    if (_deepThinkMode &&
        !text.toLowerCase().startsWith('search the web') &&
        !text.toLowerCase().contains('file') &&
        !text.toLowerCase().contains('folder')) {
      text = 'Search the web for $text';
    }

    widget.onSubmitted(text);
    _controller.clear();
  }

  void _insertText(String snippet) {
    final current = _controller.text;
    final spacer = current.isEmpty || current.endsWith(' ') ? '' : ' ';
    _controller.text = '$current$spacer$snippet';
    _controller.selection = TextSelection.fromPosition(
      TextPosition(offset: _controller.text.length),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (widget.showQuickChips)
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            padding: const EdgeInsets.fromLTRB(16, 4, 16, 8),
            child: Row(
              children: suggestions.map((s) {
                return Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: ActionChip(
                    avatar: Icon(s['icon'] as IconData, size: 14, color: const Color(0xFFC084FC)),
                    label: Text(
                      s['label'] as String,
                      style: const TextStyle(fontSize: 12, color: Colors.white70),
                    ),
                    backgroundColor: const Color(0xFF1A1F30),
                    side: BorderSide(color: Colors.white.withValues(alpha: 0.1)),
                    shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
                    onPressed: () => widget.onSubmitted(s['cmd'] as String),
                  ),
                );
              }).toList(),
            ),
          ),

        // Glassmorphic Prompt Container
        Container(
          margin: const EdgeInsets.fromLTRB(16, 0, 16, 14),
          padding: const EdgeInsets.fromLTRB(14, 10, 10, 8),
          decoration: BoxDecoration(
            color: const Color(0xFF181D2E),
            borderRadius: BorderRadius.circular(20),
            border: Border.all(
              color: _deepThinkMode
                  ? const Color(0xFF8B5CF6).withValues(alpha: 0.7)
                  : const Color(0xFF8B5CF6).withValues(alpha: 0.30),
              width: 1.2,
            ),
            boxShadow: [
              BoxShadow(
                color: const Color(0xFF8B5CF6).withValues(alpha: 0.12),
                blurRadius: 18,
                offset: const Offset(0, 4),
              ),
            ],
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _controller,
                      enabled: !widget.isLoading,
                      style: const TextStyle(color: Colors.white, fontSize: 14),
                      decoration: InputDecoration(
                        hintText: _deepThinkMode
                            ? 'Ask Jarvis for deep web research...'
                            : 'Ask Jarvis anything or run a file command...',
                        hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 14),
                        border: InputBorder.none,
                        isDense: true,
                        contentPadding: const EdgeInsets.symmetric(horizontal: 4, vertical: 8),
                      ),
                      onSubmitted: (_) => _submit(),
                    ),
                  ),
                  const SizedBox(width: 6),
                  PopupMenuButton<String>(
                    tooltip: 'Quick command templates',
                    color: const Color(0xFF1E2438),
                    icon: Icon(Icons.auto_fix_high_rounded, size: 19, color: Colors.grey.shade300),
                    onSelected: (value) {
                      _controller.text = value;
                      _controller.selection = TextSelection.fromPosition(
                        TextPosition(offset: _controller.text.length),
                      );
                    },
                    itemBuilder: (_) => const [
                      PopupMenuItem(
                        value: 'Show all pdf of Downloads',
                        child: Text('Show all PDFs in Downloads', style: TextStyle(color: Colors.white)),
                      ),
                      PopupMenuItem(
                        value: 'What is inside Documents folder',
                        child: Text('List Documents folder', style: TextStyle(color: Colors.white)),
                      ),
                      PopupMenuItem(
                        value: 'Show system telemetry',
                        child: Text('Check CPU, RAM & Battery', style: TextStyle(color: Colors.white)),
                      ),
                      PopupMenuItem(
                        value: 'Launch notepad',
                        child: Text('Launch Notepad', style: TextStyle(color: Colors.white)),
                      ),
                    ],
                  ),
                  const SizedBox(width: 4),
                  if (widget.onMicPressed != null) ...[
                    InkWell(
                      onTap: widget.onMicPressed,
                      borderRadius: BorderRadius.circular(12),
                      child: Container(
                        width: 36,
                        height: 36,
                        decoration: BoxDecoration(
                          color: widget.isListening
                              ? const Color(0xFF22D3EE).withValues(alpha: 0.28)
                              : (widget.isSpeaking
                                  ? const Color(0xFF8B5CF6).withValues(alpha: 0.28)
                                  : Colors.white.withValues(alpha: 0.06)),
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(
                            color: widget.isListening
                                ? const Color(0xFF22D3EE)
                                : (widget.isSpeaking ? const Color(0xFFC084FC) : Colors.transparent),
                          ),
                        ),
                        child: Icon(
                          widget.isListening ? Icons.stop_rounded : Icons.mic_none_rounded,
                          size: 18,
                          color: widget.isListening ? const Color(0xFF22D3EE) : Colors.white,
                        ),
                      ),
                    ),
                    const SizedBox(width: 6),
                  ],
                  widget.isLoading
                      ? const SizedBox(
                          width: 38,
                          height: 38,
                          child: Center(
                            child: SizedBox(
                              width: 20,
                              height: 20,
                              child: CircularProgressIndicator(strokeWidth: 2, color: Color(0xFF22D3EE)),
                            ),
                          ),
                        )
                      : Container(
                          decoration: BoxDecoration(
                            gradient: const LinearGradient(
                              colors: [Color(0xFF6366F1), Color(0xFF8B5CF6), Color(0xFF22D3EE)],
                            ),
                            borderRadius: BorderRadius.circular(12),
                          ),
                          child: IconButton(
                            onPressed: _submit,
                            constraints: const BoxConstraints(minWidth: 40, minHeight: 36),
                            padding: const EdgeInsets.symmetric(horizontal: 10),
                            icon: const Icon(Icons.arrow_forward_rounded, color: Colors.white, size: 19),
                          ),
                        ),
                ],
              ),
              const SizedBox(height: 6),
              Divider(height: 1, color: Colors.white.withValues(alpha: 0.06)),
              const SizedBox(height: 6),
              Row(
                children: [
                  PopupMenuButton<String>(
                    tooltip: 'Insert target folder',
                    color: const Color(0xFF1E2438),
                    onSelected: _insertText,
                    itemBuilder: (_) => const [
                      PopupMenuItem(value: 'in Downloads', child: Text('Downloads', style: TextStyle(color: Colors.white))),
                      PopupMenuItem(value: 'in Documents', child: Text('Documents', style: TextStyle(color: Colors.white))),
                      PopupMenuItem(value: 'in Desktop', child: Text('Desktop', style: TextStyle(color: Colors.white))),
                    ],
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.05),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(Icons.attach_file_rounded, size: 13, color: Colors.grey.shade400),
                          const SizedBox(width: 4),
                          Text('Folder', style: TextStyle(color: Colors.grey.shade300, fontSize: 11)),
                        ],
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  InkWell(
                    onTap: () => setState(() => _deepThinkMode = !_deepThinkMode),
                    borderRadius: BorderRadius.circular(8),
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
                      decoration: BoxDecoration(
                        color: _deepThinkMode
                            ? const Color(0xFF8B5CF6).withValues(alpha: 0.28)
                            : Colors.white.withValues(alpha: 0.05),
                        borderRadius: BorderRadius.circular(8),
                        border: Border.all(
                          color: _deepThinkMode
                              ? const Color(0xFFC084FC)
                              : Colors.transparent,
                        ),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            Icons.psychology_alt_outlined,
                            size: 13,
                            color: _deepThinkMode ? const Color(0xFFC084FC) : Colors.grey.shade400,
                          ),
                          const SizedBox(width: 5),
                          Text(
                            'Deep Web Research',
                            style: TextStyle(
                              color: _deepThinkMode ? Colors.white : Colors.grey.shade300,
                              fontSize: 11,
                              fontWeight: _deepThinkMode ? FontWeight.w600 : FontWeight.normal,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  const Spacer(),
                  if (widget.onVoiceSettingsPressed != null)
                    InkWell(
                      onTap: widget.onVoiceSettingsPressed,
                      borderRadius: BorderRadius.circular(8),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(Icons.graphic_eq_rounded, size: 13, color: Color(0xFFC084FC)),
                            const SizedBox(width: 4),
                            Text('Voice', style: TextStyle(color: Colors.grey.shade300, fontSize: 11)),
                          ],
                        ),
                      ),
                    ),
                  const SizedBox(width: 8),
                  Text(
                    'Enter to send',
                    style: TextStyle(color: Colors.grey.shade600, fontSize: 11),
                  ),
                ],
              ),
            ],
          ),
        ),
      ],
    );
  }
}
