import 'dart:async';
import 'dart:collection';
import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;
import 'dart:typed_data';

import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart';
import 'package:path_provider/path_provider.dart';
import 'package:personal_ai_assistant_apps/models/voice_settings.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';
import 'package:personal_ai_assistant_apps/services/windows_pcm_player.dart';
import 'package:record/record.dart';

enum VoiceSessionState {
  idle,
  listening,
  transcribing,
  thinking,
  speaking,
  paused,
}

class VoiceController extends ChangeNotifier {
  VoiceSettings _settings = const VoiceSettings();
  VoiceSessionState _state = VoiceSessionState.idle;
  List<VoiceProfileItem> _voices = const [
    VoiceProfileItem(
      id: 'bd_mix_female',
      label: 'Tanishaa + Neerja (Bangla & BD English Mix)',
      accent: 'Natural Bangladeshi English & Bangla',
      gender: 'Female',
      primaryVoice: 'bn-IN-TanishaaNeural',
      description: 'Fast, warm female companion voice for Bangla & English mixed speech.',
    ),
    VoiceProfileItem(
      id: 'bd_mix_male',
      label: 'Pradeep + Prabhat (Bangla & BD English Mix)',
      accent: 'Natural Bangladeshi English & Bangla',
      gender: 'Male',
      primaryVoice: 'bn-BD-PradeepNeural',
      description: 'Calm, confident male companion voice for mixed Bangla & English.',
    ),
    VoiceProfileItem(
      id: 'bd_female_warm',
      label: 'Nabanita (Bangladeshi Bangla & EN)',
      accent: 'Bangladeshi',
      gender: 'Female',
      primaryVoice: 'bn-BD-NabanitaNeural',
      description: 'Native Bangladeshi female voice handling Bangla and English smoothly.',
    ),
    VoiceProfileItem(
      id: 'bd_male_calm',
      label: 'Pradeep (Bangladeshi Bangla & EN)',
      accent: 'Bangladeshi',
      gender: 'Male',
      primaryVoice: 'bn-BD-PradeepNeural',
      description: 'Native Bangladeshi male voice with steady conversational pacing.',
    ),
    VoiceProfileItem(
      id: 'en_bd_female',
      label: 'Neerja Expressive (South Asian English)',
      accent: 'South Asian English',
      gender: 'Female',
      primaryVoice: 'en-IN-NeerjaExpressiveNeural',
      description: 'Friendly, expressive English companion voice.',
    ),
    VoiceProfileItem(
      id: 'en_bd_male',
      label: 'Prabhat (South Asian English)',
      accent: 'South Asian English',
      gender: 'Male',
      primaryVoice: 'en-IN-PrabhatNeural',
      description: 'Clear, steady South Asian English voice.',
    ),
    VoiceProfileItem(
      id: 'intl_ava',
      label: 'Ava (Multilingual Caring Female)',
      accent: 'Natural Multilingual',
      gender: 'Female',
      primaryVoice: 'en-US-AvaMultilingualNeural',
      description: 'Expressive, caring conversational companion voice.',
    ),
    VoiceProfileItem(
      id: 'intl_andrew',
      label: 'Andrew (Multilingual Warm Male)',
      accent: 'Natural Multilingual',
      gender: 'Male',
      primaryVoice: 'en-US-AndrewMultilingualNeural',
      description: 'Warm, confident, authentic conversational voice.',
    ),
  ];

  String _currentEmotion = 'warm_neutral';
  String _currentSpokenSentence = '';
  String _lastSpokenText = '';
  String _lastUserPrompt = '';
  String? _statusMessage;

  final List<double> _waveformBars = List<double>.filled(24, 0.12, growable: true);
  final Queue<SpeechSegmentItem> _audioQueue = Queue<SpeechSegmentItem>();

  AudioRecorder? _recorder;
  AudioPlayer? _player;
  Timer? _vadTimer;
  Timer? _speakWaveTimer;

  bool _speechDetected = false;
  int _silenceTicks = 0;
  int _listeningTicks = 0;
  int _bargeInTicks = 0;
  int _speechGeneration = 0;
  bool _streamFinished = true;
  bool _isPlayingQueue = false;
  Completer<void>? _segmentCompleter;
  Completer<void>? _queueWakeup;

  // Gemini 4 Live full-duplex WebSocket session state
  final WindowsPcmPlayer _pcmPlayer = WindowsPcmPlayer();
  bool _isLiveSession = false;
  bool _screenConsentGranted = false;
  bool _screenWatchEnabled = false;
  String _screenMode = 'drive';
  List<String>? _screenExcludedApps;
  String? _screenTargetApp;
  void Function(Map<String, dynamic> event)? onScreenEvent;
  int _liveGeneration = 0;
  static const int _liveConnectAttempts = 2;
  static const Duration _liveConnectTimeout = Duration(seconds: 8);
  static const Duration _liveReadyTimeout = Duration(seconds: 20);
  static const int _maxLiveDropsPerMinute = 3;
  final List<DateTime> _liveDropTimes = [];
  WebSocket? _liveWs;
  StreamSubscription<Uint8List>? _micStreamSub;
  StreamSubscription<dynamic>? _liveWsSub;
  final BytesBuilder _pcmPlaybackBuf = BytesBuilder(copy: false);
  final Queue<Uint8List> _liveWavQueue = Queue<Uint8List>();
  bool _isDrainingLiveWav = false;
  bool _liveTurnAudioStarted = false;
  Completer<void>? _liveWavWakeup;
  final StringBuffer _liveUserBuf = StringBuffer();
  final StringBuffer _liveAssistantBuf = StringBuffer();
  int _liveTickCount = 0;
  Timer? _liveMicWatchdog;
  int _liveChunksReceived = 0;
  bool _liveSpeechActive = false;
  int _liveQuietMs = 0;
  bool _liveNeedsReconnect = false;
  // Stonic [ears] 1.0s preroll ring buffer + 800ms hangover noise gate & [hold] echo guard
  final Queue<Uint8List> _livePrerollChunks = Queue<Uint8List>();
  int _livePrerollBytes = 0;
  int _liveHangoverMs = 0;
  double _liveNoiseFloor = 0.0025;
  int _liveHoldSpeakTicks = 0;
  DateTime? _aiPlaybackEndAt;
  final Queue<String> _recentAiPhrases = Queue<String>();

  /// Normalizes a phrase for self-echo comparison (lowercase, strips punctuation).
  static String normalizeEchoPhrase(String text) {
    return text
        .toLowerCase()
        .replaceAll(RegExp(r'[^\w\u0980-\u09FF\s]+'), ' ')
        .replaceAll(RegExp(r'\s+'), ' ')
        .trim();
  }

  void _rememberAiPhrase(String text) {
    final norm = normalizeEchoPhrase(text);
    if (norm.length < 6) return;
    _recentAiPhrases.add(norm);
    while (_recentAiPhrases.length > 8) {
      _recentAiPhrases.removeFirst();
    }
  }

  /// Returns true if `userText` strongly matches recent AI output during speech or the 2.5s tail window.
  @visibleForTesting
  bool isLikelySelfEcho(String userText, {bool forceCheck = false}) {
    final inWindow = _state == VoiceSessionState.speaking ||
        _pcmPlayer.hasPendingAudio ||
        (_aiPlaybackEndAt != null &&
            DateTime.now().difference(_aiPlaybackEndAt!).inMilliseconds < 2500);
    if (!forceCheck && !inWindow) return false;
    final norm = normalizeEchoPhrase(userText);
    if (norm.length < 4) return false;
    for (final phrase in _recentAiPhrases) {
      if (norm.length >= 8 && (phrase.contains(norm) || norm.contains(phrase))) {
        return true;
      }
      final wordsA = norm.split(' ').toSet();
      final wordsB = phrase.split(' ').toSet();
      if (wordsA.isNotEmpty && wordsB.isNotEmpty) {
        final overlap = wordsA.intersection(wordsB).length;
        final union = wordsA.union(wordsB).length;
        if (union > 0 && (overlap / union) >= 0.72) {
          return true;
        }
      }
    }
    return false;
  }

