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
                    ? HudColors.amber
                    : (isBusy ? HudColors.sky : HudColors.textDim)));

        final statusLabel = _stateLabel(state, isMuted);

        return Container(
          margin: const EdgeInsets.fromLTRB(16, 10, 16, 6),
          padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
          decoration: BoxDecoration(
            color: HudColors.field,
            borderRadius: HudRadius.large,
            border: Border.all(
              color: (isListening || isSpeaking)
                  ? statusColor.withValues(alpha: 0.55)
                  : HudColors.lineSoft,
            ),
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
                    borderRadius: BorderRadius.circular(999),
                    child: Container(
                      padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 7),
                      decoration: BoxDecoration(
                        color: (isListening || isSpeaking || controller.isLiveSession) ? HudColors.tealDeep : HudColors.raised,
                        borderRadius: BorderRadius.circular(999),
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
                            color: HudColors.text,
                          ),
                          const SizedBox(width: 6),
                          Text(
                            controller.isLiveSession
                                ? 'End call'
                                : (isListening
                                    ? 'Send'
                                    : (isSpeaking ? 'Interrupt' : 'Speak')),
                            style: const TextStyle(
                              color: HudColors.text,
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
                      borderRadius: BorderRadius.circular(12),
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                        decoration: BoxDecoration(
                          color: HudColors.raised,
                          borderRadius: BorderRadius.circular(12),
                          border: Border.all(color: HudColors.teal.withValues(alpha: 0.4)),
                        ),
                        child: const Text(
                          'Send now',
                          style: TextStyle(
                            color: HudColors.tealSoft,
                            fontSize: 12,
                            fontWeight: FontWeight.w600,
                          ),
                        ),
                      ),
                    ),
                  ],
                  const SizedBox(width: 12),

                  Text(statusLabel, style: HudText.dim.copyWith(color: statusColor)),
                  const SizedBox(width: 12),

                  // The bars mean sound, so they are only there while someone speaks.
                  Expanded(
                    child: !(isListening || isSpeaking)
                        ? const SizedBox.shrink()
                        : SizedBox(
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
                              color: statusColor,
                              borderRadius: BorderRadius.circular(2),
                            ),
                          );
                        }).toList(),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),

                  // Pause / Resume
                  if (isSpeaking || isPaused)
                    IconButton(
                      tooltip: isPaused ? 'Go on' : 'Pause',
                      icon: Icon(
                        isPaused ? Icons.play_arrow_rounded : Icons.pause_rounded,
                        color: HudColors.text,
                        size: 20,
                      ),
                      constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                      padding: EdgeInsets.zero,
                      onPressed: () => isPaused ? controller.resumeSpeaking() : controller.pauseSpeaking(),
                    ),

                  // Stop Speaking / Cancel Listening
                  if (isSpeaking || isPaused || isListening)
                    IconButton(
                      tooltip: 'Stop',
                      icon: const Icon(Icons.close_rounded, color: HudColors.red, size: 19),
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
                    tooltip: 'Say it again',
                    icon: Icon(
                      Icons.replay_rounded,
                      color: controller.lastSpokenText.isNotEmpty ? HudColors.steel : HudColors.textDim,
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
                    tooltip: isMuted ? 'Turn the voice on' : 'Turn the voice off',
                    icon: Icon(
                      isMuted ? Icons.volume_off_rounded : Icons.volume_up_rounded,
                      color: isMuted ? HudColors.amber : HudColors.steel,
                      size: 19,
                    ),
                    constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                    padding: EdgeInsets.zero,
                    onPressed: controller.toggleMute,
                  ),

                  // Voice Personality & Controls
                  IconButton(
                    tooltip: 'Voice settings',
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
                    color: HudColors.steel,
                    fontSize: 12,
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

  String _stateLabel(VoiceSessionState state, bool isMuted) {
    if (isMuted && state != VoiceSessionState.listening) return 'Muted';
    switch (state) {
      case VoiceSessionState.listening:
        return 'Listening...';
      case VoiceSessionState.transcribing:
        return 'Writing it down...';
      case VoiceSessionState.thinking:
        return 'Thinking...';
      case VoiceSessionState.speaking:
        return 'Speaking';
      case VoiceSessionState.paused:
        return 'Paused';
      case VoiceSessionState.idle:
        return 'Ready';
    }
  }
}
