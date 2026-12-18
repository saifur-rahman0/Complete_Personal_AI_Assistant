class VoiceProfileItem {
  final String id;
  final String label;
  final String accent;
  final String gender;
  final String primaryVoice;
  final String description;

  const VoiceProfileItem({
    required this.id,
    required this.label,
    required this.accent,
    required this.gender,
    required this.primaryVoice,
    required this.description,
  });

  factory VoiceProfileItem.fromJson(Map<String, dynamic> json) {
    return VoiceProfileItem(
      id: json['id'] as String? ?? 'bd_mix_female',
      label: json['label'] as String? ?? 'Nabanita + Neerja',
      accent: json['accent'] as String? ?? 'Bangladeshi English & Bangla',
      gender: json['gender'] as String? ?? 'Female',
      primaryVoice: json['primary_voice'] as String? ?? 'bn-BD-NabanitaNeural',
      description: json['description'] as String? ?? '',
    );
  }
}

class VoiceSettings {
  final String voiceId;
  final String languageMode; // 'bangla_mixed', 'english', 'auto'
  final double speed; // 0.7 - 1.4
  final int pitch; // -15 - +15 Hz
  final double volume; // 0.0 - 1.0
  final int pauseMs; // 100 - 1000 ms
  final double expressiveness; // 0.0 - 1.0
  final double emotionalIntensity; // 0.0 - 1.0
  final bool mixBanglaEnglish;
  final bool autoSpeakReplies;
  final bool handsFreeLoop;
  final bool bargeInEnabled;
  final bool isMuted;
  final bool geminiLiveMode;
  final String liveModel; // 'auto', 'gemini-4-live', 'gemini-live-1'

  const VoiceSettings({
    this.voiceId = 'bd_mix_female',
    this.languageMode = 'bangla_mixed',
    this.speed = 1.0,
    this.pitch = 0,
    this.volume = 0.95,
    this.pauseMs = 320,
    this.expressiveness = 0.75,
    this.emotionalIntensity = 0.65,
    this.mixBanglaEnglish = true,
    this.autoSpeakReplies = true,
    this.handsFreeLoop = true,
    this.bargeInEnabled = true,
    this.isMuted = false,
    this.geminiLiveMode = true,
    this.liveModel = 'auto',
  });

  VoiceSettings copyWith({
    String? voiceId,
    String? languageMode,
    double? speed,
    int? pitch,
    double? volume,
    int? pauseMs,
    double? expressiveness,
    double? emotionalIntensity,
    bool? mixBanglaEnglish,
    bool? autoSpeakReplies,
    bool? handsFreeLoop,
    bool? bargeInEnabled,
    bool? isMuted,
    bool? geminiLiveMode,
    String? liveModel,
  }) {
    return VoiceSettings(
      voiceId: voiceId ?? this.voiceId,
      languageMode: languageMode ?? this.languageMode,
      speed: speed ?? this.speed,
      pitch: pitch ?? this.pitch,
      volume: volume ?? this.volume,
      pauseMs: pauseMs ?? this.pauseMs,
      expressiveness: expressiveness ?? this.expressiveness,
      emotionalIntensity: emotionalIntensity ?? this.emotionalIntensity,
      mixBanglaEnglish: mixBanglaEnglish ?? this.mixBanglaEnglish,
      autoSpeakReplies: autoSpeakReplies ?? this.autoSpeakReplies,
      handsFreeLoop: handsFreeLoop ?? this.handsFreeLoop,
      bargeInEnabled: bargeInEnabled ?? this.bargeInEnabled,
      isMuted: isMuted ?? this.isMuted,
      geminiLiveMode: geminiLiveMode ?? this.geminiLiveMode,
      liveModel: liveModel ?? this.liveModel,
    );
  }
}

class SpeechSegmentItem {
  final String text;
  final String voiceUsed;
  final int pauseAfterMs;
  final String audioBase64;

  const SpeechSegmentItem({
    required this.text,
    required this.voiceUsed,
    required this.pauseAfterMs,
    required this.audioBase64,
  });

  factory SpeechSegmentItem.fromJson(Map<String, dynamic> json) {
    return SpeechSegmentItem(
      text: json['text'] as String? ?? '',
      voiceUsed: json['voice_used'] as String? ?? '',
      pauseAfterMs: (json['pause_after_ms'] as num?)?.toInt() ?? 250,
      audioBase64: json['audio_base64'] as String? ?? '',
    );
  }
}

class VoiceSynthesisResult {
  final String emotion;
  final String voiceId;
  final List<SpeechSegmentItem> segments;

  const VoiceSynthesisResult({
    required this.emotion,
    required this.voiceId,
    required this.segments,
  });

  factory VoiceSynthesisResult.fromJson(Map<String, dynamic> json) {
    final rawSegs = (json['segments'] as List<dynamic>?) ?? [];
    return VoiceSynthesisResult(
      emotion: json['emotion'] as String? ?? 'warm_neutral',
      voiceId: json['voice_id'] as String? ?? 'bd_mix_female',
      segments: rawSegs
          .map((s) => SpeechSegmentItem.fromJson(s as Map<String, dynamic>))
          .toList(),
    );
  }
}
