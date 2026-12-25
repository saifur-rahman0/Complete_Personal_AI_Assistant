import 'dart:async';
import 'dart:convert';
import 'dart:io';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/models/approval.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/models/memory.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/models/visual.dart';
import 'package:personal_ai_assistant_apps/models/today_item.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';
import 'package:personal_ai_assistant_apps/services/notes_controller.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/services/voice_controller.dart';
import 'package:personal_ai_assistant_apps/views/notes_view.dart';
import 'package:personal_ai_assistant_apps/views/planner_view.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/planner_editor.dart';
import 'package:personal_ai_assistant_apps/widgets/planner/reminder_alerts.dart';
import 'package:personal_ai_assistant_apps/views/file_index_explorer_view.dart';
import 'package:personal_ai_assistant_apps/views/skills_plugins_view.dart';
import 'package:personal_ai_assistant_apps/views/workspace_views.dart';
import 'package:personal_ai_assistant_apps/widgets/app_sidebar.dart';
import 'package:personal_ai_assistant_apps/widgets/command_input.dart';
import 'package:personal_ai_assistant_apps/widgets/device_sync_dialog.dart';
import 'package:personal_ai_assistant_apps/widgets/dynamic_chat_bubble.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/assistant_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/circuit_nav.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/command_hub.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/conversation_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_top_bar.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/today_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/visual_view.dart';
import 'package:personal_ai_assistant_apps/widgets/mini_hud_overlay.dart';
import 'package:personal_ai_assistant_apps/widgets/screen_companion_overlay.dart';
import 'package:personal_ai_assistant_apps/widgets/voice_bar_widget.dart';
import 'package:personal_ai_assistant_apps/widgets/voice_controls_sheet.dart';

class HomeView extends StatefulWidget {
  const HomeView({super.key});

  @override
  State<HomeView> createState() => _HomeViewState();
}

class _HomeViewState extends State<HomeView> {
  List<TaskItem> _tasks = [];
  List<ApprovalItem> _pendingApprovals = [];
  late final PlannerController _planner = PlannerController(apiService.plannerRequest)..addListener(_onPlannerChanged);
  late final NotesController _notes = NotesController(apiService.plannerRequest);
  List<MemoryEntryItem> _memories = [];
  List<Map<String, dynamic>> _pairedDevices = [];
  List<Map<String, dynamic>> _auditLogs = [];
  Map<String, dynamic>? _clusterHealth;
  List<AgentWorkerItem> _agentWorkers = [];
  List<AgentTraceItem> _agentTraces = [];
  List<AgentMessageItem> _agentMessages = [];
  List<VisualDiagram> _visuals = [];
  String? _freshVisualId;
  CharacterProfileItem _character = const CharacterProfileItem();
  DeviceActivityItem? _deviceActivity;

  WebSocket? _eventsWs;
  StreamSubscription<dynamic>? _eventsWsSub;
  bool _disposed = false;

  final List<Map<String, String>> _messages = [
    {
      'role': 'assistant',
      'text': 'Hello! I am Jarvis, your personal AI assistant. Give me file commands, ask questions, or check system telemetry.',
      'created_at': DateTime.now().toIso8601String(),
    }
  ];

  final ScrollController _chatScrollController = ScrollController();
  final TextEditingController _historySearchController = TextEditingController();
  String _chatSearchQuery = '';

  bool _isLoading = false;
  bool _isResolvingApproval = false;
  bool _isBackendOnline = false;
  bool _isRefreshing = false;
  bool _queuedRefresh = false;
  bool _queuedForceFull = false;
  bool _queuedSilent = true;
  bool _isQuietMode = false;
  bool _isSleepMode = false;
  bool _isMiniHudMode = false;

  // Freefall / Skydive Screen Computer-Use state
  ComputerUseModeUi _screenMode = ComputerUseModeUi.drive;
  bool _screenConsentGranted = false;
  bool _screenWatchEnabled = false;
  List<String> _excludedApps = List<String>.from(kDefaultExcludedApps);
  String _privateAppScope = '';
  String _screenOverlayStatus = 'Done';
  final List<ScreenCompanionStep> _screenSteps = [];
  String? _guideTargetLabel;
  int? _guideTargetX;
  int? _guideTargetY;

  static const _plannerTab = 9;
  static const _notesTab = 10;

  int _selectedTab = 0;

  /// True while the conversation is shown next to the page, so there is no need to leave the page for it.
  bool _hasChatColumn = false;

  /// Whether the home page has room for the hub, where diagrams are shown.
  bool _hasHub = false;

  double? _cpuPercent;
  double? _ramPercent;
  double? _ramTotalGb;
  int? _batteryPercent;
  final List<double> _cpuHistory = [];

  Timer? _clockTimer;
  Timer? _pendingTaskPollTimer;
  int _pendingTaskPollsRemaining = 0;
  DateTime _now = DateTime.now();
  int _pollTick = 0;
  int? _liveUserBubbleIndex;
  int? _liveAssistantBubbleIndex;