  @visibleForTesting
  void recordAiPhraseForEchoTest(String text) => _rememberAiPhrase(text);

  Future<void> Function(String transcript)? onTranscriptReady;
  void Function(String transcript)? onStreamTranscript;
  void Function(String replyText)? onStreamReply;
  void Function(String text, bool isFinal)? onLiveUserText;
  void Function(String text, bool isFinal)? onLiveAssistantText;
  Future<void> Function()? onStreamCompleted;

  VoiceSettings get settings => _settings;
  VoiceSessionState get state => _state;
  List<VoiceProfileItem> get voices => _voices;
  String get currentEmotion => _currentEmotion;
  String get currentSpokenSentence => _currentSpokenSentence;
  String get lastSpokenText => _lastSpokenText;
  String? get statusMessage => _statusMessage;
  List<double> get waveformBars => List.unmodifiable(_waveformBars);
  bool get isListening => _state == VoiceSessionState.listening;
  bool get isSpeaking => _state == VoiceSessionState.speaking;
  bool get isPaused => _state == VoiceSessionState.paused;
  bool get isLiveSession => _isLiveSession;
  bool get hasPendingLiveTurn =>
      _isLiveSession &&
      (_liveUserBuf.isNotEmpty ||
          _liveAssistantBuf.isNotEmpty ||
          _state == VoiceSessionState.speaking ||
          _state == VoiceSessionState.thinking);

  AudioRecorder _ensureRecorder() {
    _recorder ??= AudioRecorder();
    return _recorder!;
  }

  AudioPlayer _ensurePlayer() {
    if (_player == null) {
      _player = AudioPlayer();
      _player!.onPlayerComplete.listen((_) {
        if (_segmentCompleter != null && !_segmentCompleter!.isCompleted) {
          _segmentCompleter!.complete();
        }
      });
    }
    return _player!;
  }

  Future<void> loadVoices() async {
    final remote = await apiService.getVoices();
    if (remote.isNotEmpty) {
      _voices = remote;
      notifyListeners();
    }
  }

  void updateSettings(VoiceSettings next) {
    final liveRestartNeeded = _isLiveSession &&
        (next.voiceId != _settings.voiceId ||
            next.languageMode != _settings.languageMode ||
            next.speed != _settings.speed ||
            next.pitch != _settings.pitch ||
            next.pauseMs != _settings.pauseMs ||
            next.expressiveness != _settings.expressiveness ||
            next.emotionalIntensity != _settings.emotionalIntensity ||
            next.geminiLiveMode != _settings.geminiLiveMode ||
            next.liveModel != _settings.liveModel);
    if (liveRestartNeeded) {
      _liveNeedsReconnect = true;
    }
    _settings = next;
    final effectiveVol = _settings.isMuted ? 0.0 : _settings.volume;
    if (_player != null) {
      _player!.setVolume(effectiveVol);
    }
    _pcmPlayer.setVolume(effectiveVol);
    notifyListeners();
  }

  /// Reconnects an active Gemini Live session if voice/personality settings were modified.
  Future<void> applyLiveSettingsIfNeeded() async {
    if (!_liveNeedsReconnect) return;
    _liveNeedsReconnect = false;
    if (_isLiveSession) {
      await stopLiveSession();
      if (_settings.geminiLiveMode) {
        await startLiveSession();
      }
    }
  }

  /// Plays a sample phrase matching the current voice, language, speed, pitch & emotion settings.
  Future<void> testVoiceSettings() async {
    if (_settings.isMuted) {
      _statusMessage = 'Voice is muted — unmute to test playback.';
      notifyListeners();
      return;
    }
    final sample = _settings.languageMode == 'english'
        ? "Hello! I am Jarvis, speaking with your customized voice, pace, and tone. Let's get things done together!"
        : 'হ্যালো! আমি Jarvis বলছি। তোমার customized voice, speed, আর tone অনুযায়ী আমি এখন কথা বলছি!';
    await speakText(sample, userPrompt: 'Great news test sample!');
  }

  void toggleMute() {
    _settings = _settings.copyWith(isMuted: !_settings.isMuted);
    final effectiveVol = _settings.isMuted ? 0.0 : _settings.volume;
    if (_player != null) {
      _player!.setVolume(effectiveVol);
    }
    _pcmPlayer.setVolume(effectiveVol);
    if (_settings.isMuted) {
      _pcmPlayer.stop();
    }
    notifyListeners();
  }

  void notifyThinking() {
    _state = VoiceSessionState.thinking;
    _statusMessage = 'Thinking...';
    notifyListeners();
  }

  Future<String> _tempAudioPath(String name) async {
    final dir = await getTemporaryDirectory();
    return '${dir.path}${Platform.pathSeparator}$name';
  }

  /// Wraps raw 24 kHz 16-bit mono little-endian PCM bytes into a playable WAV container.
  static Uint8List pcm24kToWav(Uint8List pcmBytes) {
    const int sampleRate = 24000;
    const int channels = 1;
    const int bitsPerSample = 16;
    const int byteRate = sampleRate * channels * (bitsPerSample ~/ 8);
    const int blockAlign = channels * (bitsPerSample ~/ 8);
    final int dataLen = pcmBytes.length;
    final header = ByteData(44);
    // "RIFF"
    header.setUint8(0, 0x52);
    header.setUint8(1, 0x49);
    header.setUint8(2, 0x46);
    header.setUint8(3, 0x46);
    header.setUint32(4, 36 + dataLen, Endian.little);
    // "WAVEfmt "
    header.setUint8(8, 0x57);
    header.setUint8(9, 0x41);
    header.setUint8(10, 0x56);
    header.setUint8(11, 0x45);
    header.setUint8(12, 0x66);
    header.setUint8(13, 0x6D);
    header.setUint8(14, 0x74);
    header.setUint8(15, 0x20);
    header.setUint32(16, 16, Endian.little);
    header.setUint16(20, 1, Endian.little);
    header.setUint16(22, channels, Endian.little);
    header.setUint32(24, sampleRate, Endian.little);
    header.setUint32(28, byteRate, Endian.little);
    header.setUint16(32, blockAlign, Endian.little);
    header.setUint16(34, bitsPerSample, Endian.little);
    // "data"
    header.setUint8(36, 0x64);
    header.setUint8(37, 0x61);
    header.setUint8(38, 0x74);
    header.setUint8(39, 0x61);
    header.setUint32(40, dataLen, Endian.little);

    final out = Uint8List(44 + dataLen);
    out.setRange(0, 44, header.buffer.asUint8List());
    out.setRange(44, 44 + dataLen, pcmBytes);
    return out;
  }

  /// Toggles Stonic-style real-time Gemini 4 Live bidirectional voice session.
  Future<void> toggleLiveSession() async {
    if (_isLiveSession) {
      await stopLiveSession();
    } else {
      await startLiveSession();
    }
  }

