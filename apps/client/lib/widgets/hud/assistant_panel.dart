import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/services/voice_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hologram_core.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

/// The assistant's own panel: hologram, what it is doing now, microphone and stop.
class AssistantPanel extends StatefulWidget {
  final VoiceController voice;
  final String name;
  final String mood;
  final bool isBusy;
  final bool isSleeping;
  final bool isQuiet;
  final bool isOnline;
  final VoidCallback onToggleMic;
  final VoidCallback onStopVoice;
  final VoidCallback onToggleSleep;

  const AssistantPanel({
    super.key,
    required this.voice,
    required this.name,
    required this.mood,
    required this.isBusy,
    required this.isSleeping,
    required this.isQuiet,
    required this.isOnline,
    required this.onToggleMic,
    required this.onStopVoice,
    required this.onToggleSleep,
  });

  @override
  State<AssistantPanel> createState() => _AssistantPanelState();
}

class _AssistantPanelState extends State<AssistantPanel> {
  HologramLook _look = HologramLook.figure;

  double _level() {
    final bars = widget.voice.waveformBars;
    if (bars.isEmpty) return 0;
    return bars.reduce((a, b) => a + b) / bars.length;
  }

  String _activity(VoiceSessionState state) {
    if (widget.isSleeping) return 'is asleep';
    if (!widget.isOnline) return 'is offline';
    switch (state) {
      case VoiceSessionState.listening:
        return 'is listening';
      case VoiceSessionState.speaking:
        return 'is speaking';
      case VoiceSessionState.paused:
        return 'is paused';
      case VoiceSessionState.transcribing:
      case VoiceSessionState.thinking:
        return 'is thinking';
      case VoiceSessionState.idle:
        return widget.isBusy ? 'is thinking' : 'is ready';
    }
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: widget.voice,
      builder: (context, _) {
        final state = widget.voice.state;
        final inVoice = widget.voice.isLiveSession || state != VoiceSessionState.idle;
        final note = widget.voice.statusMessage;
        return HudPanel(
          cut: 20,
          glow: inVoice ? 0.7 : 0.45,
          accent: widget.isOnline ? HudColors.teal : HudColors.red,
          child: Stack(
            children: [
              Positioned.fill(
                bottom: 50,
                child: Semantics(
                  button: true,
                  label: 'Talk to ${widget.name}',
                  child: InkWell(
                    onTap: widget.isSleeping ? widget.onToggleSleep : widget.onToggleMic,
                    child: HologramCore(
                      look: _look,
                      level: _level,
                      isActive: inVoice || widget.isBusy,
                      isSleeping: widget.isSleeping,
                      isQuiet: widget.isQuiet,
                      isOnline: widget.isOnline,
                    ),
                  ),
                ),
              ),
              Positioned(
                left: 20,
                top: 13,
                child: IgnorePointer(
                  child: Text(
                    '${widget.name} • ${widget.mood}'.toUpperCase(),
                    style: HudText.label(size: 10, color: HudColors.textDim),
                  ),
                ),
              ),
              Positioned(
                right: 12,
                top: 6,
                child: HudIconButton(
                  icon: _look == HologramLook.figure ? Icons.blur_circular_rounded : Icons.person_outline_rounded,
                  tooltip: _look == HologramLook.figure ? 'Show energy core' : 'Show figure',
                  onTap: () => setState(
                    () => _look = _look == HologramLook.figure ? HologramLook.core : HologramLook.figure,
                  ),
                ),
              ),
              Positioned(
                left: 14,
                right: 14,
                bottom: 12,
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    if (note != null && note.isNotEmpty) ...[
                      Text(
                        note,
                        maxLines: 2,
                        overflow: TextOverflow.ellipsis,
                        textAlign: TextAlign.center,
                        style: const TextStyle(color: HudColors.textDim, fontSize: 11.5),
                      ),
                      const SizedBox(height: 6),
                    ],
                    _StatusPill(
                      name: widget.name,
                      activity: _activity(state),
                      bars: inVoice ? widget.voice.waveformBars : const [],
                      isListening: state == VoiceSessionState.listening,
                      inVoice: inVoice,
                      isSleeping: widget.isSleeping,
                      onToggleMic: widget.onToggleMic,
                      onStopVoice: widget.onStopVoice,
                      onToggleSleep: widget.onToggleSleep,
                    ),
                  ],
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}

class _StatusPill extends StatelessWidget {
  final String name;
  final String activity;
  final List<double> bars;
  final bool isListening;
  final bool inVoice;
  final bool isSleeping;
  final VoidCallback onToggleMic;
  final VoidCallback onStopVoice;
  final VoidCallback onToggleSleep;

  const _StatusPill({
    required this.name,
    required this.activity,
    required this.bars,
    required this.isListening,
    required this.inVoice,
    required this.isSleeping,
    required this.onToggleMic,
    required this.onStopVoice,
    required this.onToggleSleep,
  });

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 5, vertical: 3),
      decoration: BoxDecoration(
        color: HudColors.background.withValues(alpha: 0.72),
        borderRadius: BorderRadius.circular(20),
        border: Border.all(color: inVoice ? HudColors.line : HudColors.lineSoft),
      ),
      child: Row(
        mainAxisSize: MainAxisSize.min,
        children: [
          HudIconButton(
            icon: isListening ? Icons.mic_rounded : Icons.mic_none_rounded,
            tooltip: inVoice ? 'Microphone' : 'Start talking',
            color: isListening ? HudColors.teal : HudColors.text,
            onTap: isSleeping ? null : onToggleMic,
          ),
          if (bars.isNotEmpty) ...[
            for (final value in bars.take(7))
              Container(
                width: 2.4,
                height: 4 + 13 * value.clamp(0.0, 1.0),
                margin: const EdgeInsets.symmetric(horizontal: 1),
                color: HudColors.teal,
              ),
            const SizedBox(width: 8),
          ],
          Flexible(
            child: Text.rich(
              TextSpan(
                children: [
                  TextSpan(text: name, style: const TextStyle(fontWeight: FontWeight.w700)),
                  TextSpan(text: ' $activity'),
                ],
              ),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
              style: const TextStyle(color: HudColors.text, fontSize: 13),
            ),
          ),
          const SizedBox(width: 6),
          if (inVoice)
            HudIconButton(
              icon: Icons.power_settings_new_rounded,
              tooltip: 'End voice',
              color: HudColors.red,
              onTap: onStopVoice,
            )
          else
            HudIconButton(
              icon: isSleeping ? Icons.wb_sunny_outlined : Icons.bedtime_outlined,
              tooltip: isSleeping ? 'Wake up' : 'Sleep',
              onTap: onToggleSleep,
            ),
        ],
      ),
    );
  }
}
