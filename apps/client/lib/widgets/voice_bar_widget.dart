import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/services/voice_controller.dart';

class VoiceBarWidget extends StatelessWidget {
  final VoiceController controller;
  final VoidCallback onOpenVoiceSettings;

  const VoiceBarWidget({
    super.key,
    required this.controller,
    required this.onOpenVoiceSettings,
  });

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: controller,
      builder: (context, _) {
        final state = controller.state;
        final isListening = state == VoiceSessionState.listening;
        final isSpeaking = state == VoiceSessionState.speaking;
        final isPaused = state == VoiceSessionState.paused;
        final isBusy = state == VoiceSessionState.transcribing || state == VoiceSessionState.thinking;
        final isMuted = controller.settings.isMuted;

        final statusColor = isListening
            ? HudColors.teal
            : (isSpeaking
                ? HudColors.tealSoft
                : (isPaused
                    ? Colors.amberAccent
                    : (isBusy ? HudColors.sky : Colors.grey.shade400)));

        final statusLabel = _stateLabel(state, controller.currentEmotion, isMuted);

        return Container(
          margin: const EdgeInsets.fromLTRB(16, 10, 16, 6),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            color: HudColors.panel,
            borderRadius: BorderRadius.circular(16),
            border: Border.all(
              color: (isListening || isSpeaking)
                  ? statusColor.withValues(alpha: 0.55)
                  : Colors.white.withValues(alpha: 0.08),
            ),
            boxShadow: (isListening || isSpeaking)
                ? [
                    BoxShadow(
                      color: statusColor.withValues(alpha: 0.14),
                      blurRadius: 14,
                    ),
                  ]
                : null,
          ),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  // Animated Mic / Stop Trigger
                  InkWell(
                    onTap: () {
                      if (controller.isLiveSession) {
                        controller.stopLiveSession();
                      } else if (controller.settings.geminiLiveMode && !isBusy && !isSpeaking && !isPaused) {
                        controller.startLiveSession();
                      } else if (isListening) {
                        controller.finishListeningAndTranscribe();
                      } else if (isSpeaking || isPaused) {
                        controller.interruptAndListen();
                      } else if (!isBusy) {
                        controller.startListening();
                      }
                    },
                    borderRadius: BorderRadius.circular(20),
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                      decoration: BoxDecoration(
                        gradient: (isListening || controller.isLiveSession)
                            ? const LinearGradient(colors: [HudColors.teal, HudColors.tealDeep])
                            : (isSpeaking
                                ? const LinearGradient(colors: [HudColors.tealDeep, HudColors.sky])
                                : null),
                        color: (isListening || isSpeaking || controller.isLiveSession) ? null : HudColors.raised,
                        borderRadius: BorderRadius.circular(20),
                      ),
                      child: Row(
                        mainAxisSize: MainAxisSize.min,
                        children: [
                          Icon(
                            controller.isLiveSession
                                ? Icons.call_end_rounded
                                : (isListening
                                    ? Icons.stop_rounded
                                    : (isSpeaking ? Icons.record_voice_over_rounded : Icons.mic_rounded)),
                            size: 16,
                            color: Colors.white,
                          ),
                          const SizedBox(width: 6),
                          Text(
                            controller.isLiveSession
                                ? 'End Live'
                                : (isListening
                                    ? 'Send Voice'
                                    : (isSpeaking ? 'Interrupt' : 'Speak')),
                            style: const TextStyle(
                              color: Colors.white,
                              fontSize: 12,
                              fontWeight: FontWeight.w600,
                            ),
                          ),
                        ],
                      ),
                    ),
                  ),
                  // End Turn cleanly in Live mode without closing the stream
                  if (controller.isLiveSession && isListening) ...[
                    const SizedBox(width: 8),
                    InkWell(
                      onTap: controller.flushLiveTurn,
                      borderRadius: BorderRadius.circular(16),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                        decoration: BoxDecoration(
                          color: HudColors.raised,
                          borderRadius: BorderRadius.circular(16),
                          border: Border.all(color: HudColors.teal.withValues(alpha: 0.4)),
                        ),
                        child: const Text(
                          'Send Turn',
                          style: TextStyle(
                            color: HudColors.tealSoft,
                            fontSize: 11.5,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ),
                  ],
                  const SizedBox(width: 12),

                  // Animated Audio Waveform
                  Expanded(
                    child: SizedBox(
                      height: 28,
                      child: Row(
                        mainAxisAlignment: MainAxisAlignment.spaceEvenly,
                        crossAxisAlignment: CrossAxisAlignment.center,
                        children: controller.waveformBars.map((val) {
                          return AnimatedContainer(
                            duration: const Duration(milliseconds: 80),
                            width: 3,
                            height: (val * 26).clamp(3.0, 26.0),
                            decoration: BoxDecoration(
                              color: (isListening || isSpeaking)
                                  ? statusColor
                                  : Colors.white.withValues(alpha: 0.16),
                              borderRadius: BorderRadius.circular(2),
                            ),
                          );
                        }).toList(),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),

                  // State Badge
                  Container(
                    padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 4),
                    decoration: BoxDecoration(
                      color: statusColor.withValues(alpha: 0.15),
                      borderRadius: BorderRadius.circular(12),
                    ),
                    child: Text(
                      statusLabel,
                      style: TextStyle(color: statusColor, fontSize: 11, fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(width: 6),

                  // Pause / Resume
                  if (isSpeaking || isPaused)
                    IconButton(
                      tooltip: isPaused ? 'Resume Speaking' : 'Pause Speaking',
                      icon: Icon(
                        isPaused ? Icons.play_arrow_rounded : Icons.pause_rounded,
                        color: Colors.white,
                        size: 20,
                      ),
                      constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                      padding: EdgeInsets.zero,
                      onPressed: () => isPaused ? controller.resumeSpeaking() : controller.pauseSpeaking(),
                    ),

                  // Stop Speaking / Cancel Listening
                  if (isSpeaking || isPaused || isListening)
                    IconButton(
                      tooltip: 'Stop Voice',
                      icon: const Icon(Icons.close_rounded, color: Colors.redAccent, size: 19),
                      constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                      padding: EdgeInsets.zero,
                      onPressed: () {
                        if (controller.isLiveSession) {
                          controller.stopLiveSession();
                        } else if (isListening) {
                          controller.cancelListening();
                        } else {
                          controller.stopSpeaking();
                        }
                      },
                    ),

                  // Repeat Previous Response
                  IconButton(
                    tooltip: 'Repeat Previous Response',
                    icon: Icon(
                      Icons.replay_rounded,
                      color: controller.lastSpokenText.isNotEmpty ? Colors.white70 : Colors.white24,
                      size: 19,
                    ),
                    constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                    padding: EdgeInsets.zero,
                    onPressed: controller.lastSpokenText.isNotEmpty
                        ? () => controller.repeatLastResponse()
                        : null,
                  ),

                  // Mute / Unmute
                  IconButton(
                    tooltip: isMuted ? 'Unmute Voice' : 'Mute Voice',
                    icon: Icon(
                      isMuted ? Icons.volume_off_rounded : Icons.volume_up_rounded,
                      color: isMuted ? Colors.amberAccent : Colors.white70,
                      size: 19,
                    ),
                    constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                    padding: EdgeInsets.zero,
                    onPressed: controller.toggleMute,
                  ),

                  // Voice Personality & Controls
                  IconButton(
                    tooltip: 'Voice Personality & Controls',
                    icon: const Icon(Icons.tune_rounded, color: HudColors.tealSoft, size: 19),
                    constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                    padding: EdgeInsets.zero,
                    onPressed: onOpenVoiceSettings,
                  ),
                ],
              ),
              if (controller.currentSpokenSentence.isNotEmpty || controller.statusMessage != null) ...[
                const SizedBox(height: 6),
                Text(
                  controller.currentSpokenSentence.isNotEmpty
                      ? '"${controller.currentSpokenSentence}"'
                      : (controller.statusMessage ?? ''),
                  style: TextStyle(
                    color: Colors.grey.shade300,
                    fontSize: 11.5,
                    fontStyle: FontStyle.italic,
                  ),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ],
            ],
          ),
        );
      },
    );
  }

  String _stateLabel(VoiceSessionState state, String emotion, bool isMuted) {
    if (isMuted && state != VoiceSessionState.listening) return 'Muted';
    switch (state) {
      case VoiceSessionState.listening:
        return 'Listening...';
      case VoiceSessionState.transcribing:
        return 'Transcribing...';
      case VoiceSessionState.thinking:
        return 'Thinking...';
      case VoiceSessionState.speaking:
        return 'Speaking • ${emotion.replaceAll('_', ' ')}';
      case VoiceSessionState.paused:
        return 'Paused';
      case VoiceSessionState.idle:
        return 'Voice Ready';
    }
  }
}