  /// Starts real-time full-duplex Gemini 4 Live WebSocket audio streaming.
  Future<void> startLiveSession() async {
    if (_isLiveSession) return;
    await stopSpeaking(resetToIdle: false);
    _vadTimer?.cancel();

    try {
      final recorder = _ensureRecorder();
      final permitted = await recorder.hasPermission();
      if (!permitted) {
        _statusMessage = 'Microphone permission denied.';
        _state = VoiceSessionState.idle;
        notifyListeners();
        return;
      }

      _state = VoiceSessionState.thinking;
      _statusMessage = 'Connecting Gemini 4 Live...';
      notifyListeners();

      final connectedWs = await _connectLiveSocket();
      if (connectedWs == null) {
        await startListening(forceStandard: true);
        return;
      }

      _liveWs = connectedWs;
      _isLiveSession = true;
      _liveGeneration++;
      _pcmPlaybackBuf.clear();
      _liveWavQueue.clear();
      _liveUserBuf.clear();
      _liveAssistantBuf.clear();
      _liveTickCount = 0;
      _liveChunksReceived = 0;
      _liveSpeechActive = false;
      _liveQuietMs = 0;
      _liveTurnAudioStarted = false;
      _livePrerollChunks.clear();
      _livePrerollBytes = 0;
      _liveHangoverMs = 0;
      _liveHoldSpeakTicks = 0;
      _liveNoiseFloor = 0.0025;
      _aiPlaybackEndAt = null;
      _liveMicWatchdog?.cancel();
      _pcmPlayer.onTurnDrained = () {
        _aiPlaybackEndAt = DateTime.now();
        if (!_isLiveSession) return;
        _speakWaveTimer?.cancel();
        if (_state == VoiceSessionState.speaking) {
          _resetWaveform();
          _state = VoiceSessionState.listening;
          _statusMessage = 'Live • Listening...';
          notifyListeners();
        }
      };
      _pcmPlayer.setVolume(_settings.isMuted ? 0.0 : _settings.volume);

      final readyCompleter = Completer<bool>();
      final int sessionGen = _liveGeneration;

      _liveWsSub = connectedWs.listen(
        (dynamic event) {
          if (!_isLiveSession || sessionGen != _liveGeneration) return;
          if (event is List<int>) {
            _handleLiveAudioBytes(Uint8List.fromList(event));
            return;
          }
          if (event is String) {
            try {
              final data = jsonDecode(event) as Map<String, dynamic>;
              final type = data['type'] as String? ?? '';
              if (type == 'ready') {
                if (!readyCompleter.isCompleted) readyCompleter.complete(true);
                _state = VoiceSessionState.listening;
                _statusMessage = 'Live (${data['model'] ?? 'gemini-4-live'}) • Speak naturally';
                // A new session starts in preview, so it has to be told what the user chose.
                updateLiveScreenConfig();
                notifyListeners();
              } else if (type == 'fallback') {
                if (!readyCompleter.isCompleted) readyCompleter.complete(false);
                _statusMessage = 'Live unavailable — switching to STT/TTS fallback...';
                notifyListeners();
              } else if (type == 'error') {
                if (!readyCompleter.isCompleted) readyCompleter.complete(false);
                _statusMessage = (data['detail'] as String?) ?? 'Live session error';
                notifyListeners();
              } else {
                _handleLiveControlEvent(data);
              }
            } catch (_) {}
          }
        },
        onError: (_) => _onLiveSocketClosed(readyCompleter, sessionGen),
        onDone: () => _onLiveSocketClosed(readyCompleter, sessionGen),
        cancelOnError: true,
      );

      final isReady = await readyCompleter.future.timeout(_liveReadyTimeout, onTimeout: () => false);
      if (!isReady || !_isLiveSession) {
        await stopLiveSession();
        await startListening(forceStandard: true);
        return;
      }

      final micStream = await recorder.startStream(
        const RecordConfig(
          encoder: AudioEncoder.pcm16bits,
          sampleRate: 16000,
          numChannels: 1,
          bitRate: 256000,
          autoGain: true,
          echoCancel: true,
          noiseSuppress: true,
        ),
      );

      _liveMicWatchdog = Timer(const Duration(seconds: 3), () {
        if (!_isLiveSession || sessionGen != _liveGeneration) return;
        if (_liveChunksReceived == 0) {
          _statusMessage = 'Mic stream idle — switching to standard voice...';
          notifyListeners();
          unawaited(() async {
            await stopLiveSession();
            await startListening(forceStandard: true);
          }());
        }
      });

      _micStreamSub = micStream.listen(
        (Uint8List pcmChunk) {
          if (!_isLiveSession || _liveWs == null) return;
          if (pcmChunk.isNotEmpty) {
            if (_liveChunksReceived == 0) {
              _liveMicWatchdog?.cancel();
            }
            _liveChunksReceived++;
            _processLiveMicChunk(pcmChunk);
          }
        },
        onError: (_) => unawaited(stopLiveSession()),
      );
    } catch (_) {
      await stopLiveSession();
      await startListening(forceStandard: true);
    }
  }

  /// Opens the voice socket through the gateway, which is also what saves the conversation.
  Future<WebSocket?> _connectLiveSocket() async {
    final uri = apiService.buildLiveVoiceUri(
      _settings,
      screenConsentGranted: _screenConsentGranted,
      screenWatchEnabled: _screenWatchEnabled,
    );
    for (int attempt = 0; attempt < _liveConnectAttempts; attempt++) {
      final pending = WebSocket.connect(uri.toString());
      try {
        return await pending.timeout(_liveConnectTimeout);
      } on TimeoutException {
        // The socket may still open later. Close it, or a second assistant would be listening.
        unawaited(pending.then((ws) => ws.close(), onError: (_) {}));
      } catch (_) {
        await Future<void>.delayed(const Duration(milliseconds: 400));
      }
    }
    return null;
  }

  /// Reconnects when the connection drops during a conversation, so the user does not have to restart it.
  void _onLiveSocketClosed(Completer<bool> ready, int sessionGen) {
    if (sessionGen != _liveGeneration) return;
    if (!ready.isCompleted) {
      ready.complete(false);
      return;
    }
    if (!_isLiveSession) return;
    unawaited(_restartDroppedLiveSession());
  }

  Future<void> _restartDroppedLiveSession() async {
    final now = DateTime.now();
    _liveDropTimes.removeWhere((t) => now.difference(t) > const Duration(minutes: 1));
    _liveDropTimes.add(now);
    await stopLiveSession();
    if (_liveDropTimes.length > _maxLiveDropsPerMinute) {
      _statusMessage = 'Voice disconnected. Tap the mic to start again.';
      notifyListeners();
      return;
    }
    _statusMessage = 'Voice connection lost, reconnecting...';
    notifyListeners();
    await startLiveSession();
  }

