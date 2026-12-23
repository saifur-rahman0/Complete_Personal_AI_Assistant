import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/services/voice_controller.dart';

class VoiceControlsSheet extends StatelessWidget {
  final VoiceController controller;

  const VoiceControlsSheet({super.key, required this.controller});

  static Future<void> show(BuildContext context, VoiceController controller) {
    controller.loadVoices();
    return showDialog(
      context: context,
      builder: (_) => Dialog(
        backgroundColor: const Color(0xFF151928),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(20)),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 520, maxHeight: 680),
          child: VoiceControlsSheet(controller: controller),
        ),
      ),
    ).whenComplete(() => controller.applyLiveSettingsIfNeeded());
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: controller,
      builder: (context, _) {
        final s = controller.settings;
        return Padding(
          padding: const EdgeInsets.all(20),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.graphic_eq_rounded, color: HudColors.tealSoft),
                  const SizedBox(width: 10),
                  const Expanded(
                    child: Text(
                      'AI Voice & Personality Controls',
                      style: TextStyle(color: Colors.white, fontSize: 17, fontWeight: FontWeight.bold),
                    ),
                  ),
                  IconButton(
                    icon: const Icon(Icons.close_rounded, color: Colors.white60),
                    onPressed: () {
                      Navigator.pop(context);
                      controller.applyLiveSettingsIfNeeded();
                    },
                  ),
                ],
              ),
              const SizedBox(height: 12),
              Expanded(
                child: ListView(
                  children: [
                    // Voice Selector
                    Text(
                      'COMPANION VOICE & ACCENT',
                      style: TextStyle(color: Colors.grey.shade400, fontSize: 11, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 6),
                    DropdownButtonFormField<String>(
                      initialValue: controller.voices.any((v) => v.id == s.voiceId)
                          ? s.voiceId
                          : controller.voices.first.id,
                      dropdownColor: HudColors.raised,
                      decoration: InputDecoration(
                        filled: true,
                        fillColor: HudColors.panel,
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                      ),
                      style: const TextStyle(color: Colors.white, fontSize: 13),
                      items: controller.voices
                          .map((v) => DropdownMenuItem(value: v.id, child: Text(v.label, overflow: TextOverflow.ellipsis)))
                          .toList(),
                      onChanged: (val) {
                        if (val != null) {
                          controller.updateSettings(s.copyWith(voiceId: val));
                        }
                      },
                    ),
                    const SizedBox(height: 12),

                    // Language Mix Selector
                    Text(
                      'BANGLA + ENGLISH LANGUAGE STYLE',
                      style: TextStyle(color: Colors.grey.shade400, fontSize: 11, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 6),
                    SegmentedButton<String>(
                      segments: const [
                        ButtonSegment(value: 'bangla_mixed', label: Text('Bangla + EN Mix', style: TextStyle(fontSize: 11.5))),
                        ButtonSegment(value: 'english', label: Text('English', style: TextStyle(fontSize: 11.5))),
                        ButtonSegment(value: 'auto', label: Text('Auto', style: TextStyle(fontSize: 11.5))),
                      ],
                      selected: {s.languageMode},
                      onSelectionChanged: (sel) {
                        controller.updateSettings(s.copyWith(languageMode: sel.first));
                      },
                    ),
                    const SizedBox(height: 12),

                    // Live Voice Model Selector
                    Text(
                      'LIVE VOICE MODEL',
                      style: TextStyle(color: Colors.grey.shade400, fontSize: 11, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(height: 6),
                    SegmentedButton<String>(
                      segments: const [
                        ButtonSegment(value: 'auto', label: Text('Auto (4 + 1)', style: TextStyle(fontSize: 11.5))),
                        ButtonSegment(value: 'gemini-4-live', label: Text('Gemini 4 Live', style: TextStyle(fontSize: 11.5))),
                        ButtonSegment(value: 'gemini-live-1', label: Text('Gemini Live 1', style: TextStyle(fontSize: 11.5))),
                      ],
                      selected: {s.liveModel},
                      onSelectionChanged: (sel) {
                        controller.updateSettings(s.copyWith(liveModel: sel.first));
                      },
                    ),
                    const SizedBox(height: 16),

                    // Sliders
                    _SliderControl(
                      label: 'Speaking Speed',
                      valueText: '${s.speed.toStringAsFixed(2)}x',
                      value: s.speed,
                      min: 0.7,
                      max: 1.4,
                      divisions: 14,
                      onChanged: (v) => controller.updateSettings(s.copyWith(speed: v)),
                    ),
                    _SliderControl(
                      label: 'Pitch',
                      valueText: '${s.pitch >= 0 ? '+' : ''}${s.pitch} Hz',
                      value: s.pitch.toDouble(),
                      min: -15,
                      max: 15,
                      divisions: 30,
                      onChanged: (v) => controller.updateSettings(s.copyWith(pitch: v.round())),
                    ),
                    _SliderControl(
                      label: 'Voice Volume',
                      valueText: '${(s.volume * 100).round()}%',
                      value: s.volume,
                      min: 0.0,
                      max: 1.0,
                      divisions: 20,
                      onChanged: (v) => controller.updateSettings(s.copyWith(volume: v)),
                    ),
                    _SliderControl(
                      label: 'Pause Between Sentences',
                      valueText: '${s.pauseMs} ms',
                      value: s.pauseMs.toDouble(),
                      min: 100,
                      max: 1000,
                      divisions: 18,
                      onChanged: (v) => controller.updateSettings(s.copyWith(pauseMs: v.round())),
                    ),
                    _SliderControl(
                      label: 'Expressiveness',
                      valueText: '${(s.expressiveness * 100).round()}%',
                      value: s.expressiveness,
                      min: 0.0,
                      max: 1.0,
                      divisions: 10,
                      onChanged: (v) => controller.updateSettings(s.copyWith(expressiveness: v)),
                    ),
                    _SliderControl(
                      label: 'Emotional Intensity',
                      valueText: '${(s.emotionalIntensity * 100).round()}%',
                      value: s.emotionalIntensity,
                      min: 0.0,
                      max: 1.0,
                      divisions: 10,
                      onChanged: (v) => controller.updateSettings(s.copyWith(emotionalIntensity: v)),
                    ),

                    const Divider(color: Colors.white12),
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Gemini 4 Live Voice (Real-time emotional audio)', style: TextStyle(color: Colors.white, fontSize: 13)),
                      value: s.geminiLiveMode,
                      onChanged: (v) => controller.updateSettings(s.copyWith(geminiLiveMode: v)),
                    ),
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Speak AI replies automatically', style: TextStyle(color: Colors.white, fontSize: 13)),
                      value: s.autoSpeakReplies,
                      onChanged: (v) => controller.updateSettings(s.copyWith(autoSpeakReplies: v)),
                    ),
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Hands-free continuous listening (VAD)', style: TextStyle(color: Colors.white, fontSize: 13)),
                      value: s.handsFreeLoop,
                      onChanged: (v) => controller.updateSettings(s.copyWith(handsFreeLoop: v)),
                    ),
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Interrupt AI speech when I start talking', style: TextStyle(color: Colors.white, fontSize: 13)),
                      value: s.bargeInEnabled,
                      onChanged: (v) => controller.updateSettings(s.copyWith(bargeInEnabled: v)),
                    ),
                    SwitchListTile(
                      dense: true,
                      contentPadding: EdgeInsets.zero,
                      title: const Text('Auto-switch Bangla & English accents smoothly', style: TextStyle(color: Colors.white, fontSize: 13)),
                      value: s.mixBanglaEnglish,
                      onChanged: (v) => controller.updateSettings(s.copyWith(mixBanglaEnglish: v)),
                    ),
                  ],
                ),
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Expanded(
                    child: OutlinedButton.icon(
                      onPressed: controller.testVoiceSettings,
                      icon: const Icon(Icons.play_circle_outline_rounded, size: 18),
                      label: Text(s.languageMode == 'english' ? 'Test English Voice' : 'Test Bangla + EN Voice'),
                    ),
                  ),
                  const SizedBox(width: 10),
                  ElevatedButton(
                    style: ElevatedButton.styleFrom(
                      backgroundColor: HudColors.tealDeep,
                      foregroundColor: Colors.white,
                    ),
                    onPressed: () {
                      Navigator.pop(context);
                      controller.applyLiveSettingsIfNeeded();
                    },
                    child: const Text('Done'),
                  ),
                ],
              ),
            ],
          ),
        );
      },
    );
  }
}

class _SliderControl extends StatelessWidget {
  final String label;
  final String valueText;
  final double value;
  final double min;
  final double max;
  final int divisions;
  final ValueChanged<double> onChanged;

  const _SliderControl({
    required this.label,
    required this.valueText,
    required this.value,
    required this.min,
    required this.max,
    required this.divisions,
    required this.onChanged,
  });

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Row(
          children: [
            Expanded(child: Text(label, style: const TextStyle(color: Colors.white70, fontSize: 12.5))),
            Text(valueText, style: const TextStyle(color: HudColors.teal, fontSize: 12, fontWeight: FontWeight.w600)),
          ],
        ),
        SliderTheme(
          data: SliderTheme.of(context).copyWith(
            trackHeight: 3,
            thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 7),
          ),
          child: Slider(
            value: value.clamp(min, max),
            min: min,
            max: max,
            divisions: divisions,
            activeColor: HudColors.tealDeep,
            onChanged: onChanged,
          ),
        ),
      ],
    );
  }
}
