import 'package:flutter/material.dart';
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
    return Container(
      decoration: const BoxDecoration(
        gradient: RadialGradient(
          center: Alignment(0, -0.2),
          radius: 1.0,
          colors: [Color(0xFF1A1D35), Color(0xFF0E111A)],
        ),
      ),
      child: Center(
        child: Container(
          constraints: const BoxConstraints(maxWidth: 520),
          margin: const EdgeInsets.all(20),
          padding: const EdgeInsets.all(18),
          decoration: BoxDecoration(
            color: const Color(0xFF141825).withValues(alpha: 0.94),
            borderRadius: BorderRadius.circular(22),
            border: Border.all(color: const Color(0xFF8B5CF6).withValues(alpha: 0.45)),
            boxShadow: [
              BoxShadow(
                color: const Color(0xFF8B5CF6).withValues(alpha: 0.22),
                blurRadius: 28,
                spreadRadius: 2,
              ),
            ],
          ),
          child: ListenableBuilder(
            listenable: voiceController,
            builder: (context, _) {
              final vs = voiceController.state;
              final listening = vs == VoiceSessionState.listening;
              final speaking = vs == VoiceSessionState.speaking;
              final dotColor = !widget.isOnline
                  ? Colors.redAccent
                  : (listening
                      ? const Color(0xFF22D3EE)
                      : (speaking ? const Color(0xFFC084FC) : const Color(0xFF34D399)));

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
                          boxShadow: [BoxShadow(color: dotColor.withValues(alpha: 0.7), blurRadius: 8)],
                        ),
                      ),
                      const SizedBox(width: 10),
                      Text(
                        widget.characterName,
                        style: const TextStyle(color: Colors.white, fontSize: 15, fontWeight: FontWeight.w700),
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
                        _microChip('RAM ${widget.ramPercent!.round()}%'),
                      ],
                      const SizedBox(width: 5),
                      _microChip('${widget.activeAgents} active'),
                      const SizedBox(width: 6),
                      IconButton(
                        tooltip: 'Expand full view',
                        onPressed: widget.onExpand,
                        icon: const Icon(Icons.open_in_full_rounded, color: Colors.white70, size: 18),
                      ),
                    ],
                  ),
                  const SizedBox(height: 10),
                  Row(
                    children: [
                      for (final m in ComputerUseModeUi.values) ...[
                        InkWell(
                          onTap: () => widget.onScreenModeChanged?.call(m),
                          borderRadius: BorderRadius.circular(8),
                          child: Container(
                            padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                            decoration: BoxDecoration(
                              color: widget.screenMode == m ? m.color.withValues(alpha: 0.22) : Colors.transparent,
                              borderRadius: BorderRadius.circular(8),
                              border: Border.all(
                                color: widget.screenMode == m
                                    ? m.color.withValues(alpha: 0.8)
                                    : Colors.white.withValues(alpha: 0.08),
                              ),
                            ),
                            child: Text(
                              m.label,
                              style: TextStyle(
                                color: widget.screenMode == m ? m.color : Colors.grey.shade400,
                                fontSize: 10.5,
                                fontWeight: widget.screenMode == m ? FontWeight.w700 : FontWeight.w500,
                              ),
                            ),
                          ),
                        ),
                        const SizedBox(width: 4),
                      ],
                      const Spacer(),
                      TextButton.icon(
                        onPressed: widget.onToggleScreenWatch,
                        style: TextButton.styleFrom(visualDensity: VisualDensity.compact),
                        icon: Icon(
                          widget.screenWatchEnabled ? Icons.screen_share_rounded : Icons.stop_screen_share_outlined,
                          size: 14,
                          color: widget.screenWatchEnabled ? const Color(0xFF22D3EE) : Colors.grey.shade400,
                        ),
                        label: Text(
                          widget.screenWatchEnabled ? 'Watch On' : 'Watch',
                          style: TextStyle(
                            color: widget.screenWatchEnabled ? const Color(0xFF22D3EE) : Colors.grey.shade400,
                            fontSize: 10.5,
                          ),
                        ),
                      ),
                      if (widget.onPanicStop != null)
                        IconButton(
                          tooltip: 'Stop (Esc ×2)',
                          onPressed: widget.onPanicStop,
                          icon: const Icon(Icons.stop_circle_rounded, color: Colors.redAccent, size: 20),
                        ),
                    ],
                  ),
                  const SizedBox(height: 14),
                  Row(
                    children: [
                      Expanded(
                        child: TextField(
                          controller: _inputCtrl,
                          style: const TextStyle(color: Colors.white, fontSize: 13),
                          onSubmitted: (_) => _send(),
                          decoration: InputDecoration(
                            hintText: 'Quick command to ${widget.characterName}...',
                            hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 12.5),
                            filled: true,
                            fillColor: const Color(0xFF0E111A),
                            contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                            border: OutlineInputBorder(
                              borderRadius: BorderRadius.circular(14),
                              borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.08)),
                            ),
                            enabledBorder: OutlineInputBorder(
                              borderRadius: BorderRadius.circular(14),
                              borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.08)),
                            ),
                          ),
                        ),
                      ),
                      const SizedBox(width: 8),
                      IconButton.filled(
                        onPressed: () {
                          if (listening) {
                            voiceController.stopLiveSession();
                          } else {
                            voiceController.startListening();
                          }
                        },
                        style: IconButton.styleFrom(
                          backgroundColor: listening ? const Color(0xFF0891B2) : const Color(0xFF23283D),
                        ),
                        icon: Icon(listening ? Icons.mic_rounded : Icons.mic_none_rounded, color: Colors.white, size: 20),
                      ),
                      const SizedBox(width: 6),
                      IconButton.filled(
                        onPressed: _send,
                        style: IconButton.styleFrom(backgroundColor: const Color(0xFF8B5CF6)),
                        icon: const Icon(Icons.arrow_upward_rounded, color: Colors.white, size: 20),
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
        color: Colors.white.withValues(alpha: 0.07),
        borderRadius: BorderRadius.circular(8),
      ),
      child: Text(text, style: TextStyle(color: Colors.grey.shade300, fontSize: 10.5)),
    );
  }
}