  void _processLiveMicChunk(Uint8List pcmChunk) {
    if (pcmChunk.length < 4) return;
    _liveTickCount++;

    double sumSq = 0;
    final sampleCount = pcmChunk.length ~/ 2;
    final bd = ByteData.sublistView(pcmChunk);
    final step = math.max(1, sampleCount ~/ 32);
    int counted = 0;
    for (int i = 0; i < sampleCount; i += step) {
      final s = bd.getInt16(i * 2, Endian.little) / 32768.0;
      sumSq += s * s;
      counted++;
    }
    final rms = counted > 0 ? math.sqrt(sumSq / counted) : 0.0;
    final chunkMs = ((pcmChunk.length * 1000) ~/ 32000).clamp(20, 250);

    final inEchoTail = _aiPlaybackEndAt != null &&
        DateTime.now().difference(_aiPlaybackEndAt!).inMilliseconds < 450;
    final isAiSpeaking = _state == VoiceSessionState.speaking || _pcmPlayer.hasPendingAudio || inEchoTail;

    // Never retain AI speaker bleed inside the 1.0s preroll ring buffer
    if (isAiSpeaking) {
      _livePrerollChunks.clear();
      _livePrerollBytes = 0;
    } else {
      // Maintain 1.0s rolling preroll ring buffer (32,000 bytes @ 16kHz PCM16)
      _livePrerollChunks.add(pcmChunk);
      _livePrerollBytes += pcmChunk.length;
      while (_livePrerollBytes > 32000 && _livePrerollChunks.length > 1) {
        final dropped = _livePrerollChunks.removeFirst();
        _livePrerollBytes -= dropped.length;
      }
    }

    final speechThreshold = isAiSpeaking
        ? math.max(0.14, _liveNoiseFloor * 7.0)
        : math.max(0.0035, _liveNoiseFloor * 1.45);
    final isVoiced = rms > speechThreshold;

    if (!isVoiced && !isAiSpeaking) {
      _liveNoiseFloor = (_liveNoiseFloor * 0.94 + rms * 0.06).clamp(0.001, 0.015);
    }

    bool statusChanged = false;
    bool gateOpen = false;
    if (!_settings.isMuted) {
      if (isAiSpeaking) {
        // Stonic [hold] echo guard: ignore speaker bleed; only allow deliberate loud barge-in
        if (_settings.bargeInEnabled && isVoiced) {
          _liveHoldSpeakTicks++;
          if (_liveHoldSpeakTicks >= 5) {
            gateOpen = true;
            _liveHangoverMs = 1000;
          }
        } else {
          _liveHoldSpeakTicks = 0;
        }
      } else if (isVoiced) {
        _liveHoldSpeakTicks = 0;
        gateOpen = true;
        _liveHangoverMs = 1200;
        _liveSpeechActive = true;
        _liveQuietMs = 0;
        if (_state == VoiceSessionState.listening &&
            _liveUserBuf.isEmpty &&
            _statusMessage != 'Live • Hearing you...') {
          _statusMessage = 'Live • Hearing you...';
          statusChanged = true;
        }
      } else {
        _liveHoldSpeakTicks = 0;
        if (_liveHangoverMs > 0) {
          _liveHangoverMs = (_liveHangoverMs - chunkMs).clamp(0, 1200);
          gateOpen = true;
        }
        if (_liveSpeechActive && _state == VoiceSessionState.listening) {
          _liveQuietMs += chunkMs;
          if (_liveQuietMs >= 1000) {
            flushLiveTurn();
          }
        }
      }

      if (gateOpen && _liveWs != null) {
        try {
          // Flush 1.0s preroll once when speech opens so first word never clips
          if (_livePrerollChunks.length > 1) {
            final allButLast = _livePrerollChunks.toList()..removeLast();
            for (final pre in allButLast) {
              _liveWs!.add(pre);
            }
          }
          _livePrerollChunks.clear();
          _livePrerollBytes = 0;
          _liveWs!.add(pcmChunk);
        } catch (_) {}
      }
    }

    if (_liveTickCount % 2 != 0 && !statusChanged) return;
    final level = (0.08 + rms * 3.8).clamp(0.06, 1.0);
    _waveformBars.removeAt(0);
    _waveformBars.add(level);
    notifyListeners();
  }

  /// Sends a typed user message through the open Gemini 4 Live session (single-model mode).
  Future<void> sendLiveText(String text, {bool echoToChat = false}) async {
    final trimmed = text.trim();
    if (!_isLiveSession || _liveWs == null || trimmed.isEmpty) return;
    _liveSpeechActive = false;
    _liveQuietMs = 0;
    _liveTurnAudioStarted = false;
    _liveUserBuf.clear();
    _liveAssistantBuf.clear();
    _lastUserPrompt = trimmed;
    if (echoToChat) {
      onStreamTranscript?.call(trimmed);
    }
    _state = VoiceSessionState.thinking;
    _statusMessage = 'Live • Thinking...';
    notifyListeners();
    try {
      _liveWs!.add(jsonEncode({'type': 'text', 'text': trimmed}));
    } catch (_) {}
  }

  /// Lets the assistant say something by itself in the running voice conversation, as soon as nobody is speaking.
  void announceInLiveSession(String text) {
    if (!_isLiveSession || _liveWs == null) return;
    try {
      _liveWs!.add(jsonEncode({'type': 'announce', 'text': text}));
    } catch (_) {
      // The connection just ended; the alert on the screen is still there.
    }
  }

  /// Pushes live Screen Agent privacy/mode settings to the active Live WebSocket session.
  void updateLiveScreenConfig({
    bool? consentGranted,
    bool? watchEnabled,
    String? mode,
    List<String>? excludedApps,
    String? targetApp,
  }) {
    if (consentGranted != null) _screenConsentGranted = consentGranted;
    if (watchEnabled != null) _screenWatchEnabled = watchEnabled;
    if (mode != null) _screenMode = mode;
    if (excludedApps != null) _screenExcludedApps = excludedApps;
    if (targetApp != null) _screenTargetApp = targetApp;
    if (!_isLiveSession || _liveWs == null) return;
    final payload = <String, dynamic>{
      'type': 'screen_watch_config',
      'screen_consent_granted': _screenConsentGranted,
      'screen_watch_enabled': _screenWatchEnabled,
      'mode': _screenMode,
      'excluded_apps': ?_screenExcludedApps,
      'target_app': ?_screenTargetApp,
    };
    try {
      _liveWs!.add(jsonEncode(payload));
    } catch (_) {}
  }

  /// Sends the user's answer to a risky screen action. Returns false when the session is gone.
  bool answerScreenConfirmation(String confirmId, {required bool allow}) {
    if (!_isLiveSession || _liveWs == null) return false;
    try {
      _liveWs!.add(jsonEncode({'type': 'screen_confirm', 'confirm_id': confirmId, 'allow': allow}));
      return true;
    } catch (_) {
      return false;
    }
  }

  /// Sends a downscaled masked screen frame to Gemini Live when Screen Watch & consent are active.
  void sendLiveScreenFrame(String base64Data, {String mimeType = 'image/jpeg'}) {
    if (!_isLiveSession || _liveWs == null || !_screenConsentGranted || !_screenWatchEnabled) return;
    try {
      _liveWs!.add(jsonEncode({'type': 'screen_frame', 'mimeType': mimeType, 'data': base64Data}));
    } catch (_) {}
  }

  /// Signals end-of-utterance on the open Live WebSocket so Gemini responds immediately.
  void flushLiveTurn() {
    if (!_isLiveSession || _liveWs == null) return;
    _liveSpeechActive = false;
    _liveQuietMs = 0;
    _liveHangoverMs = 0;
    try {
      _liveWs!.add(jsonEncode({'type': 'audio_end'}));
      if (_state == VoiceSessionState.listening) {
        _statusMessage = 'Live • Thinking...';
        notifyListeners();
      }
    } catch (_) {}
  }

  void _handleLiveAudioBytes(Uint8List pcmOut) {
    if (_settings.isMuted) return;
    _pcmPlaybackBuf.add(pcmOut);
    if (_pcmPlayer.isSupported) {
      // 500ms (24,000B @ 24kHz PCM16) start cushion for fast first-word latency,
      // then feed 200ms+ (9,600B) chunks into Windows waveOut so winmm.dll doesn't starve under high CPU load.
      final threshold = _liveTurnAudioStarted ? 9600 : 24000;
      if (_pcmPlaybackBuf.length >= threshold) {
        _flushPcmBufferToQueue();
      }
    } else {
      final threshold = _isDrainingLiveWav || _liveWavQueue.isNotEmpty ? 72000 : 48000;
      if (_pcmPlaybackBuf.length >= threshold) {
        _flushPcmBufferToQueue();
      }
    }
  }

