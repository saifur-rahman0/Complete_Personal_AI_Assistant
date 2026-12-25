import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/app_header.dart';
import 'package:personal_ai_assistant_apps/services/voice_controller.dart';
import 'package:personal_ai_assistant_apps/widgets/screen_companion_overlay.dart';

/// Optional compact Roamies-style Mini-HUD mode for low-distraction companion interaction.
class MiniHudOverlay extends StatefulWidget {
  final String characterName;
  final String mood;
  final int activeAgents;
  final double? cpuPercent;
  final double? ramPercent;
  final bool isOnline;
  final VoidCallback onExpand;
  final ValueChanged<String> onSubmitCommand;
  final ComputerUseModeUi screenMode;
  final bool screenWatchEnabled;
  final ValueChanged<ComputerUseModeUi>? onScreenModeChanged;
  final VoidCallback? onToggleScreenWatch;
  final VoidCallback? onPanicStop;

  const MiniHudOverlay({
    super.key,
    required this.characterName,
    required this.mood,
    required this.activeAgents,
    required this.cpuPercent,
    required this.ramPercent,
    required this.isOnline,
    required this.onExpand,
    required this.onSubmitCommand,
    this.screenMode = ComputerUseModeUi.dryRun,
    this.screenWatchEnabled = false,
    this.onScreenModeChanged,
    this.onToggleScreenWatch,
    this.onPanicStop,
  });

  @override
  State<MiniHudOverlay> createState() => _MiniHudOverlayState();
}

class _MiniHudOverlayState extends State<MiniHudOverlay> {
  final TextEditingController _inputCtrl = TextEditingController();

  @override
  void dispose() {
    _inputCtrl.dispose();
    super.dispose();
  }

  void _send() {
    final txt = _inputCtrl.text.trim();
    if (txt.isEmpty) return;
    _inputCtrl.clear();
    widget.onSubmitCommand(txt);
  }

  @override
  Widget build(BuildContext context) {
    return ColoredBox(
      color: HudColors.background,
      child: Center(
        child: Container(
          constraints: const BoxConstraints(maxWidth: 520),
          margin: const EdgeInsets.all(20),
          padding: const EdgeInsets.all(18),
          decoration: BoxDecoration(
            color: HudColors.panel,
            borderRadius: HudRadius.large,
            border: Border.all(color: HudColors.line),
          ),
          child: ListenableBuilder(
            listenable: voiceController,
            builder: (context, _) {
              final vs = voiceController.state;
              final listening = vs == VoiceSessionState.listening;
              final speaking = vs == VoiceSessionState.speaking;
              final dotColor = !widget.isOnline
                  ? HudColors.red
                  : (listening
                      ? HudColors.teal
                      : (speaking ? HudColors.tealSoft : HudColors.green));

              return Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Row(
                    children: [
                      Container(
                        width: 11,
                        height: 11,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: dotColor,
                        ),
                      ),
                      const SizedBox(width: 10),
                      Text(
                        widget.characterName,
                        style: const TextStyle(color: HudColors.text, fontSize: 14, fontWeight: FontWeight.w600),
                      ),
                      const SizedBox(width: 8),
                      Text(
                        listening ? 'Listening…' : (speaking ? 'Speaking…' : widget.mood),
                        style: TextStyle(color: dotColor, fontSize: 12),
                      ),
                      const Spacer(),
                      if (widget.cpuPercent != null)
                        _microChip('CPU ${widget.cpuPercent!.round()}%'),
                      if (widget.ramPercent != null) ...[
                        const SizedBox(width: 5),
                        _microChip('Memory ${widget.ramPercent!.round()}%'),
                      ],
                      const SizedBox(width: 5),
                      _microChip('${widget.activeAgents} working'),
                      const SizedBox(width: 6),
                      IconButton(
                        tooltip: 'Back to the full window',
                        onPressed: widget.onExpand,
                        icon: const Icon(Icons.open_in_full_rounded, color: HudColors.steel, size: 18),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      ScreenModeMenu(
                        mode: widget.screenMode,
                        onSelected: (mode) => widget.onScreenModeChanged?.call(mode),
                      ),
                      const Spacer(),
                      TextButton.icon(
                        onPressed: widget.onToggleScreenWatch,
                        style: TextButton.styleFrom(visualDensity: VisualDensity.compact),
                        icon: Icon(
                          widget.screenWatchEnabled ? Icons.screen_share_rounded : Icons.stop_screen_share_outlined,
                          size: 14,
                          color: widget.screenWatchEnabled ? HudColors.teal : HudColors.textDim,
                        ),
                        label: Text(
                          widget.screenWatchEnabled ? 'Sharing screen' : 'Share screen',
                          style: TextStyle(
                            color: widget.screenWatchEnabled ? HudColors.teal : HudColors.textDim,
                            fontSize: 12,
                          ),
                        ),
                      ),
                      if (widget.onPanicStop != null)
                        IconButton(
                          tooltip: 'Stop (or press Esc twice)',
                          onPressed: widget.onPanicStop,
                          icon: const Icon(Icons.stop_circle_rounded, color: HudColors.red, size: 20),
                        ),
                    ],
                  ),
                  const SizedBox(height: 14),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _inputCtrl,
                          style: const TextStyle(color: HudColors.text, fontSize: 13),
                          onSubmitted: (_) => _send(),
                          decoration: InputDecoration(
                            hintText: 'Ask ${widget.characterName}',
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      IconButton.filled(
                        tooltip: listening ? 'Stop listening' : 'Speak',
                        onPressed: () {
                          if (listening) {
                            voiceController.stopLiveSession();
                          } else {
                            voiceController.startListening();
                          }
                        },
                        style: IconButton.styleFrom(
                          backgroundColor: listening ? HudColors.tealDeep : HudColors.raised,
                        ),
                        icon: Icon(listening ? Icons.mic_rounded : Icons.mic_none_rounded, color: HudColors.text, size: 20),
                      ),
                      const SizedBox(width: 6),
                      IconButton.filled(
                        tooltip: 'Send',
                        onPressed: _send,
                        icon: const Icon(Icons.arrow_upward_rounded, size: 20, color: HudColors.background),
                      ),
                    ],
                  ),
                ],
              );
            },
          ),
        ),
      ),
    );
  }

  Widget _microChip(String text) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
      decoration: BoxDecoration(
        color: HudColors.lineSoft,
        borderRadius: BorderRadius.circular(8),
      ),
      child: Text(text, style: const TextStyle(color: HudColors.steel, fontSize: 12)),
    );
  }
}
