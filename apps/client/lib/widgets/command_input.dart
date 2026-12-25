import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';

class CommandInput extends StatefulWidget {
  final Function(String command) onSubmitted;
  final bool isLoading;
  final bool showQuickChips;

  /// Leaves out the extras so that the box fits a narrow column.
  final bool compact;
  final VoidCallback? onMicPressed;
  final VoidCallback? onVoiceSettingsPressed;
  final bool isListening;
  final bool isSpeaking;

  const CommandInput({
    super.key,
    required this.onSubmitted,
    this.isLoading = false,
    this.showQuickChips = true,
    this.compact = false,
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
                    avatar: Icon(s['icon'] as IconData, size: 16, color: HudColors.tealSoft),
                    label: Text(
                      s['label'] as String,
                      style: const TextStyle(fontSize: 12, color: HudColors.steel),
                    ),
                    onPressed: () => widget.onSubmitted(s['cmd'] as String),
                  ),
                );
              }).toList(),
            ),
          ),

        Container(
          margin: widget.compact ? const EdgeInsets.fromLTRB(12, 0, 12, 12) : const EdgeInsets.fromLTRB(16, 0, 16, 16),
          padding: const EdgeInsets.fromLTRB(12, 6, 8, 8),
          decoration: BoxDecoration(
            color: HudColors.field,
            borderRadius: HudRadius.large,
            border: Border.all(color: _deepThinkMode ? HudColors.teal : HudColors.line),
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
                      style: const TextStyle(color: HudColors.text, fontSize: 14),
                      decoration: InputDecoration(
                        hintText: _deepThinkMode
                            ? 'What should be researched on the web?'
                            : (widget.compact ? 'Type a message...' : 'Ask anything, or say what to do with your files'),
                        filled: false,
                        border: InputBorder.none,
                        enabledBorder: InputBorder.none,
                        focusedBorder: InputBorder.none,
                        disabledBorder: InputBorder.none,
                        isDense: true,
                        contentPadding: const EdgeInsets.symmetric(horizontal: 4, vertical: 8),
                      ),
                      onSubmitted: (_) => _submit(),
                    ),
                  ),
                  const SizedBox(width: 6),
                  if (!widget.compact)
                    PopupMenuButton<String>(
                      tooltip: 'Examples',
                      icon: Icon(Icons.auto_fix_high_rounded, size: 19, color: HudColors.steel),
                      onSelected: (value) {
                        _controller.text = value;
                        _controller.selection = TextSelection.fromPosition(
                          TextPosition(offset: _controller.text.length),
                        );
                      },
                      itemBuilder: (_) => const [
                        PopupMenuItem(
                          value: 'Show all pdf of Downloads',
                          child: Text('Show all PDFs in Downloads', style: TextStyle(color: HudColors.text)),
                        ),
                        PopupMenuItem(
                          value: 'What is inside Documents folder',
                          child: Text('Show what is in Documents', style: TextStyle(color: HudColors.text)),
                        ),
                        PopupMenuItem(
                          value: 'Show system telemetry',
                          child: Text('Check how the PC is doing', style: TextStyle(color: HudColors.text)),
                        ),
                        PopupMenuItem(
                          value: 'Launch notepad',
                          child: Text('Open Notepad', style: TextStyle(color: HudColors.text)),
                        ),
                      ],
                    ),
                  const SizedBox(width: 4),
                  if (widget.onMicPressed != null) ...[
                    IconButton(
                      tooltip: widget.isListening ? 'Stop listening' : 'Speak',
                      onPressed: widget.onMicPressed,
                      icon: Icon(
                        widget.isListening ? Icons.stop_rounded : Icons.mic_none_rounded,
                        size: 20,
                        color: widget.isListening || widget.isSpeaking ? HudColors.teal : HudColors.steel,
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
                              child: CircularProgressIndicator(strokeWidth: 2, color: HudColors.teal),
                            ),
                          ),
                        )
                      : IconButton.filled(
                          tooltip: 'Send',
                          onPressed: _submit,
                          icon: const Icon(Icons.arrow_upward_rounded, size: 20, color: HudColors.background),
                        ),
                ],
              ),
              const SizedBox(height: 4),
              Row(
                children: [
                  Expanded(
                    child: Row(
                      children: [
                        PopupMenuButton<String>(
                          tooltip: 'Add a folder to the message',
                          onSelected: _insertText,
                          itemBuilder: (_) => const [
                            PopupMenuItem(value: 'in Downloads', child: Text('Downloads', style: TextStyle(color: HudColors.text))),
                            PopupMenuItem(value: 'in Documents', child: Text('Documents', style: TextStyle(color: HudColors.text))),
                            PopupMenuItem(value: 'in Desktop', child: Text('Desktop', style: TextStyle(color: HudColors.text))),
                          ],
                          child: Container(
                            padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 4),
                            decoration: BoxDecoration(
                              color: HudColors.lineSoft,
                              borderRadius: BorderRadius.circular(8),
                            ),
                            child: Row(
                              mainAxisSize: MainAxisSize.min,
                              children: [
                                Icon(Icons.folder_open_rounded, size: 16, color: HudColors.textDim),
                                const SizedBox(width: 4),
                                Text('Folder', style: const TextStyle(color: HudColors.steel, fontSize: 12)),
                              ],
                            ),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Flexible(
                          child: InkWell(
                            onTap: () => setState(() => _deepThinkMode = !_deepThinkMode),
                            borderRadius: BorderRadius.circular(8),
                            child: Container(
                              padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
                              decoration: BoxDecoration(
                                color: _deepThinkMode
                                    ? HudColors.tealDeep.withValues(alpha: 0.28)
                                    : HudColors.lineSoft,
                                borderRadius: BorderRadius.circular(8),
                                border: Border.all(
                                  color: _deepThinkMode
                                      ? HudColors.tealSoft
                                      : Colors.transparent,
                                ),
                              ),
                              child: Row(
                                mainAxisSize: MainAxisSize.min,
                                children: [
                                  Icon(
                                    Icons.psychology_alt_outlined,
                                    size: 16,
                                    color: _deepThinkMode ? HudColors.tealSoft : HudColors.textDim,
                                  ),
                                  const SizedBox(width: 5),
                                  Flexible(
                                    child: Text(
                                      'Web research',
                                      maxLines: 1,
                                      overflow: TextOverflow.ellipsis,
                                      style: TextStyle(
                                        color: _deepThinkMode ? HudColors.text : HudColors.steel,
                                        fontSize: 12,
                                        fontWeight: _deepThinkMode ? FontWeight.w600 : FontWeight.normal,
                                      ),
                                    ),
                                  ),
                                ],
                              ),
                            ),
                          ),
                        ),
                      ],
                    ),
                  ),
                  if (!widget.compact && widget.onVoiceSettingsPressed != null)
                    InkWell(
                      onTap: widget.onVoiceSettingsPressed,
                      borderRadius: BorderRadius.circular(8),
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 3),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(Icons.graphic_eq_rounded, size: 16, color: HudColors.tealSoft),
                            const SizedBox(width: 4),
                            Text('Voice', style: const TextStyle(color: HudColors.steel, fontSize: 12)),
                          ],
                        ),
                      ),
                    ),
                  const SizedBox(width: 8),
                  // A phone has no Enter key to press.
                  if (!widget.compact && MediaQuery.sizeOf(context).width >= 750)
                    Text(
                      'Enter to send',
                      style: const TextStyle(color: HudColors.textDim, fontSize: 12),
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