  void _flushPcmBufferToQueue({bool turnComplete = false}) {
    if (_pcmPlaybackBuf.isNotEmpty) {
      final allBytes = _pcmPlaybackBuf.takeBytes();
      final evenLen = allBytes.length & ~1;
      if (evenLen < allBytes.length) {
        _pcmPlaybackBuf.add(allBytes.sublist(evenLen));
      }
      if (evenLen == 0) {
        if (turnComplete && _pcmPlayer.isSupported) {
          _pcmPlayer.markTurnComplete();
        }
        return;
      }
      final raw = evenLen == allBytes.length ? allBytes : Uint8List.sublistView(allBytes, 0, evenLen);
      _liveTurnAudioStarted = true;
      if (_state != VoiceSessionState.speaking) {
        _state = VoiceSessionState.speaking;
        _statusMessage = 'Speaking (Gemini 4 Live)';
        _startSpeakingWaveformAnimation();
        notifyListeners();
      }
      if (_pcmPlayer.isSupported) {
        _pcmPlayer.setVolume(_settings.isMuted ? 0.0 : _settings.volume);
        if (_pcmPlayer.enqueuePcm(raw)) {
          if (turnComplete) {
            _pcmPlayer.markTurnComplete();
          }
          return;
        }
      }
      _liveWavQueue.add(raw);
      if (_liveWavWakeup != null && !_liveWavWakeup!.isCompleted) {
        _liveWavWakeup!.complete();
      }
      if (!_isDrainingLiveWav) {
        unawaited(_drainLiveWavQueue(_liveGeneration));
      }
    } else if (turnComplete && _pcmPlayer.isSupported) {
      _pcmPlayer.markTurnComplete();
    }
  }

  Future<void> _drainLiveWavQueue(int gen) async {
    if (_isDrainingLiveWav) return;
    _isDrainingLiveWav = true;

    try {
      final player = _ensurePlayer();
      await player.setVolume(_settings.isMuted ? 0.0 : _settings.volume);
      while (_isLiveSession && gen == _liveGeneration) {
        if (_liveWavQueue.isEmpty) {
          if (_state == VoiceSessionState.speaking) {
            _state = VoiceSessionState.listening;
            _statusMessage = 'Live • Listening...';
            notifyListeners();
          }
          _liveWavWakeup = Completer<void>();
          await _liveWavWakeup!.future.timeout(const Duration(seconds: 20), onTimeout: () {});
          continue;
        }
        // Coalesce all currently buffered PCM segments into one seamless WAV playback
        final merged = BytesBuilder(copy: false);
        while (_liveWavQueue.isNotEmpty) {
          merged.add(_liveWavQueue.removeFirst());
        }
        final wavBytes = pcm24kToWav(merged.takeBytes());
        _segmentCompleter = Completer<void>();
        try {
          await player.play(BytesSource(wavBytes));
          await _segmentCompleter!.future.timeout(const Duration(seconds: 15), onTimeout: () {});
        } catch (_) {}
      }
    } finally {
      _isDrainingLiveWav = false;
    }
  }

  void _flushLiveUserTranscript() {
    final userText = _liveUserBuf.toString().trim();
    if (userText.isNotEmpty) {
      _liveUserBuf.clear();
      _lastUserPrompt = userText;
      if (onLiveUserText != null) {
        onLiveUserText!(userText, true);
      } else {
        onStreamTranscript?.call(userText);
      }
    }
  }

  void _flushLiveAssistantTranscript() {
    final replyText = _liveAssistantBuf.toString().trim();
    if (replyText.isNotEmpty) {
      _liveAssistantBuf.clear();
      _lastSpokenText = replyText;
      _rememberAiPhrase(replyText);
      if (onLiveAssistantText != null) {
        onLiveAssistantText!(replyText, true);
      } else {
        onStreamReply?.call(replyText);
      }
    }
  }

  @visibleForTesting
  int get liveGeneration => _liveGeneration;

  @visibleForTesting
  void handleLiveControlEventForTest(Map<String, dynamic> data) => _handleLiveControlEvent(data);

  void _handleLiveControlEvent(Map<String, dynamic> data) {
    final type = data['type'] as String? ?? '';
    if (type == 'voice_activity') {
      final activity = (data['activity'] as String?) ?? '';
      if (activity == 'ACTIVITY_START') {
        _liveSpeechActive = true;
        _liveQuietMs = 0;
        if (_state == VoiceSessionState.listening) {
          _statusMessage = 'Live • Hearing you...';
          notifyListeners();
        }
      } else if (activity == 'ACTIVITY_END') {
        _liveSpeechActive = false;
        _liveQuietMs = 0;
        if (_state == VoiceSessionState.listening) {
          _statusMessage = 'Live • Thinking...';
          notifyListeners();
        }
      }
    } else if (type == 'input_transcript') {
      final t = (data['text'] as String?) ?? '';
      if (t.isNotEmpty) {
        if (isLikelySelfEcho(t)) {
          return;
        }
        _liveUserBuf.write(t);
        final current = _liveUserBuf.toString().trim();
        _statusMessage = 'You: $current';
        if (current.isNotEmpty) {
          onLiveUserText?.call(current, false);
        }
        notifyListeners();
      }
    } else if (type == 'output_transcript') {
      _flushLiveUserTranscript();
      final t = (data['text'] as String?) ?? '';
      if (t.isNotEmpty) {
        _rememberAiPhrase(t);
        _liveAssistantBuf.write(t);
        final current = _liveAssistantBuf.toString().trim();
        _currentSpokenSentence = current;
        if (current.isNotEmpty) {
          onLiveAssistantText?.call(current, false);
        }
        notifyListeners();
      }
    } else if (type == 'agent_update') {
      final agent = (data['agent'] as String? ?? 'agent').trim();
      final status = (data['status'] as String? ?? 'running').trim();
      _statusMessage = 'Agent $agent: $status...';
      notifyListeners();
    } else if (type == 'task_completed') {
      final agent = (data['agent'] as String? ?? 'agent').trim();
      final ok = data['ok'] == true;
      final text = (data['text'] as String? ?? '').trim();
      _statusMessage = ok ? '$agent finished.' : '$agent needs follow-up.';
      if (text.isNotEmpty) {
        _rememberAiPhrase(text);
      }
      if (onStreamCompleted != null) {
        unawaited(onStreamCompleted!());
      }
      notifyListeners();
    } else if (type == 'screen_event' || type == 'panic_stopped') {
      if (data['event'] == 'mode_changed' && data['mode'] is String) _screenMode = data['mode'] as String;
      if (data['event'] == 'screen_turned_on') _screenConsentGranted = _screenWatchEnabled = true;
      if (data['event'] == 'screen_turned_off') _screenWatchEnabled = false;
      onScreenEvent?.call(data);
    } else if (type == 'action_result') {
      _flushLiveUserTranscript();
      final text = (data['text'] as String? ?? '').trim();
      if (text.isNotEmpty) {
        _lastSpokenText = text;
        _rememberAiPhrase(text);
        _liveAssistantBuf.clear();
        if (onLiveAssistantText != null) {
          onLiveAssistantText!(text, true);
        } else {
          onStreamReply?.call(text);
        }
      }
      if (onStreamCompleted != null) {
        unawaited(onStreamCompleted!());
      }
    } else if (type == 'barge_in' || type == 'interrupted') {
      // Do not change _liveGeneration here: it identifies the session, and the socket listener drops
      // every event of an older generation, so the assistant would stay silent after one interruption.
      _liveTurnAudioStarted = false;
      _aiPlaybackEndAt = null;
      _pcmPlaybackBuf.clear();
      _liveWavQueue.clear();
      _speakWaveTimer?.cancel();
      _resetWaveform();
      _pcmPlayer.stop();
      if (_segmentCompleter != null && !_segmentCompleter!.isCompleted) {
        _segmentCompleter!.complete();
      }
      unawaited(_player?.stop() ?? Future.value());
      _flushLiveAssistantTranscript();
      _currentSpokenSentence = '';
      _state = VoiceSessionState.listening;
      _statusMessage = 'Listening (Interrupted)...';
      notifyListeners();
    } else if (type == 'turn_complete') {
      _flushPcmBufferToQueue(turnComplete: true);
      _liveTurnAudioStarted = false;
      _flushLiveUserTranscript();
      _flushLiveAssistantTranscript();
      _currentSpokenSentence = '';
      if (onStreamCompleted != null) {
        unawaited(onStreamCompleted!());
      }
      notifyListeners();
    }
  }