  @override
  void initState() {
    super.initState();
    voiceController.onScreenEvent = (ev) {
      if (!mounted) return;
      final evType = (ev['event'] ?? ev['type'] ?? '').toString();
      final lbl = (ev['label'] ?? ev['reason'] ?? (evType == 'panic_stopped' ? 'Stopped' : '')).toString().trim();
      setState(() {
        if (evType == 'panic_stopped') {
          _screenOverlayStatus = 'Stopped';
          _screenWatchEnabled = false;
          _guideTargetLabel = null;
          _guideTargetX = null;
          _guideTargetY = null;
        } else if (evType == 'mode_changed' && ev['mode'] != null) {
          final modeWire = ev['mode'].toString();
          _screenMode = ComputerUseModeUi.values.firstWhere(
            (m) => m.wireValue == modeWire,
            orElse: () => _screenMode,
          );
        } else if (evType == 'screen_turned_on') {
          _screenConsentGranted = true;
          _screenWatchEnabled = true;
          _screenOverlayStatus = 'Listening';
        } else if (evType == 'screen_turned_off') {
          _screenWatchEnabled = false;
          _screenOverlayStatus = 'Paused';
        } else if (evType == 'screen_inspected') {
          _screenOverlayStatus = 'Listening';
        } else if (evType == 'screen_action_executed') {
          _screenOverlayStatus = 'Acting';
          if (ev['guide_label'] != null) {
            _guideTargetLabel = ev['guide_label'].toString();
            _guideTargetX = (ev['target_x'] as num?)?.toInt();
            _guideTargetY = (ev['target_y'] as num?)?.toInt();
          }
        } else if (evType == 'safety_confirm_required') {
          _screenOverlayStatus = 'Paused';
        }
        // Answered by voice: the Allow button for it must go away.
        final resolved = ev['resolved_confirm_id'];
        if (resolved != null) _screenSteps.removeWhere((s) => s.confirmId == resolved);
        if (lbl.isEmpty) return; // nothing the user could read
        _screenSteps.add(
          ScreenCompanionStep(
            id: 'srv_${DateTime.now().microsecondsSinceEpoch}',
            event: evType,
            label: lbl,
            requiresConfirmation: ev['requires_confirmation'] == true,
            confirmId: ev['confirm_id'] as String?,
          ),
        );
        if (_screenSteps.length > 25) _screenSteps.removeAt(0);
      });
    };
    voiceController.onTranscriptReady = (transcript) async {
      await _handleCommand(transcript, voiceMode: true, switchToChat: true);
    };
    voiceController.onStreamTranscript = (transcript) {
      if (!mounted) return;
      setState(() {
        if (_isSleepMode) _isSleepMode = false;
        if (_selectedTab == 0 && !_hasChatColumn) _selectedTab = 1;
        _messages.add({
          'role': 'user',
          'text': transcript,
          'created_at': DateTime.now().toIso8601String(),
        });
      });
      _scrollChatToBottom();
    };
    voiceController.onStreamReply = (replyText) {
      if (!mounted) return;
      setState(() {
        _messages.add({
          'role': 'assistant',
          'text': replyText,
          'created_at': DateTime.now().toIso8601String(),
        });
      });
      _scrollChatToBottom();
    };
    voiceController.onLiveUserText = (text, isFinal) {
      if (!mounted || text.isEmpty) return;
      setState(() {
        if (_isSleepMode) _isSleepMode = false;
        if (_selectedTab == 0 && !_hasChatColumn) _selectedTab = 1;
        if (_liveUserBubbleIndex != null && _liveUserBubbleIndex! < _messages.length) {
          _messages[_liveUserBubbleIndex!]['text'] = text;
        } else {
          _messages.add({
            'role': 'user',
            'text': text,
            'created_at': DateTime.now().toIso8601String(),
          });
          _liveUserBubbleIndex = _messages.length - 1;
        }
        if (isFinal) {
          _liveUserBubbleIndex = null;
        }
      });
      _scrollChatToBottom();
    };
    voiceController.onLiveAssistantText = (text, isFinal) {
      if (!mounted || text.isEmpty) return;
      setState(() {
        if (_liveAssistantBubbleIndex != null && _liveAssistantBubbleIndex! < _messages.length) {
          _messages[_liveAssistantBubbleIndex!]['text'] = text;
        } else {
          _messages.add({
            'role': 'assistant',
            'text': text,
            'created_at': DateTime.now().toIso8601String(),
          });
          _liveAssistantBubbleIndex = _messages.length - 1;
        }
        if (isFinal) {
          _liveAssistantBubbleIndex = null;
        }
      });
      _scrollChatToBottom();
    };
    voiceController.onStreamCompleted = () async {
      await _refreshData(silent: true, forceMemories: true);
      Future.delayed(const Duration(seconds: 2), () {
        if (mounted) _refreshData(silent: true, forceMemories: true);
      });
    };
    _refreshData();
    _clockTimer = Timer.periodic(const Duration(seconds: 30), (_) {
      if (mounted) setState(() => _now = DateTime.now());
    });
  }

  void _onPlannerChanged() {
    if (mounted) setState(() {});
  }

  Future<void> _connectEventStream() async {
    if (_disposed || _eventsWs != null) return;
    try {
      final ws = await WebSocket.connect(apiService.buildEventsWsUri().toString()).timeout(const Duration(seconds: 4));
      if (_disposed) {
        await ws.close();
        return;
      }
      _eventsWs = ws;
      _eventsWsSub = ws.listen(
        (dynamic raw) {
          if (!mounted || raw is! String) return;
          try {
            final ev = jsonDecode(raw) as Map<String, dynamic>;
            _handleGatewayEvent(ev);
          } catch (_) {}
        },
        onError: (_) => _disconnectEventStream(),
        onDone: () => _disconnectEventStream(),
        cancelOnError: true,
      );
    } catch (_) {
      // Offline tests / startup tolerate no live WS silently
    }
  }

  void _disconnectEventStream() {
    _eventsWsSub?.cancel();
    _eventsWsSub = null;
    try {
      _eventsWs?.close();
    } catch (_) {}
    _eventsWs = null;
  }

  void _handleGatewayEvent(Map<String, dynamic> ev) {
    final type = ev['event_type'] as String? ?? '';
    final payload = (ev['payload'] as Map<String, dynamic>?) ?? {};

    if (type == 'character.state_changed' && payload['character'] is Map<String, dynamic>) {
      setState(() {
        _character = CharacterProfileItem.fromJson(payload['character'] as Map<String, dynamic>);
      });
      return;
    }

    if (type == 'planner.updated' && payload['kind'] == 'note') {
      unawaited(_notes.refresh());
      return;
    }

    if (type == 'planner.updated' || type == 'reminder.due') {
      unawaited(_planner.refresh());
      return;
    }

    if (type == 'visual.created') {
      final visual = VisualDiagram.tryParse(payload['visual']);
      if (visual != null) _showNewVisual(visual);
      return;
    }

    if (type == 'telemetry.updated' && payload['activity'] is Map<String, dynamic>) {
      final snap = DeviceActivityItem.fromJson(payload['activity'] as Map<String, dynamic>);
      setState(() {
        _deviceActivity = snap;
        _cpuPercent = snap.cpuPercent;
        _ramPercent = snap.ramPercent;
        if (snap.batteryPercent != null) _batteryPercent = snap.batteryPercent;
      });
      return;
    }

    if (type == 'proactive.checkin' || (type == 'agent.completed' && payload['job_id'] != null)) {
      final msg = (payload['message'] as String? ?? '').trim();
      final mood = payload['mood'] as String?;
      if (mood != null) {
        setState(() {
          _character = CharacterProfileItem(
            name: _character.name,
            personaTagline: _character.personaTagline,
            warmth: _character.warmth,
            playfulness: _character.playfulness,
            proactiveEnabled: _character.proactiveEnabled,
            awarenessEnabled: _character.awarenessEnabled,
            cameraAwarenessEnabled: _character.cameraAwarenessEnabled,
            screenAutoEnabled: _character.screenAutoEnabled,
            mood: mood,
          );
        });
      }
      if (payload['in_live_session'] == true && voiceController.isLiveSession) {
        // The running voice conversation says it and shows it, so a second copy here would only repeat it.
        if (msg.isNotEmpty && !_isQuietMode && !voiceController.settings.isMuted) {
          voiceController.announceInLiveSession(msg);
        }
      } else if (msg.isNotEmpty) {
        setState(() {
          _messages.add({
            'role': 'assistant',
            'text': msg,
            'created_at': DateTime.now().toIso8601String(),
          });
        });
        _scrollChatToBottom();

        final speakAloud = payload['speak_aloud'] as bool? ?? true;
        final canSpeak = speakAloud &&
            !_isQuietMode &&
            !_isSleepMode &&
            !voiceController.settings.isMuted &&
            !voiceController.isListening &&
            !voiceController.isSpeaking;
        if (canSpeak) {
          unawaited(voiceController.speakText(msg));
        } else if (payload['reason'] == 'reminder_due' && !_isQuietMode && !voiceController.settings.isMuted) {
          // During a voice conversation the live voice says it; a second voice would talk over it.
          voiceController.announceInLiveSession(msg);
        }
      }
      unawaited(_refreshData(silent: true, forceMemories: true));
      return;
    }

    if (type == 'queue.updated' ||
        type == 'agent.progress' ||
        type == 'agent.completed' ||
        type == 'task.status_changed' ||
        type == 'approval.requested' ||
        type == 'approval.resolved') {
      if (type == 'agent.completed' && payload['task'] is Map<String, dynamic>) {
        final tMap = payload['task'] as Map<String, dynamic>;
        final tid = (tMap['id'] as String? ?? '').trim();
        final tsum = (tMap['result_summary'] as String? ?? '').trim();
        final tstat = (tMap['status'] as String? ?? '').toLowerCase();
        if (tid.isNotEmpty && tsum.isNotEmpty && tstat == 'completed') {
          var updatedInline = false;
          setState(() {
            for (var i = _messages.length - 1; i >= 0; i--) {
              final curText = _messages[i]['text'] ?? '';
              if (_messages[i]['role'] == 'assistant' && curText.contains(tid)) {
                _messages[i] = {..._messages[i], 'text': tsum};
                updatedInline = true;
                break;
              }
            }
          });
          if (updatedInline) _scrollChatToBottom();
        }
      }
      unawaited(_refreshData(silent: true, forceMemories: _selectedTab == 3));
    }
  }