  /// Ends the voice conversation.
  ///
  /// With [stopAllWork] the server also stops what the agents are doing in the background. Without it that work goes
  /// on, and its result is told in the next conversation.
  Future<void> stopLiveSession({bool stopAllWork = false}) async {
    final wasLive = _isLiveSession;
    _isLiveSession = false;
    _liveGeneration++;
    _liveMicWatchdog?.cancel();
    _liveMicWatchdog = null;
    _liveChunksReceived = 0;
    _liveSpeechActive = false;
    _liveQuietMs = 0;
    _liveTurnAudioStarted = false;
    _livePrerollChunks.clear();
    _livePrerollBytes = 0;
    _liveHangoverMs = 0;
    _liveHoldSpeakTicks = 0;
    _recentAiPhrases.clear();
    _aiPlaybackEndAt = null;
    _pcmPlaybackBuf.clear();
    _liveWavQueue.clear();
    _pcmPlayer.stop();
    if (_liveWavWakeup != null && !_liveWavWakeup!.isCompleted) {
      _liveWavWakeup!.complete();
    }
    if (_segmentCompleter != null && !_segmentCompleter!.isCompleted) {
      _segmentCompleter!.complete();
    }

    try {
      await _micStreamSub?.cancel();
    } catch (_) {}
    _micStreamSub = null;

    try {
      if (stopAllWork) _liveWs?.add(jsonEncode({'type': 'stop'}));
      _liveWs?.add(jsonEncode({'type': 'audio_end'}));
      await _liveWs?.close();
    } catch (_) {}
    _liveWs = null;

    try {
      await _liveWsSub?.cancel();
    } catch (_) {}
    _liveWsSub = null;

    try {
      await _player?.stop();
    } catch (_) {}
    try {
      if (_recorder != null && await _recorder!.isRecording()) {
        await _recorder!.cancel();
      }
    } catch (_) {}

    _flushLiveUserTranscript();
    _flushLiveAssistantTranscript();
    _currentSpokenSentence = '';
    _resetWaveform();
    if (wasLive || _state != VoiceSessionState.idle) {
      _state = VoiceSessionState.idle;
      _statusMessage = null;
      notifyListeners();
    }
  }

  /// Starts real-time microphone listening with fast 600ms Voice Activity Detection (VAD).
  Future<void> startListening({bool forceStandard = false}) async {
    if (_settings.geminiLiveMode && !forceStandard) {
      await startLiveSession();
      return;
    }
    await stopSpeaking(resetToIdle: false);
    _vadTimer?.cancel();

    try {
      final recorder = _ensureRecorder();
      final permitted = await recorder.hasPermission();
      if (!permitted) {
        _statusMessage = 'Microphone permission denied.';
        _state = VoiceSessionState.idle;
        notifyListeners();
        return;
      }

      final path = await _tempAudioPath('jarvis_input_${DateTime.now().millisecondsSinceEpoch}.wav');
      await recorder.start(
        const RecordConfig(
          encoder: AudioEncoder.wav,
          sampleRate: 16000,
          numChannels: 1,
        ),
        path: path,
      );

      _speechDetected = false;
      _silenceTicks = 0;
      _listeningTicks = 0;
      _statusMessage = 'Listening... Speak naturally in English or Bangla';
      _state = VoiceSessionState.listening;
      notifyListeners();

      _vadTimer = Timer.periodic(const Duration(milliseconds: 100), (_) => _onVadTick());
    } catch (e) {
      _statusMessage = 'Mic error: $e';
      _state = VoiceSessionState.idle;
      notifyListeners();
    }
  }

  Future<void> _onVadTick() async {
    if (_recorder == null) return;

    try {
      final amp = await _recorder!.getAmplitude();
      final db = amp.current;
      final normalized = ((db + 55.0) / 55.0).clamp(0.05, 1.0);

      _waveformBars.removeAt(0);
      _waveformBars.add(normalized);

      if (_state == VoiceSessionState.listening) {
        _listeningTicks++;
        if (db > -45.0) {
          _speechDetected = true;
          _silenceTicks = 0;
        } else if (_speechDetected) {
          _silenceTicks++;
          // Fast 700ms end-of-utterance pause for real-time conversational turn-taking
          if (_silenceTicks >= 7) {
            await finishListeningAndTranscribe();
            return;
          }
        }
        if (_listeningTicks >= 160) {
          await finishListeningAndTranscribe();
          return;
        }
        notifyListeners();
      } else if (_state == VoiceSessionState.speaking && _settings.bargeInEnabled) {
        if (db > -15.0) {
          _bargeInTicks++;
          if (_bargeInTicks >= 3) {
            _bargeInTicks = 0;
            await interruptAndListen();
            return;
          }
        } else {
          _bargeInTicks = 0;
        }
      }
    } catch (_) {
      // Ignore transient amplitude read issues
    }
  }

  Future<void> cancelListening() async {
    _vadTimer?.cancel();
    try {
      if (_recorder != null && await _recorder!.isRecording()) {
        await _recorder!.cancel();
      }
    } catch (_) {}
    _resetWaveform();
    _state = VoiceSessionState.idle;
    _statusMessage = null;
    notifyListeners();
  }

  /// Captures spoken utterance and streams STT -> Reply -> Sentence-by-Sentence TTS in real time.
  Future<void> finishListeningAndTranscribe() async {
    _vadTimer?.cancel();
    if (_state != VoiceSessionState.listening) return;

    _state = VoiceSessionState.transcribing;
    _statusMessage = 'Processing speech...';
    notifyListeners();

    String? recordedPath;
    try {
      if (_recorder != null && await _recorder!.isRecording()) {
        recordedPath = await _recorder!.stop();
      }
    } catch (_) {}

    if (recordedPath == null || recordedPath.isEmpty) {
      _state = VoiceSessionState.idle;
      _statusMessage = 'No audio captured.';
      notifyListeners();
      return;
    }

    try {
      final file = File(recordedPath);
      if (!await file.exists()) {
        _state = VoiceSessionState.idle;
        notifyListeners();
        return;
      }

      final bytes = await file.readAsBytes();
      try {
        await file.delete();
      } catch (_) {}

      if (bytes.length < 1500) {
        _state = VoiceSessionState.idle;
        _statusMessage = 'Did not catch anything — tap mic to try again.';
        notifyListeners();
        return;
      }

      final b64 = base64Encode(bytes);
      final int gen = ++_speechGeneration;
      _audioQueue.clear();
      _streamFinished = false;
      bool receivedReply = false;

      // Single-round-trip NDJSON stream: STT -> Reply -> Streaming Audio Chunks
      await for (final event in apiService.converseVoiceStream(
        audioBase64: b64,
        settings: _settings,
        speakReply: !_settings.isMuted,
      )) {
        if (gen != _speechGeneration) break;

        final type = event['type'] as String? ?? '';
        if (type == 'transcript') {
          final text = (event['text'] as String? ?? '').trim();
          if (text.isEmpty) {
            _state = VoiceSessionState.idle;
            _statusMessage = 'Could not hear clear words.';
            notifyListeners();
            if (_settings.handsFreeLoop) await startListening();
            return;
          }
          _lastUserPrompt = text;
          _state = VoiceSessionState.thinking;
          _statusMessage = 'Heard: "$text"';
          onStreamTranscript?.call(text);
          notifyListeners();
        } else if (type == 'reply') {
          receivedReply = true;
          final replyText = (event['text'] as String? ?? '').trim();
          if (replyText.isNotEmpty) {
            _lastSpokenText = replyText;
            onStreamReply?.call(replyText);
          }
          if (!_settings.isMuted && replyText.isNotEmpty) {
            _state = VoiceSessionState.speaking;
            _startSpeakingWaveformAnimation();
            if (_settings.handsFreeLoop && _settings.bargeInEnabled) {
              unawaited(_startBargeInMonitor());
            }
            unawaited(_drainAudioQueue(gen));
          }
          notifyListeners();
        } else if (type == 'meta') {
          _currentEmotion = (event['emotion'] as String?) ?? 'warm_neutral';
          notifyListeners();
        } else if (type == 'audio_chunk') {
          final seg = SpeechSegmentItem.fromJson(event);
          _audioQueue.add(seg);
          _wakeQueue();
        } else if (type == 'error' || type == 'tts_error') {
          final detail = (event['detail'] as String?) ?? 'Voice stream error';
          _statusMessage = detail;
          if (!receivedReply) {
            onStreamReply?.call(detail);
          }
          notifyListeners();
        } else if (type == 'done') {
          _streamFinished = true;
          _wakeQueue();
        }
      }

      _streamFinished = true;
      _wakeQueue();
      if (onStreamCompleted != null) {
        unawaited(onStreamCompleted!());
      }

      if (_settings.isMuted && gen == _speechGeneration) {
        _state = VoiceSessionState.idle;
        _statusMessage = null;
        notifyListeners();
      }
    } catch (e) {
      _streamFinished = true;
      _wakeQueue();
      _state = VoiceSessionState.idle;
      _statusMessage = 'Voice error: $e';
      notifyListeners();
    }
  }

  Future<void> interruptAndListen() async {
    await stopSpeaking(resetToIdle: false);
    await startListening();
  }

  /// Sends a text prompt over a single NDJSON stream returning both reply and immediate Gemini Live audio.
  Future<void> dispatchTextWithVoiceStream({
    required String prompt,
    required void Function(String replyText) onReply,
  }) async {
    if (prompt.trim().isEmpty) return;
    _lastUserPrompt = prompt;
    await stopSpeaking(resetToIdle: false);

    final int gen = ++_speechGeneration;
    _audioQueue.clear();
    _streamFinished = false;
    bool receivedReply = false;

    _state = VoiceSessionState.thinking;
    _statusMessage = 'Thinking...';
    notifyListeners();

    try {
      await for (final event in apiService.converseVoiceStream(
        prompt: prompt,
        settings: _settings,
        speakReply: !_settings.isMuted,
      )) {
        if (gen != _speechGeneration) break;
        final type = event['type'] as String? ?? '';
        if (type == 'reply') {
          receivedReply = true;
          final replyText = (event['text'] as String? ?? '').trim();
          if (replyText.isNotEmpty) {
            _lastSpokenText = replyText;
            onReply(replyText);
          }
          if (!_settings.isMuted && replyText.isNotEmpty) {
            _state = VoiceSessionState.speaking;
            _statusMessage = 'Speaking...';
            _startSpeakingWaveformAnimation();
            unawaited(_drainAudioQueue(gen, autoContinueHandsFree: false));
          }
          notifyListeners();
        } else if (type == 'meta') {
          _currentEmotion = (event['emotion'] as String?) ?? 'warm_neutral';
          notifyListeners();
        } else if (type == 'audio_chunk') {
          _audioQueue.add(SpeechSegmentItem.fromJson(event));
          _wakeQueue();
        } else if (type == 'error' || type == 'tts_error') {
          final detail = (event['detail'] as String?) ?? 'Voice stream error';
          _statusMessage = detail;
          if (!receivedReply) {
            onReply(detail);
          }
          notifyListeners();
        } else if (type == 'done') {
          _streamFinished = true;
          _wakeQueue();
        }
      }
    } finally {
      _streamFinished = true;
      _wakeQueue();
      if (_settings.isMuted && gen == _speechGeneration) {
        _state = VoiceSessionState.idle;
        _statusMessage = null;
        notifyListeners();
      }
    }
  }

  /// Streams and speaks text sentence-by-sentence in real time.
  Future<void> speakText(String text, {String? userPrompt, bool autoContinueHandsFree = false}) async {
    if (text.trim().isEmpty) return;
    _lastSpokenText = text;
    if (userPrompt != null) _lastUserPrompt = userPrompt;

    await stopSpeaking(resetToIdle: false);
    final int gen = ++_speechGeneration;
    _audioQueue.clear();
    _streamFinished = false;

    _state = VoiceSessionState.speaking;
    _statusMessage = 'Preparing natural voice...';
    _startSpeakingWaveformAnimation();
    notifyListeners();

    if (_settings.handsFreeLoop && _settings.bargeInEnabled) {
      unawaited(_startBargeInMonitor());
    }
    unawaited(_drainAudioQueue(gen, autoContinueHandsFree: autoContinueHandsFree));

    await for (final event in apiService.synthesizeVoiceStream(
      text: text,
      settings: _settings,
      userPrompt: userPrompt ?? _lastUserPrompt,
    )) {
      if (gen != _speechGeneration) break;
      final type = event['type'] as String? ?? '';
      if (type == 'meta') {
        _currentEmotion = (event['emotion'] as String?) ?? 'warm_neutral';
        notifyListeners();
      } else if (type == 'audio_chunk') {
        _audioQueue.add(SpeechSegmentItem.fromJson(event));
        _wakeQueue();
      } else if (type == 'error') {
        _statusMessage = (event['detail'] as String?) ?? 'TTS error';
        notifyListeners();
      } else if (type == 'done') {
        _streamFinished = true;
        _wakeQueue();
      }
    }

    _streamFinished = true;
    _wakeQueue();
  }

  void _wakeQueue() {
    if (_queueWakeup != null && !_queueWakeup!.isCompleted) {
      _queueWakeup!.complete();
    }
  }