  @override
  void dispose() {
    _disposed = true;
    _disconnectEventStream();
    voiceController.onTranscriptReady = null;
    voiceController.onStreamTranscript = null;
    voiceController.onStreamReply = null;
    voiceController.onLiveUserText = null;
    voiceController.onLiveAssistantText = null;
    voiceController.onStreamCompleted = null;
    _clockTimer?.cancel();
    _planner.dispose();
    _notes.dispose();
    _pendingTaskPollTimer?.cancel();
    _chatScrollController.dispose();
    _historySearchController.dispose();
    super.dispose();
  }

  void _showNewVisual(VisualDiagram visual) {
    if (_visuals.any((v) => v.id == visual.id)) return;
    setState(() {
      _visuals = [visual, ..._visuals];
      _freshVisualId = visual.id;
      if (_hasHub || _isMiniHudMode) _selectedTab = 0;
    });
    if (!_hasHub && !_isMiniHudMode) unawaited(showVisualDialog(context, visual));
  }

  Future<void> _deleteVisual(VisualDiagram visual) async {
    final deleted = await apiService.deleteVisual(visual.id);
    if (!mounted) return;
    if (deleted) {
      setState(() => _visuals = [for (final v in _visuals) if (v.id != visual.id) v]);
    } else {
      ScaffoldMessenger.of(context).showSnackBar(const SnackBar(content: Text('Could not delete the drawing. Try again.')));
    }
  }

  void _selectTab(int idx) {
    setState(() => _selectedTab = idx);
    if (idx == 2 || idx == 3 || idx == 4) {
      _refreshData(forceMemories: true);
    }
  }

  void _schedulePendingTaskPoll() {
    if (_pendingTaskPollsRemaining <= 0 || _pendingTaskPollTimer != null) return;
    _pendingTaskPollTimer = Timer(const Duration(milliseconds: 1500), () {
      _pendingTaskPollTimer = null;
      if (!mounted) return;
      _pendingTaskPollsRemaining = (_pendingTaskPollsRemaining - 1).clamp(0, 6);
      _refreshData(silent: true, forceMemories: true);
    });
  }

  void _openVoiceSettings() {
    VoiceControlsSheet.show(context, voiceController);
  }

  void _toggleMicFromUi() {
    if (voiceController.isLiveSession) {
      voiceController.stopLiveSession();
    } else if (voiceController.settings.geminiLiveMode) {
      voiceController.startLiveSession();
    } else if (voiceController.isListening) {
      voiceController.finishListeningAndTranscribe();
    } else if (voiceController.isSpeaking || voiceController.isPaused) {
      voiceController.interruptAndListen();
    } else {
      voiceController.startListening();
    }
  }

  void _showSyncDialog() {
    showDialog(
      context: context,
      builder: (context) => DeviceSyncDialog(
        onSyncCompleted: () => _refreshData(),
      ),
    );
  }

  void _extractTelemetryFromTasks(List<TaskItem> tasks) {
    for (final t in tasks) {
      if (!t.isCompleted) continue;

      if (t.resultData != null && t.resultData!['type'] == 'system_telemetry') {
        final cpu = (t.resultData!['cpu_percent'] as num?)?.toDouble();
        final ram = (t.resultData!['memory_used_percent'] as num?)?.toDouble();
        final ramGb = (t.resultData!['memory_total_gb'] as num?)?.toDouble();
        final bat = (t.resultData!['battery_percent'] as num?)?.toInt();
        if (cpu != null) {
          _cpuPercent = cpu;
          if (_cpuHistory.isEmpty || _cpuHistory.last != cpu) {
            _cpuHistory.add(cpu);
            if (_cpuHistory.length > 18) _cpuHistory.removeAt(0);
          }
        }
        if (ram != null) _ramPercent = ram;
        if (ramGb != null) _ramTotalGb = ramGb;
        if (bat != null) _batteryPercent = bat;
        return;
      }

      final summary = t.resultSummary ?? '';
      if (summary.startsWith('System Telemetry:')) {
        final cpuM = RegExp(r'CPU:\s*([\d.]+)%').firstMatch(summary);
        final ramM = RegExp(r'RAM:\s*([\d.]+)%').firstMatch(summary);
        final batM = RegExp(r'Battery:\s*(\d+)%').firstMatch(summary);
        final cpuVal = double.tryParse(cpuM?.group(1) ?? '');
        final ramVal = double.tryParse(ramM?.group(1) ?? '');
        final batVal = int.tryParse(batM?.group(1) ?? '');
        if (cpuVal != null) {
          _cpuPercent = cpuVal;
          if (_cpuHistory.isEmpty || _cpuHistory.last != cpuVal) {
            _cpuHistory.add(cpuVal);
            if (_cpuHistory.length > 18) _cpuHistory.removeAt(0);
          }
        }
        if (ramVal != null) _ramPercent = ramVal;
        if (batVal != null) _batteryPercent = batVal;
        return;
      }
    }
  }

  Future<void> _refreshData({bool silent = false, bool forceMemories = false}) async {
    if (_isRefreshing) {
      _queuedRefresh = true;
      _queuedForceFull = _queuedForceFull || !silent || forceMemories;
      _queuedSilent = _queuedSilent && silent;
      return;
    }
    _isRefreshing = true;

    try {
      final online = await apiService.checkHealth();
      if (!mounted) return;

      if (online) {
        final bool fetchFull =
            !silent || forceMemories || _selectedTab == 2 || _selectedTab == 3 || _selectedTab == 4 || (_pollTick % 4 == 0);
        if (silent) {
          _pollTick++;
        }

        final results = fetchFull
            ? await Future.wait([
                apiService.getTasks(),
                apiService.getPendingApprovals(),
                apiService.getChatHistory(query: _chatSearchQuery.isEmpty ? null : _chatSearchQuery),
                _planner.refresh(),
                apiService.getMemories(),
                apiService.getPairedDevices(),
                apiService.getClusterHealth(),
                apiService.getAuditLogs(limit: 15),
                apiService.getAgentsStatus(),
                apiService.getVisuals(),
                _notes.refresh(),
              ])
            : await Future.wait([
                apiService.getTasks(),
                apiService.getPendingApprovals(),
                apiService.getChatHistory(query: _chatSearchQuery.isEmpty ? null : _chatSearchQuery),
              ]);

        if (!mounted) return;
        final tasks = results[0] as List<TaskItem>;
        final approvals = results[1] as List<ApprovalItem>;
        final sharedChats = results[2] as List<Map<String, String>>;
        final memories = fetchFull ? results[4] as List<MemoryEntryItem> : _memories;
        final devices = fetchFull ? results[5] as List<Map<String, dynamic>> : _pairedDevices;
        final cluster = fetchFull ? results[6] as Map<String, dynamic>? : _clusterHealth;
        final audits = fetchFull ? results[7] as List<Map<String, dynamic>> : _auditLogs;
        final agentPayload = fetchFull ? results[8] as Map<String, dynamic>? : null;
        final visuals = fetchFull ? results[9] as List<VisualDiagram>? : null;

        setState(() {
          _isBackendOnline = true;
          _tasks = tasks;
          _pendingApprovals = approvals;
          _memories = memories;
          _pairedDevices = devices;
          _clusterHealth = cluster;
          _auditLogs = audits;
          if (visuals != null) {
            // This list may have been requested just before the newest drawing arrived.
            final missing = _visuals.where((v) => v.id == _freshVisualId && !visuals.any((other) => other.id == v.id));
            _visuals = [...missing, ...visuals];
          }
          if (agentPayload != null) {
            final rawWorkers = (agentPayload['workers'] as List<dynamic>?) ?? [];
            _agentWorkers = rawWorkers
                .map((w) => AgentWorkerItem.fromJson(w as Map<String, dynamic>))
                .toList();
            final rawTraces = (agentPayload['traces'] as List<dynamic>?) ?? [];
            _agentTraces = rawTraces
                .map((t) => AgentTraceItem.fromJson(t as Map<String, dynamic>))
                .toList();
            final rawMsgs = (agentPayload['messages'] as List<dynamic>?) ?? [];
            _agentMessages = rawMsgs
                .map((m) => AgentMessageItem.fromJson(m as Map<String, dynamic>))
                .toList();
            if (agentPayload['character'] is Map<String, dynamic>) {
              _character = CharacterProfileItem.fromJson(agentPayload['character'] as Map<String, dynamic>);
            }
            if (agentPayload['activity'] is Map<String, dynamic>) {
              _deviceActivity = DeviceActivityItem.fromJson(agentPayload['activity'] as Map<String, dynamic>);
            }
          }

          _extractTelemetryFromTasks(tasks);

          if ((sharedChats.isNotEmpty || _chatSearchQuery.isNotEmpty) && !voiceController.hasPendingLiveTurn) {
            _messages.clear();
            _messages.addAll(sharedChats);
            _liveUserBubbleIndex = null;
            _liveAssistantBubbleIndex = null;
          }
          for (final task in tasks) {
            if (task.status.toLowerCase() == 'completed' &&
                task.resultSummary != null &&
                task.resultSummary!.isNotEmpty) {
              for (int i = 0; i < _messages.length; i++) {
                final text = _messages[i]['text'] ?? '';
                if (text.contains('Task ID: ${task.id}')) {
                  _messages[i]['text'] = task.resultSummary!;
                }
              }
            }
          }
        });
        if (tasks.any((t) => t.isRunning || t.isPending)) {
          if (_pendingTaskPollsRemaining == 0) {
            _pendingTaskPollsRemaining = 4;
          }
          _schedulePendingTaskPoll();
        } else {
          _pendingTaskPollsRemaining = 0;
        }
        if (_eventsWs == null) {
          unawaited(_connectEventStream());
        }
      } else {
        if (!mounted) return;
        setState(() => _isBackendOnline = false);
      }
    } catch (_) {
      // Gracefully handle transient network failures
    } finally {
      _isRefreshing = false;
      if (_queuedRefresh && mounted) {
        final nextSilent = _queuedSilent;
        final nextForce = _queuedForceFull;
        _queuedRefresh = false;
        _queuedForceFull = false;
        _queuedSilent = true;
        unawaited(_refreshData(silent: nextSilent, forceMemories: nextForce));
      }
    }
  }

  Future<void> _handleCommand(
    String prompt, {
    bool switchToChat = true,
    bool voiceMode = false,
  }) async {
    setState(() {
      _isLoading = true;
      if (_isSleepMode) _isSleepMode = false;
      if (switchToChat && !_hasChatColumn && (_selectedTab == 0 || _selectedTab == 5)) {
        _selectedTab = 1;
      }
      _messages.add({
        'role': 'user',
        'text': prompt,
        'created_at': DateTime.now().toIso8601String(),
      });
    });

    if (voiceMode) {
      voiceController.notifyThinking();
    }

    _scrollChatToBottom();

    try {
      // Single-model path: if Gemini 4 Live session is already open, send typed prompts
      // directly into the same Live WebSocket instead of calling a second model + TTS stream.
      if (voiceController.isLiveSession && !_isQuietMode && !voiceController.settings.isMuted) {
        await voiceController.sendLiveText(prompt);
        return;
      }

      final shouldSpeak = voiceMode || voiceController.settings.autoSpeakReplies;
      if (shouldSpeak && !_isQuietMode && !voiceController.settings.isMuted) {
        await voiceController.dispatchTextWithVoiceStream(
          prompt: prompt,
          onReply: (messageText) {
            if (!mounted) return;
            setState(() {
              _messages.add({
                'role': 'assistant',
                'text': messageText,
                'created_at': DateTime.now().toIso8601String(),
              });
            });
            _scrollChatToBottom();
          },
        );
        await _refreshData(silent: true, forceMemories: true);
        Future.delayed(const Duration(seconds: 2), () {
          if (mounted) _refreshData(silent: true, forceMemories: true);
        });
        return;
      }

      final result = await apiService.dispatchPrompt(
        prompt,
        voiceMode: false,
        languageMode: voiceController.settings.languageMode,
        emotionalIntensity: voiceController.settings.emotionalIntensity,
      );
      if (!mounted) return;

      final hasFileLinks = result.message.contains('file://');
      final messageText = (!hasFileLinks &&
              result.createdTask != null &&
              result.createdTask!.status.toLowerCase() == 'completed' &&
              result.createdTask!.resultSummary != null &&
              result.createdTask!.resultSummary!.isNotEmpty)
          ? result.createdTask!.resultSummary!
          : result.message;

      setState(() {
        _messages.add({
          'role': 'assistant',
          'text': messageText,
          'created_at': DateTime.now().toIso8601String(),
        });
      });
      _scrollChatToBottom();

      await _refreshData(silent: true, forceMemories: true);
      Future.delayed(const Duration(seconds: 2), () {
        if (mounted) _refreshData(silent: true, forceMemories: true);
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _messages.add({
          'role': 'assistant',
          'text': 'Error connecting to backend: $e',
          'created_at': DateTime.now().toIso8601String(),
        });
      });
    } finally {
      if (mounted) {
        setState(() => _isLoading = false);
      }
    }
  }