  Future<void> _drainAudioQueue(int gen, {bool autoContinueHandsFree = true}) async {
    if (_isPlayingQueue) return;
    _isPlayingQueue = true;

    try {
      final player = _ensurePlayer();
      await player.setVolume(_settings.isMuted ? 0.0 : _settings.volume);

      while (gen == _speechGeneration) {
        if (_audioQueue.isEmpty) {
          if (_streamFinished) break;
          _queueWakeup = Completer<void>();
          await _queueWakeup!.future.timeout(const Duration(seconds: 15), onTimeout: () {});
          continue;
        }

        while (_state == VoiceSessionState.paused && gen == _speechGeneration) {
          await Future.delayed(const Duration(milliseconds: 80));
        }
        if (gen != _speechGeneration) break;

        final seg = _audioQueue.removeFirst();
        _currentSpokenSentence = seg.text;
        _statusMessage = 'Speaking (${_formatEmotionLabel(_currentEmotion)})';
        notifyListeners();

        try {
          final audioBytes = base64Decode(seg.audioBase64);
          final pcmPayload = _extractPcm24kFromWav(audioBytes);
          if (pcmPayload != null && _pcmPlayer.isSupported) {
            _pcmPlayer.setVolume(_settings.isMuted ? 0.0 : _settings.volume);
            final doneCompleter = Completer<void>();
            final prevDrained = _pcmPlayer.onTurnDrained;
            _pcmPlayer.onTurnDrained = () {
              if (!doneCompleter.isCompleted) doneCompleter.complete();
              prevDrained?.call();
            };
            if (_pcmPlayer.enqueuePcm(pcmPayload)) {
              _pcmPlayer.markTurnComplete();
              await doneCompleter.future.timeout(const Duration(seconds: 35), onTimeout: () {});
            } else {
              _segmentCompleter = Completer<void>();
              await player.play(BytesSource(audioBytes));
              await _segmentCompleter!.future.timeout(const Duration(seconds: 25), onTimeout: () {});
            }
          } else {
            _segmentCompleter = Completer<void>();
            await player.play(BytesSource(audioBytes));
            await _segmentCompleter!.future.timeout(const Duration(seconds: 25), onTimeout: () {});
          }
        } catch (_) {}

        if (gen != _speechGeneration) break;
        if (seg.pauseAfterMs > 0) {
          await Future.delayed(Duration(milliseconds: seg.pauseAfterMs));
        }
      }
    } finally {
      _isPlayingQueue = false;
      if (gen == _speechGeneration) {
        _speakWaveTimer?.cancel();
        _vadTimer?.cancel();
        if (!_isLiveSession) {
          try {
            if (_recorder != null && await _recorder!.isRecording()) {
              await _recorder!.cancel();
            }
          } catch (_) {}
        }
        _currentSpokenSentence = '';
        _resetWaveform();

        if (_isLiveSession) {
          _state = VoiceSessionState.listening;
          _statusMessage = 'Live • Listening...';
          notifyListeners();
        } else if (autoContinueHandsFree && _settings.handsFreeLoop) {
          await startListening();
        } else {
          _state = VoiceSessionState.idle;
          _statusMessage = null;
          notifyListeners();
        }
      }
    }
  }

  /// Extracts raw 24 kHz 16-bit mono PCM payload if [bytes] is a matching RIFF WAV.
  static Uint8List? _extractPcm24kFromWav(Uint8List bytes) {
    if (bytes.length <= 44) return null;
    if (bytes[0] != 0x52 || bytes[1] != 0x49 || bytes[2] != 0x46 || bytes[3] != 0x46) {
      return null;
    }
    if (bytes[8] != 0x57 || bytes[9] != 0x41 || bytes[10] != 0x56 || bytes[11] != 0x45) {
      return null;
    }
    final bd = ByteData.sublistView(bytes);
    final channels = bd.getUint16(22, Endian.little);
    final sampleRate = bd.getUint32(24, Endian.little);
    final bitsPerSample = bd.getUint16(34, Endian.little);
    if (channels == 1 && sampleRate == 24000 && bitsPerSample == 16) {
      return Uint8List.sublistView(bytes, 44);
    }
    return null;
  }

  Future<void> _startBargeInMonitor() async {
    try {
      final recorder = _ensureRecorder();
      if (!await recorder.hasPermission()) return;
      if (await recorder.isRecording()) return;
      final discardPath = await _tempAudioPath('jarvis_bargein_${DateTime.now().millisecondsSinceEpoch}.wav');
      await recorder.start(
        const RecordConfig(encoder: AudioEncoder.wav, sampleRate: 16000, numChannels: 1),
        path: discardPath,
      );
      _bargeInTicks = 0;
      _vadTimer?.cancel();
      _vadTimer = Timer.periodic(const Duration(milliseconds: 100), (_) => _onVadTick());
    } catch (_) {}
  }

  void _startSpeakingWaveformAnimation() {
    _speakWaveTimer?.cancel();
    var tick = 0;
    _speakWaveTimer = Timer.periodic(const Duration(milliseconds: 90), (_) {
      if (_state != VoiceSessionState.speaking) return;
      tick++;
      for (int i = 0; i < _waveformBars.length; i++) {
        final wave = (math.sin(tick * 0.45 + i * 0.55) + 1) / 2;
        _waveformBars[i] = (0.15 + wave * 0.75 * (_settings.isMuted ? 0.15 : 1.0)).clamp(0.08, 0.95);
      }
      notifyListeners();
    });
  }

  Future<void> pauseSpeaking() async {
    if (_state != VoiceSessionState.speaking) return;
    _state = VoiceSessionState.paused;
    _statusMessage = 'Paused';
    _pcmPlayer.pause();
    try {
      await _player?.pause();
    } catch (_) {}
    notifyListeners();
  }

  Future<void> resumeSpeaking() async {
    if (_state != VoiceSessionState.paused) return;
    _state = VoiceSessionState.speaking;
    _statusMessage = 'Speaking (${_formatEmotionLabel(_currentEmotion)})';
    _pcmPlayer.resume();
    try {
      await _player?.resume();
    } catch (_) {}
    notifyListeners();
  }

  Future<void> stopSpeaking({bool resetToIdle = true}) async {
    _speechGeneration++;
    _streamFinished = true;
    _audioQueue.clear();
    _wakeQueue();
    _speakWaveTimer?.cancel();
    _pcmPlayer.stop();
    if (_segmentCompleter != null && !_segmentCompleter!.isCompleted) {
      _segmentCompleter!.complete();
    }
    try {
      await _player?.stop();
    } catch (_) {}
    if (resetToIdle) {
      _vadTimer?.cancel();
      if (!_isLiveSession) {
        try {
          if (_recorder != null && await _recorder!.isRecording()) {
            await _recorder!.cancel();
          }
        } catch (_) {}
      }
      _currentSpokenSentence = '';
      _resetWaveform();
      _state = _isLiveSession ? VoiceSessionState.listening : VoiceSessionState.idle;
      _statusMessage = _isLiveSession ? 'Live • Listening...' : null;
      notifyListeners();
    }
  }

  Future<void> repeatLastResponse() async {
    if (_lastSpokenText.isEmpty) return;
    await speakText(_lastSpokenText, userPrompt: _lastUserPrompt);
  }

  void _resetWaveform() {
    for (int i = 0; i < _waveformBars.length; i++) {
      _waveformBars[i] = 0.12;
    }
  }

  String _formatEmotionLabel(String raw) {
    switch (raw) {
      case 'happy':
        return 'Warm & Happy';
      case 'empathetic':
        return 'Empathetic & Caring';
      case 'calm':
        return 'Calm & Clear';
      case 'enthusiastic':
        return 'Enthusiastic';
      default:
        return 'Warm & Natural';
    }
  }

  @override
  void dispose() {
    _isLiveSession = false;
    _liveGeneration++;
    _micStreamSub?.cancel();
    _liveWsSub?.cancel();
    _liveWs?.close();
    _vadTimer?.cancel();
    _speakWaveTimer?.cancel();
    _recorder?.dispose();
    _player?.dispose();
    _pcmPlayer.dispose();
    super.dispose();
  }
}

final voiceController = VoiceController();