  void _scrollChatToBottom() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (_chatScrollController.hasClients) {
        _chatScrollController.animateTo(
          0.0,
          duration: const Duration(milliseconds: 220),
          curve: Curves.easeOut,
        );
      }
    });
  }

  Future<void> _handleResolveApproval(ApprovalItem approval, bool approved) async {
    setState(() => _isResolvingApproval = true);
    await apiService.resolveApproval(approval.id, approved);

    if (!mounted) return;
    setState(() => _isResolvingApproval = false);

    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(approved ? 'Action approved. Resuming execution...' : 'Action rejected.'),
        backgroundColor: approved ? Colors.teal : Colors.redAccent,
        duration: const Duration(seconds: 2),
      ),
    );
    await _refreshData();
  }

  Future<void> _handleDismissReminder(String reminderId) async {
    final reminder = _planner.reminders.where((r) => r.id == reminderId).firstOrNull;
    if (reminder != null) await _planner.finishReminder(reminder);
  }

  void _openNewReminderDialog() => unawaited(showReminderEditor(context, _planner, notes: _notes));

  void _openNote(String id) {
    _selectTab(_notesTab);
    unawaited(_notes.openNote(id));
  }

  void _openResearchDialog() {
    final queryController = TextEditingController();
    showDialog(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: HudColors.panel,
        title: const Text('SSRF-Safe Web Research', style: TextStyle(color: Colors.white)),
        content: TextField(
          controller: queryController,
          autofocus: true,
          style: const TextStyle(color: Colors.white),
          decoration: const InputDecoration(
            hintText: 'Enter topic to research online...',
          ),
          onSubmitted: (val) {
            if (val.trim().isNotEmpty) {
              Navigator.pop(ctx);
              _handleCommand('Search the web for ${val.trim()}');
            }
          },
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Cancel')),
          ElevatedButton(
            onPressed: () {
              final q = queryController.text.trim();
              if (q.isEmpty) return;
              Navigator.pop(ctx);
              _handleCommand('Search the web for $q');
            },
            child: const Text('Research'),
          ),
        ],
      ),
    );
  }

  String _formattedClock() {
    final h12 = _now.hour % 12 == 0 ? 12 : _now.hour % 12;
    final min = _now.minute.toString().padLeft(2, '0');
    final ampm = _now.hour >= 12 ? 'PM' : 'AM';
    const months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
    return '$h12:$min $ampm • ${months[_now.month - 1]} ${_now.day}';
  }

  String _tabTitle() {
    switch (_selectedTab) {
      case 0:
        return 'Jarvis AI — Desktop Companion';
      case 1:
        return 'Chat & Interactive Actions';
      case 2:
        return 'Agents & Their Work';
      case 3:
        return 'Memory & Knowledge';
      case 4:
        return 'System Integration & Telemetry';
      case 5:
        return 'Market & Quick Tools';
      case 6:
        return 'Settings';
      case 7:
        return 'Cold File Index Explorer';
      case 8:
        return 'Skills, Plugins & Undo Stack';
      case _plannerTab:
        return 'Tasks & Reminders';
      case _notesTab:
        return 'Notes';
      default:
        return 'Jarvis AI';
    }
  }

  @override
  Widget build(BuildContext context) {
    return Stack(
      children: [
        Positioned.fill(child: _buildWindow()),
        Positioned(
          top: 58,
          right: 16,
          child: ReminderAlerts(planner: _planner, silent: _isQuietMode, onOpenNote: _openNote),
        ),
      ],
    );
  }

  Widget _buildWindow() {
    return LayoutBuilder(
      builder: (context, constraints) {
        final isWideDesktop = constraints.maxWidth >= 1080;
        final isMedium = constraints.maxWidth >= 750;
        _hasChatColumn = isWideDesktop;
        // The top bar takes the difference to the height the dashboard asks for.
        _hasHub = isMedium && constraints.maxHeight > 520;

        if (_isMiniHudMode) {
          return Scaffold(
            backgroundColor: HudColors.background,
            body: MiniHudOverlay(
              characterName: _character.name,
              mood: _character.mood,
              activeAgents: _agentWorkers.where((w) => w.isWorking).length,
              cpuPercent: _cpuPercent,
              ramPercent: _ramPercent,
              isOnline: _isBackendOnline,
              screenMode: _screenMode,
              screenWatchEnabled: _screenWatchEnabled,
              onScreenModeChanged: _setScreenMode,
              onToggleScreenWatch: _toggleScreenWatch,
              onPanicStop: _triggerPanicStop,
              onExpand: () => setState(() => _isMiniHudMode = false),
              onSubmitCommand: (cmd) => _handleCommand(cmd, switchToChat: false),
            ),
          );
        }

        return Scaffold(
          backgroundColor: HudColors.background,
          drawer: isMedium
              ? null
              : Drawer(
                  backgroundColor: HudColors.bar,
                  child: SafeArea(
                    child: AppSidebar(
                      selectedIndex: _selectedTab,
                      onSelectTab: (idx) {
                        _selectTab(idx);
                        Navigator.pop(context);
                      },
                      isBackendOnline: _isBackendOnline,
                      isPaired: apiService.isPaired,
                      isQuietMode: _isQuietMode,
                      isSleepMode: _isSleepMode,
                      onToggleQuiet: () => setState(() => _isQuietMode = !_isQuietMode),
                      onToggleSleep: () => setState(() => _isSleepMode = !_isSleepMode),
                      onOpenSync: _showSyncDialog,
                      pendingApprovalsCount: _pendingApprovals.length,
                      activeTasksCount: _tasks.where((t) => t.isRunning || t.isPending).length,
                    ),
                  ),
                ),
          appBar: isMedium
              ? null
              : AppBar(
                  backgroundColor: HudColors.bar,
                  title: Text(_tabTitle(), style: const TextStyle(fontSize: 16, fontWeight: FontWeight.w600)),
                  actions: [
                    _StatusBadgePill(
                      dotColor: _isBackendOnline ? Colors.greenAccent : Colors.redAccent,
                      label: _isBackendOnline ? (apiService.isPaired ? 'Synced' : 'Online') : 'Offline',
                      onTap: _showSyncDialog,
                    ),
                    const SizedBox(width: 10),
                  ],
                ),
          body: Column(
            children: [
              if (isMedium) _buildTopBar(),
              Expanded(
                child: Padding(
                  padding: EdgeInsets.all(isMedium ? 10 : 0),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      Expanded(
                        child: Column(
                          children: [
                            if (_screenWatchEnabled || _screenSteps.isNotEmpty || _guideTargetLabel != null)
                              _buildScreenOverlay(),
                            if (_pendingApprovals.isNotEmpty && _selectedTab != 2) _buildApprovalBanner(),
                            Expanded(child: _buildPage(isWide: isWideDesktop, isMedium: isMedium)),
                          ],
                        ),
                      ),
                      if (isWideDesktop && _selectedTab != 1) ...[
                        const SizedBox(width: 10),
                        SizedBox(
                          width: (constraints.maxWidth * 0.27).clamp(330.0, 480.0),
                          child: _buildConversationPanel(),
                        ),
                      ],
                    ],
                  ),
                ),
              ),
            ],
          ),
          bottomNavigationBar: isMedium
              ? null
              : NavigationBar(
                  backgroundColor: HudColors.bar,
                  selectedIndex: switch (_selectedTab) { _plannerTab => 4, _notesTab => 5, < 4 => _selectedTab, _ => 0 },
                  onDestinationSelected: (i) => _selectTab(switch (i) { 4 => _plannerTab, 5 => _notesTab, _ => i }),
                  destinations: [
                    const NavigationDestination(icon: Icon(Icons.home_rounded), label: 'Home'),
                    const NavigationDestination(icon: Icon(Icons.chat_bubble_outline), label: 'Chat'),
                    NavigationDestination(
                      icon: Badge(
                        isLabelVisible: _pendingApprovals.isNotEmpty,
                        label: Text('${_pendingApprovals.length}'),
                        child: const Icon(Icons.folder_copy_outlined),
                      ),
                      label: 'Agents',
                    ),
                    const NavigationDestination(icon: Icon(Icons.psychology_outlined), label: 'Memory'),
                    const NavigationDestination(icon: Icon(Icons.checklist_rounded), label: 'Tasks'),
                    const NavigationDestination(icon: Icon(Icons.sticky_note_2_outlined), label: 'Notes'),
                  ],
                ),
        );
      },
    );
  }

  Widget _buildScreenOverlay() {
    return ScreenCompanionOverlay(
      mode: _screenMode,
      status: _screenOverlayStatus,
      screenWatchEnabled: _screenWatchEnabled,
      steps: _screenSteps,
      guideLabel: _guideTargetLabel,
      guideX: _guideTargetX,
      guideY: _guideTargetY,
      onStopPanic: _triggerPanicStop,
      onModeChanged: _setScreenMode,
      onConfirmStep: (step) => _answerScreenStep(step, allow: true),
      onDenyStep: (step) => _answerScreenStep(step, allow: false),
    );
  }

  Widget _buildTopBar() {
    final openWork = _pendingApprovals.isNotEmpty
        ? _pendingApprovals.length
        : _tasks.where((t) => t.isRunning || t.isPending).length;
    return HudTopBar(
      title: _character.name,
      clock: _formattedClock(),
      selectedTab: _selectedTab,
      onSelectTab: _selectTab,
      destinations: [
        const HudDestination(0, 'HOME'),
        const HudDestination(1, 'CHAT'),
        HudDestination(_plannerTab, 'TASKS', badge: _planner.openReminders.where((r) => r.isDue).length),
        const HudDestination(_notesTab, 'NOTES'),
        HudDestination(2, 'AGENTS', badge: openWork),
        const HudDestination(7, 'FILES'),
        const HudDestination(4, 'SYSTEM'),
        const HudDestination(5, 'TOOLS'),
      ],
      statuses: [
        HudStatus(
          icon: _isBackendOnline ? Icons.cloud_done_outlined : Icons.cloud_off_outlined,
          label: _isBackendOnline ? (apiService.isPaired ? 'Synced' : 'Online') : 'Offline',
          tooltip: 'Connection and device sync',
          color: _isBackendOnline ? HudColors.green : HudColors.red,
          onTap: _showSyncDialog,
        ),
        HudStatus(
          icon: Icons.visibility_outlined,
          label: 'Awareness',
          tooltip: _character.awarenessEnabled ? 'Awareness is on' : 'Awareness is off',
          color: _character.awarenessEnabled ? HudColors.green : HudColors.textDim,
          onTap: _toggleAwareness,
        ),
        HudStatus(
          icon: _screenMode.icon,
          label: _screenMode.label,
          tooltip: 'Screen control: ${_screenMode.label}. Click to change.',
          color: _screenMode.color,
          onTap: () => _setScreenMode(
            ComputerUseModeUi.values[(_screenMode.index + 1) % ComputerUseModeUi.values.length],
          ),
        ),
        HudStatus(
          icon: _screenWatchEnabled ? Icons.screen_share_rounded : Icons.stop_screen_share_outlined,
          label: 'Screen',
          tooltip: _screenWatchEnabled ? 'Screen sharing is on' : 'Screen sharing is off',
          color: _screenWatchEnabled ? HudColors.teal : HudColors.textDim,
          onTap: _toggleScreenWatch,
        ),
        HudStatus(
          icon: _isQuietMode ? Icons.volume_off_outlined : Icons.volume_up_outlined,
          label: 'Quiet',
          tooltip: _isQuietMode ? 'Quiet mode is on' : 'Quiet mode is off',
          color: _isQuietMode ? HudColors.amber : HudColors.textDim,
          onTap: () => setState(() => _isQuietMode = !_isQuietMode),
        ),
        HudStatus(
          icon: Icons.picture_in_picture_alt_rounded,
          label: 'Mini',
          tooltip: 'Mini window',
          color: HudColors.textDim,
          onTap: () => setState(() => _isMiniHudMode = true),
        ),
      ],
    );
  }

  Future<void> _toggleAwareness() async {
    final updated = await apiService.updateCharacterProfile({'awareness_enabled': !_character.awarenessEnabled});
    if (updated != null && mounted) setState(() => _character = updated);
  }

  void _stopVoice() {
    if (voiceController.isLiveSession) {
      unawaited(voiceController.stopLiveSession());
    } else if (voiceController.isListening) {
      voiceController.cancelListening();
    } else {
      voiceController.stopSpeaking();
    }
  }

  void _answerScreenStep(ScreenCompanionStep step, {required bool allow}) {
    final confirmId = step.confirmId;
    final sent = confirmId != null && voiceController.answerScreenConfirmation(confirmId, allow: allow);
    setState(() {
      _screenSteps.removeWhere((s) => s.id == step.id);
      _screenOverlayStatus = allow && sent ? 'Acting' : 'Paused';
      if (!sent) {
        _screenSteps.add(
          ScreenCompanionStep(
            id: 'late_${DateTime.now().microsecondsSinceEpoch}',
            event: 'confirm_expired',
            label: 'The voice session has ended, so nothing was done. Ask again.',
          ),
        );
      }
    });
  }

  void _setScreenMode(ComputerUseModeUi nextMode) {
    voiceController.updateLiveScreenConfig(
      consentGranted: _screenConsentGranted,
      watchEnabled: _screenWatchEnabled,
      mode: nextMode.wireValue,
    );
    setState(() {
      _screenMode = nextMode;
      _screenOverlayStatus = nextMode == ComputerUseModeUi.dryRun ? 'Done' : 'Paused';
      _screenSteps.add(
        ScreenCompanionStep(
          id: 'mode_${DateTime.now().microsecondsSinceEpoch}',
          event: 'mode_changed',
          label: 'Mode switched to ${nextMode.label}',
        ),
      );
      if (_screenSteps.length > 20) _screenSteps.removeAt(0);
    });
  }

  Future<void> _toggleScreenWatch() async {
    if (_screenWatchEnabled) {
      voiceController.updateLiveScreenConfig(watchEnabled: false);
      setState(() {
        _screenWatchEnabled = false;
        _screenOverlayStatus = 'Paused';
      });
      return;
    }
    if (!_screenConsentGranted) {
      final result = await showDialog<ScreenPrivacyConsentResult>(
        context: context,
        builder: (_) => ScreenPrivacyConsentDialog(
          initialExcludedApps: _excludedApps,
          initialTargetApp: _privateAppScope,
        ),
      );
      if (!mounted || result == null || !result.granted) return;
      final scope = result.privateSingleApp ? result.targetApp : '';
      voiceController.updateLiveScreenConfig(
        consentGranted: true,
        watchEnabled: true,
        mode: _screenMode.wireValue,
        excludedApps: result.excludedApps,
        targetApp: scope,
      );
      setState(() {
        _screenConsentGranted = true;
        _excludedApps = result.excludedApps;
        _privateAppScope = scope;
        _screenWatchEnabled = true;
        _screenOverlayStatus = 'Listening';
      });
      return;
    }
    voiceController.updateLiveScreenConfig(
      consentGranted: true,
      watchEnabled: true,
      mode: _screenMode.wireValue,
    );
    setState(() {
      _screenWatchEnabled = true;
      _screenOverlayStatus = 'Listening';
    });
  }

  void _triggerPanicStop() {
    voiceController.updateLiveScreenConfig(watchEnabled: false);
    unawaited(voiceController.stopLiveSession(stopAllWork: true));
    setState(() {
      _screenWatchEnabled = false;
      _screenOverlayStatus = 'Stopped';
      _guideTargetLabel = null;
      _guideTargetX = null;
      _guideTargetY = null;
      _screenSteps.add(
        ScreenCompanionStep(
          id: 'panic_${DateTime.now().microsecondsSinceEpoch}',
          event: 'panic_stopped',
          label: 'Panic stop engaged (Esc ×2) — held keys released.',
        ),
      );
    });
  }

  Widget _buildApprovalBanner() {
    return InkWell(
      onTap: () => _selectTab(2),
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 8),
        color: Colors.amber.withValues(alpha: 0.14),
        child: Row(
          children: [
            const Icon(Icons.shield_outlined, color: Colors.amberAccent, size: 17),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                '${_pendingApprovals.length} pending action approval(s) waiting for your authorization.',
                style: const TextStyle(color: Colors.amberAccent, fontSize: 12.5, fontWeight: FontWeight.w500),
              ),
            ),
            const Text('Review →', style: TextStyle(color: Colors.amber, fontWeight: FontWeight.bold, fontSize: 12)),
          ],
        ),
      ),
    );
  }

  /// The dashboard draws its own panels; every other page gets one panel with a heading.
  Widget _buildPage({required bool isWide, required bool isMedium}) {
    if (_selectedTab == 0) return _buildDashboard(isWide: isWide, isMedium: isMedium);
    if (!isMedium) return _buildActiveCenterView();
    return HudPanel(
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(18, 13, 14, 11),
            child: HudHeading(title: _tabTitle().toUpperCase()),
          ),
          Container(height: 1, color: HudColors.lineSoft),
          Expanded(child: _buildActiveCenterView()),
        ],
      ),
    );
  }

  Widget _buildActiveCenterView() {
    switch (_selectedTab) {
      case 1:
        return _buildChatView();
      case 2:
        return WorkspacesTasksView(
          tasks: _tasks,
          pendingApprovals: _pendingApprovals,
          agentWorkers: _agentWorkers,
          agentTraces: _agentTraces,
          agentMessages: _agentMessages,
          deviceActivity: _deviceActivity,
          isResolvingApproval: _isResolvingApproval,
          onResolveApproval: _handleResolveApproval,
          onDispatchCommand: (cmd) => _handleCommand(cmd),
          onRefresh: () => _refreshData(forceMemories: true),
          onPromoteTask: (t) async {
            final nextPrio = t.priority == 'high' ? 'critical' : 'high';
            if (await apiService.updateTaskPriority(t.id, nextPrio)) {
              await _refreshData(forceMemories: true);
            }
          },
          onCancelTask: (t) async {
            if (await apiService.cancelTask(t.id)) {
              await _refreshData(forceMemories: true);
            }
          },
        );
      case 3:
        return MemoryKnowledgeView(
          memories: _memories,
          onRefreshMemories: () => _refreshData(forceMemories: true),
        );
      case 4:
        return SystemIntegrationView(
          clusterHealth: _clusterHealth,
          pairedDevices: _pairedDevices,
          auditLogs: _auditLogs,
          cpuPercent: _cpuPercent,
          ramPercent: _ramPercent,
          ramTotalGb: _ramTotalGb,
          batteryPercent: _batteryPercent,
          onRefreshCluster: () => _refreshData(forceMemories: true),
          onOpenSync: _showSyncDialog,
          onDispatchCommand: (cmd) => _handleCommand(cmd),
        );
      case 5:
        return MarketToolsView(
          onDispatchCommand: (cmd) => _handleCommand(cmd),
          onOpenResearchModal: _openResearchDialog,
          onOpenReminderModal: _openNewReminderDialog,
        );
      case 6:
        return SettingsView(
          isQuietMode: _isQuietMode,
          isSleepMode: _isSleepMode,
          onToggleQuiet: () => setState(() => _isQuietMode = !_isQuietMode),
          onToggleSleep: () => setState(() => _isSleepMode = !_isSleepMode),
          onRefreshAll: () => _refreshData(),
          characterProfile: _character,
          onUpdateCharacter: (patch) async {
            final updated = await apiService.updateCharacterProfile(patch);
            if (updated != null && mounted) {
              setState(() => _character = updated);
            }
          },
        );
      case 7:
        return FileIndexExplorerView(
          onDispatchCommand: (cmd) => _handleCommand(cmd),
        );
      case 8:
        return SkillsPluginsView(
          onRefreshAll: () => _refreshData(forceMemories: true),
        );
      case _plannerTab:
        return PlannerView(planner: _planner, notes: _notes, onOpenNote: _openNote);
      case _notesTab:
        return NotesView(
          notes: _notes,
          planner: _planner,
          onOpenLink: apiService.openLink,
        );
      default:
        return const SizedBox.shrink();
    }
  }

  Widget _buildAssistantPanel() {
    return AssistantPanel(
      voice: voiceController,
      name: _character.name,
      mood: _character.mood,
      isBusy: _isLoading,
      isSleeping: _isSleepMode,
      isQuiet: _isQuietMode,
      isOnline: _isBackendOnline,
      onToggleMic: _toggleMicFromUi,
      onStopVoice: _stopVoice,
      onToggleSleep: () => setState(() => _isSleepMode = !_isSleepMode),
    );
  }

  Widget _buildCommandInput({required bool switchToChat, bool compact = false}) {
    return ListenableBuilder(
      listenable: voiceController,
      builder: (context, _) => CommandInput(
        onSubmitted: (cmd) => _handleCommand(cmd, switchToChat: switchToChat),
        isLoading: _isLoading,
        showQuickChips: false,
        compact: compact,
        onMicPressed: _toggleMicFromUi,
        onVoiceSettingsPressed: _openVoiceSettings,
        isListening: voiceController.isListening,
        isSpeaking: voiceController.isSpeaking,
      ),
    );
  }

  Widget _buildDashboard({required bool isWide, required bool isMedium}) {
    if (!isMedium) {
      return Column(
        children: [
          Expanded(child: Padding(padding: const EdgeInsets.all(12), child: _buildAssistantPanel())),
          _buildCommandInput(switchToChat: true),
        ],
      );
    }

    final animate = !_isSleepMode && !_isQuietMode;
    final nodes = [
      CircuitNode(icon: Icons.psychology_outlined, label: 'MEMORY', color: HudColors.teal, onTap: () => _selectTab(3)),
      CircuitNode(icon: Icons.menu_book_rounded, label: 'SKILLS', color: HudColors.green, onTap: () => _selectTab(8)),
      CircuitNode(icon: Icons.theater_comedy_outlined, label: 'CHARACTER', color: HudColors.red, onTap: _openVoiceSettings),
      CircuitNode(icon: Icons.settings_outlined, label: 'SETTINGS', color: HudColors.steel, onTap: () => _selectTab(6)),
    ];
    final hub = CommandHub(
      isOnline: _isBackendOnline,
      animate: animate,
      workers: _agentWorkers,
      traces: _agentTraces,
      onOpenTasks: () => _selectTab(2),
      suggestions: [
        HubSuggestion(label: 'Check how the PC is doing', onTap: () => _handleCommand('Show system telemetry')),
        HubSuggestion(label: 'Find PDFs in Downloads', onTap: () => _handleCommand('Find all PDF files in Downloads')),
        HubSuggestion(label: 'Preview a tidy Downloads folder', onTap: () => _handleCommand('Preview organizing Downloads')),
        HubSuggestion(label: 'Research a topic on the web', onTap: _openResearchDialog),
      ],
      visuals: _visuals,
      freshVisualId: _freshVisualId,
      onDeleteVisual: _deleteVisual,
      visualSuggestions: [
        for (final prompt in const [
          'Draw a birthday cake with candles',
          'Draw how the water cycle works',
          'Make a timeline of the Moon landings',
          'Make a mind map about learning Python',
        ])
          HubSuggestion(label: prompt, onTap: () => _handleCommand(prompt)),
      ],
    );

    return Row(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        if (isWide) ...[
          SizedBox(
            width: 250,
            child: TodayPanel(
              now: _now,
              items: pickTodayItems(
                now: _now,
                approvals: _pendingApprovals,
                reminders: _planner.reminders,
                todos: _planner.openTodos,
                tasks: _tasks,
                memories: _memories,
              ),
              isOnline: _isBackendOnline,
              animate: animate,
              cpuPercent: _cpuPercent,
              ramPercent: _ramPercent,
              batteryPercent: _batteryPercent,
              latencyMs: apiService.lastLatencyMs,
              onRefresh: () => _refreshData(forceMemories: true),
              onAddReminder: _openNewReminderDialog,
              onOpenItem: (kind) => _selectTab(switch (kind) {
                TodayItemKind.memory => 3,
                TodayItemKind.reminder || TodayItemKind.todo => _plannerTab,
                _ => 2,
              }),
            ),
          ),
          const SizedBox(width: 10),
        ],
        Expanded(
          child: LayoutBuilder(
            builder: (context, box) => Column(
              children: [
                Expanded(
                  flex: 11,
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      const SizedBox(width: 8),
                      Expanded(flex: 9, child: CircuitNav(nodes: nodes, active: animate)),
                      Expanded(flex: 10, child: _buildAssistantPanel()),
                    ],
                  ),
                ),
                // A low window keeps the assistant and drops the hub.
                if (box.maxHeight > 430) ...[
                  const SizedBox(height: 10),
                  Expanded(flex: 9, child: hub),
                ],
                if (!isWide) ...[
                  const SizedBox(height: 10),
                  _buildCommandInput(switchToChat: true),
                ],
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildConversationPanel() {
    return ConversationPanel(
      messages: _buildMessageList(padding: const EdgeInsets.fromLTRB(12, 10, 12, 10)),
      input: _buildCommandInput(switchToChat: false, compact: true),
      reminders: _planner.reminders,
      onExpand: () => _selectTab(1),
      onClearHistory: _confirmClearChatHistory,
      onOpenVoiceSettings: _openVoiceSettings,
      onAddReminder: _openNewReminderDialog,
      onDismissReminder: _handleDismissReminder,
    );
  }

  Future<void> _confirmClearChatHistory() async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Clear the whole chat?', style: TextStyle(color: HudColors.text, fontSize: 17)),
        content: const Text(
          'All messages are deleted and cannot be brought back.',
          style: TextStyle(color: HudColors.textDim),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep')),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Clear', style: TextStyle(color: HudColors.red)),
          ),
        ],
      ),
    );
    if (confirmed == true) await _clearChatHistory();
  }

  Future<void> _searchChatHistory(String query) async {
    setState(() => _chatSearchQuery = query.trim());
    final filtered = await apiService.getChatHistory(
      limit: 150,
      query: _chatSearchQuery.isEmpty ? null : _chatSearchQuery,
    );
    if (!mounted) return;
    if (_isBackendOnline) {
      setState(() {
        _messages.clear();
        _messages.addAll(filtered);
      });
    }
  }

  Future<void> _clearChatHistory() async {
    final ok = await apiService.clearChatHistory();
    if (!mounted) return;
    if (ok) {
      _historySearchController.clear();
      _chatSearchQuery = '';
      await _refreshData(silent: true);
    }
  }

  Widget _buildChatView() {
    return Column(
      children: [
        VoiceBarWidget(
          controller: voiceController,
          onOpenVoiceSettings: _openVoiceSettings,
        ),
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 2, 16, 4),
          child: Row(
            children: [
              Expanded(
                child: SizedBox(
                  height: 34,
                  child: TextField(
                    controller: _historySearchController,
                    onSubmitted: _searchChatHistory,
                    style: const TextStyle(color: Colors.white, fontSize: 12.5),
                    decoration: InputDecoration(
                      hintText: 'Search chat history...',
                      hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 12),
                      prefixIcon: Icon(Icons.search_rounded, size: 16, color: Colors.grey.shade400),
                      suffixIcon: _chatSearchQuery.isNotEmpty
                          ? IconButton(
                              padding: EdgeInsets.zero,
                              icon: const Icon(Icons.close_rounded, size: 15, color: Colors.white60),
                              onPressed: () {
                                _historySearchController.clear();
                                _searchChatHistory('');
                              },
                            )
                          : null,
                      filled: true,
                      fillColor: HudColors.field,
                      contentPadding: const EdgeInsets.symmetric(horizontal: 10, vertical: 0),
                      border: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(10),
                        borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.08)),
                      ),
                      enabledBorder: OutlineInputBorder(
                        borderRadius: BorderRadius.circular(10),
                        borderSide: BorderSide(color: Colors.white.withValues(alpha: 0.08)),
                      ),
                    ),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              Text(
                '${_messages.length} msgs',
                style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5),
              ),
              const SizedBox(width: 4),
              IconButton(
                tooltip: 'Clear Chat History',
                icon: const Icon(Icons.delete_sweep_outlined, size: 18, color: Colors.white54),
                constraints: const BoxConstraints(minWidth: 32, minHeight: 32),
                padding: EdgeInsets.zero,
                onPressed: _confirmClearChatHistory,
              ),
            ],
          ),
        ),
        Expanded(child: _buildMessageList(padding: const EdgeInsets.all(16))),
        _buildCommandInput(switchToChat: false),
      ],
    );
  }

  Widget _buildMessageList({required EdgeInsets padding}) {
    return ListView.builder(
      controller: _chatScrollController,
      reverse: true,
      padding: padding,
      itemCount: _messages.length,
      itemBuilder: (context, index) {
        final msg = _messages[_messages.length - 1 - index];
        final isAssistant = msg['role'] != 'user';
        return DynamicChatBubble(
          message: msg,
          onSpeakMessage: isAssistant ? () => voiceController.speakText(msg['text'] ?? '') : null,
          onOpenFile: (path, reveal) async {
            final messenger = ScaffoldMessenger.of(context);
            final ok = await apiService.openPath(path, reveal: reveal);
            if (!mounted) return;
            messenger.showSnackBar(
              SnackBar(
                content: Text(ok ? 'Launched on workstation' : 'Failed to open path: $path'),
                backgroundColor: ok ? Colors.teal : Colors.redAccent,
                duration: const Duration(seconds: 2),
              ),
            );
          },
        );
      },
    );
  }
}

class _StatusBadgePill extends StatelessWidget {
  final Color dotColor;
  final String label;
  final VoidCallback onTap;

  const _StatusBadgePill({
    required this.dotColor,
    required this.label,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(18),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
        decoration: BoxDecoration(
          color: HudColors.panel,
          borderRadius: BorderRadius.circular(18),
          border: Border.all(color: Colors.white.withValues(alpha: 0.09)),
        ),
        child: Row(
          mainAxisSize: MainAxisSize.min,
          children: [
            Container(
              width: 7,
              height: 7,
              decoration: BoxDecoration(shape: BoxShape.circle, color: dotColor),
            ),
            const SizedBox(width: 6),
            Text(
              label,
              style: TextStyle(color: Colors.grey.shade200, fontSize: 11.5, fontWeight: FontWeight.w500),
            ),
          ],
        ),
      ),
    );
  }
}
