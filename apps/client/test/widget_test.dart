import 'dart:typed_data';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/main.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';
import 'package:personal_ai_assistant_apps/widgets/device_sync_dialog.dart';
import 'package:personal_ai_assistant_apps/widgets/dynamic_chat_bubble.dart';
import 'package:personal_ai_assistant_apps/widgets/screen_companion_overlay.dart';
import 'package:personal_ai_assistant_apps/models/approval.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/models/device_pairing.dart';
import 'package:personal_ai_assistant_apps/models/memory.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/sync_event.dart';
import 'package:personal_ai_assistant_apps/models/system_telemetry.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/models/voice_settings.dart';
import 'package:personal_ai_assistant_apps/services/voice_controller.dart';
import 'package:personal_ai_assistant_apps/services/windows_pcm_player.dart';
import 'package:personal_ai_assistant_apps/views/workspace_views.dart';
import 'package:personal_ai_assistant_apps/widgets/voice_bar_widget.dart';
import 'package:personal_ai_assistant_apps/widgets/voice_controls_sheet.dart';


void main() {
  test('TaskItem and ApprovalItem serialization test', () {
    final task = TaskItem.fromJson({
      'id': 'task-101',
      'title': 'Organize Downloads',
      'status': 'awaiting_approval',
      'priority': 'high',
      'target_device': 'windows',
      'payload': {'action': 'organize_folder'},
      'created_at': DateTime.now().toIso8601String(),
      'updated_at': DateTime.now().toIso8601String(),
    });

    expect(task.id, 'task-101');
    expect(task.title, 'Organize Downloads');
    expect(task.isAwaitingApproval, isTrue);

    final approval = ApprovalItem.fromJson({
      'id': 'appr-202',
      'task_id': 'task-101',
      'action_type': 'folder_organize',
      'description': 'Move 14 files into category folders',
      'status': 'pending',
      'created_at': DateTime.now().toIso8601String(),
    });

    expect(approval.id, 'appr-202');
    expect(approval.isPending, isTrue);
    expect(approval.actionType, 'folder_organize');

    final reminder = ReminderItem.fromJson({
      'id': 'rem-303',
      'title': 'Call dentist',
      'trigger_at': DateTime.now().add(const Duration(minutes: 30)).toIso8601String(),
      'status': 'pending',
      'target_device': 'android',
    });

    expect(reminder.id, 'rem-303');
    expect(reminder.title, 'Call dentist');
    expect(reminder.isPending, isTrue);
    expect(reminder.targetDevice, 'android');
  });

  test('DevicePairing and SystemTelemetry serialization test', () {
    final pairing = DevicePairingInitResult.fromJson({
      'pairing_session_id': 'sess-999',
      'pin_code': '482910',
      'expires_at': DateTime.now().add(const Duration(minutes: 5)).toIso8601String(),
    });

    expect(pairing.pairingSessionId, 'sess-999');
    expect(pairing.pinCode, '482910');

    final device = PairedDeviceInfo.fromJson({
      'device_id': 'phone-01',
      'device_name': 'Samsung Galaxy',
      'device_type': 'android',
      'is_active': true,
    });

    expect(device.deviceId, 'phone-01');
    expect(device.deviceName, 'Samsung Galaxy');
    expect(device.isActive, isTrue);

    final telemetry = SystemTelemetryData.fromJson({
      'cpu_percent': 24.5,
      'memory_used_percent': 62.0,
      'memory_total_gb': 15.8,
      'battery_percent': 85,
      'is_charging': true,
      'open_windows': [
        {'title': 'Notepad', 'handle': 1234},
      ],
    });

    expect(telemetry.cpuPercent, 24.5);
    expect(telemetry.memoryUsedPercent, 62.0);
    expect(telemetry.batteryPercent, 85);
    expect(telemetry.isCharging, isTrue);
    expect(telemetry.openWindows.length, 1);
    expect(telemetry.openWindows.first.title, 'Notepad');
  });

  test('SyncEventItem and SyncBatchResult serialization test', () {
    final syncEvent = SyncEventItem.fromJson({
      'event_id': 'evt_000001',
      'event_type': 'task.created',
      'device_id': 'device-pixel-8',
      'payload': {'task_id': 'task-999', 'status': 'created'},
      'correlation_id': 'corr-abc-123',
      'timestamp': DateTime.now().toIso8601String(),
    });

    expect(syncEvent.eventId, 'evt_000001');
    expect(syncEvent.eventType, 'task.created');
    expect(syncEvent.payload['task_id'], 'task-999');

    final action = OfflineAction(
      actionId: 'act-001',
      actionType: 'resolve_approval',
      payload: {'approval_id': 'appr-123', 'approved': true},
      queuedAt: DateTime.now(),
    );
    expect(action.actionId, 'act-001');
    expect(action.toJson()['action_type'], 'resolve_approval');

    final batchResult = SyncBatchResult.fromJson({
      'events': [
        {
          'event_id': 'evt_000001',
          'event_type': 'task.created',
          'timestamp': DateTime.now().toIso8601String(),
        }
      ],
      'processed_action_ids': ['act-001'],
      'latest_event_id': 'evt_000001',
      'server_time': DateTime.now().toIso8601String(),
    });

    expect(batchResult.events.length, 1);
    expect(batchResult.processedActionIds, contains('act-001'));
    expect(batchResult.latestEventId, 'evt_000001');
  });

  test('MemoryEntryItem serialization test', () {
    final mem = MemoryEntryItem.fromJson({
      'id': 'mem-101',
      'content': 'Prefers dark theme, Python focus',
      'category': 'preference',
      'similarity': 0.92,
      'created_at': DateTime.now().toIso8601String(),
    });
    expect(mem.id, 'mem-101');
    expect(mem.category, 'preference');
    expect(mem.similarity, 0.92);
  });

  testWidgets('JarvisAssistantApp desktop UI smoke test', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);

    await tester.pumpWidget(const JarvisAssistantApp());
    await tester.pump(const Duration(milliseconds: 100));

    expect(find.text('JARVIS'), findsOneWidget);
    expect(find.text('JARVIS • CALM'), findsOneWidget);
    expect(find.text('YOUR WORLD'), findsOneWidget);
    expect(find.textContaining('COMMAND HUB'), findsOneWidget);
    expect(find.text('Type a message...'), findsOneWidget);

    await tester.tap(find.text('REMINDERS'));
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('No reminders yet.'), findsOneWidget);

    await tester.tap(find.text('MEMORY'));
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('Add Memory'), findsOneWidget);
    expect(find.text('Search memories...'), findsOneWidget);
  });

  testWidgets('Tasks & Reminders has its own page', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(const JarvisAssistantApp());
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.text('TASKS').first);
    await tester.pump(const Duration(milliseconds: 100));
    expect(find.text('New task'), findsOneWidget);
    expect(find.text('New reminder'), findsOneWidget);
    expect(find.textContaining('cannot be loaded'), findsOneWidget); // no services in tests
  });

  testWidgets('DeviceSyncDialog smoke test', (WidgetTester tester) async {
    await tester.pumpWidget(const MaterialApp(
      home: Scaffold(
        body: DeviceSyncDialog(onSyncCompleted: _noop),
      ),
    ));
    expect(find.text('Cross-Device Connect & Sync'), findsOneWidget);
    expect(find.text('GATEWAY SERVER ADDRESS'), findsOneWidget);
  });

  test('VoiceSettings and VoiceSynthesisResult serialization test', () {
    final synth = VoiceSynthesisResult.fromJson({
      'emotion': 'happy',
      'voice_id': 'bd_mix_female',
      'segments': [
        {
          'text': 'আমি তোমার ফাইলগুলো গুছিয়ে দিচ্ছি।',
          'voice_used': 'bn-BD-NabanitaNeural',
          'pause_after_ms': 320,
          'audio_base64': 'SUQzAw==',
        }
      ],
    });
    expect(synth.emotion, 'happy');
    expect(synth.segments.length, 1);
    expect(synth.segments.first.voiceUsed, 'bn-BD-NabanitaNeural');

    const defaults = VoiceSettings();
    final updated = defaults.copyWith(speed: 1.15, pitch: 3, emotionalIntensity: 0.8);
    expect(updated.speed, 1.15);
    expect(updated.pitch, 3);
    expect(updated.emotionalIntensity, 0.8);
  });

  testWidgets('VoiceBarWidget and VoiceControlsSheet smoke test', (WidgetTester tester) async {
    // The list only builds what fits, so all controls need a tall window.
    tester.view.physicalSize = const Size(800, 1400);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    final controller = VoiceController();
    addTearDown(controller.dispose);

    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Column(
          children: [
            VoiceBarWidget(controller: controller, onOpenVoiceSettings: _noop),
            Expanded(child: VoiceControlsSheet(controller: controller)),
          ],
        ),
      ),
    ));
    expect(find.text('Speak'), findsOneWidget);
    expect(find.text('Voice Ready'), findsOneWidget);
    expect(find.text('AI Voice & Personality Controls'), findsOneWidget);
    expect(find.text('Speaking Speed'), findsOneWidget);
    expect(find.text('Emotional Intensity'), findsOneWidget);
  });

  testWidgets('DynamicChatBubble displays Messenger-style timestamps and Chat view reverses list', (WidgetTester tester) async {
    final nowLocal = DateTime.now();
    final todayIso = DateTime(nowLocal.year, nowLocal.month, nowLocal.day, 19, 28).toIso8601String();
    final olderIso = DateTime(nowLocal.year, nowLocal.month == 1 ? 12 : nowLocal.month - 1, 5, 9, 5).toIso8601String();

    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Column(
          children: [
            DynamicChatBubble(
              message: {
                'role': 'user',
                'text': 'Hello Jarvis',
                'created_at': todayIso,
              },
            ),
            DynamicChatBubble(
              message: {
                'role': 'assistant',
                'text': 'Hi there!',
                'created_at': olderIso,
              },
              onSpeakMessage: _noop,
            ),
          ],
        ),
      ),
    ));

    expect(find.text('7:28 PM'), findsOneWidget);
    expect(find.textContaining('9:05 AM'), findsOneWidget);
    expect(find.text('Listen'), findsOneWidget);

    tester.view.physicalSize = const Size(1400, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);

    await tester.pumpWidget(const JarvisAssistantApp());
    await tester.pump(const Duration(milliseconds: 100));
    await tester.tap(find.text('CHAT').first);
    await tester.pump(const Duration(milliseconds: 100));

    final chatListFinder = find.ancestor(
      of: find.byType(DynamicChatBubble).first,
      matching: find.byType(ListView),
    );
    final listView = tester.widget<ListView>(chatListFinder);
    expect(listView.reverse, isTrue);
    expect(find.byTooltip('Clear Chat History'), findsOneWidget);
    expect(find.text('Search chat history...'), findsOneWidget);
  });

  testWidgets('Gemini 4 Live PCM24k WAV wrapper, WS URI builder, and VoiceControlsSheet toggle', (WidgetTester tester) async {
    final pcm = Uint8List.fromList([0, 1, 2, 3, 4, 5]);
    final wav = VoiceController.pcm24kToWav(pcm);
    expect(wav.length, 44 + pcm.length);
    expect(String.fromCharCodes(wav.sublist(0, 4)), 'RIFF');
    expect(String.fromCharCodes(wav.sublist(8, 12)), 'WAVE');
    final bd = ByteData.sublistView(wav);
    expect(bd.getUint32(24, Endian.little), 24000);
    expect(bd.getUint16(34, Endian.little), 16);

    const settings = VoiceSettings(voiceId: 'bd_mix_female', geminiLiveMode: true);
    expect(settings.geminiLiveMode, isTrue);
    final uri = ApiService().buildLiveVoiceUri(settings);
    expect(uri.scheme, 'ws');
    expect(uri.path, '/api/v1/voice/ws/live');

    final controller = VoiceController();
    addTearDown(controller.dispose);
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(body: VoiceControlsSheet(controller: controller)),
    ));
    expect(find.text('Gemini 4 Live Voice (Real-time emotional audio)'), findsOneWidget);
  });

  test('An interruption keeps the voice session listening to later events', () {
    final controller = VoiceController();
    addTearDown(controller.dispose);
    final session = controller.liveGeneration;
    for (final type in ['interrupted', 'barge_in']) {
      controller.handleLiveControlEventForTest({'type': type});
    }
    expect(controller.liveGeneration, session);
  });

  test('WindowsPcmPlayer continuous PCM sink lifecycle', () {
    final disabled = WindowsPcmPlayer(enabled: false);
    expect(disabled.isSupported, isFalse);
    expect(disabled.enqueuePcm(Uint8List(480)), isFalse);
    disabled.dispose();

    final player = WindowsPcmPlayer();
    addTearDown(player.dispose);
    if (player.ensureOpen()) {
      final silentPcm = Uint8List(4800); // 100ms @ 24kHz mono PCM16
      expect(player.enqueuePcm(silentPcm), isTrue);
      player.setVolume(0.5);
      player.pause();
      player.resume();
      player.markTurnComplete();
      player.stop();
      expect(player.hasPendingAudio, isFalse);
    }
  });

  testWidgets('Cognitive MemoryKnowledgeView renders tiers, stats, and cards', (WidgetTester tester) async {
    final now = DateTime.now();
    final memories = [
      MemoryEntryItem.fromJson({
        'id': 'm1',
        'content': 'Currently organizing tax invoices',
        'category': 'context',
        'tier': 'working',
        'importance': 0.7,
        'recall_count': 1,
        'source': 'working_state',
        'tags': ['taxes'],
        'created_at': now.toIso8601String(),
      }),
      MemoryEntryItem.fromJson({
        'id': 'm2',
        'content': 'User prefers concise Bangla-English replies',
        'category': 'preference',
        'tier': 'long_term',
        'importance': 0.92,
        'recall_count': 4,
        'source': 'auto_learned',
        'tags': ['language'],
        'created_at': now.toIso8601String(),
      }),
    ];

    final stats = MemoryStatsItem.fromJson({
      'backend': 'sqlite',
      'total': 2,
      'working': 1,
      'short_term': 0,
      'long_term': 1,
      'archival': 0,
      'auto_learned': 1,
      'total_recalls': 5,
    });
    expect(stats.longTerm, 1);

    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: MemoryKnowledgeView(
          memories: memories,
          onRefreshMemories: _noop,
        ),
      ),
    ));

    expect(find.text('Working (1)'), findsOneWidget);
    expect(find.text('Long-Term (1)'), findsOneWidget);
    expect(find.text('User prefers concise Bangla-English replies'), findsOneWidget);
    expect(find.text('Add Memory'), findsOneWidget);
    expect(find.text('Search memories...'), findsOneWidget);
    expect(find.byTooltip('Refresh Memories'), findsOneWidget);
  });

  testWidgets('Multi-Agent Swarm Status and Priority Queue render in WorkspacesTasksView', (WidgetTester tester) async {
    final now = DateTime.now();
    final charProfile = CharacterProfileItem.fromJson({
      'name': 'Jarvis',
      'mood': 'caring',
      'proactive_enabled': true,
      'awareness_enabled': true,
      'camera_awareness_enabled': false,
    });
    expect(charProfile.mood, 'caring');

    final workers = [
      AgentWorkerItem.fromJson({
        'role': 'file_agent',
        'label': 'File & Workspace Agent',
        'state': 'working',
        'current_task_title': 'Organize Downloads',
        'queued_count': 2,
        'completed_count': 4,
      }),
    ];
    final tasks = [
      TaskItem.fromJson({
        'id': 't-q1',
        'title': 'Check CPU Telemetry',
        'status': 'pending',
        'priority': 'high',
        'agent_role': 'desktop_agent',
        'target_device': 'windows',
        'created_at': now.toIso8601String(),
        'updated_at': now.toIso8601String(),
      }),
    ];

    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: WorkspacesTasksView(
          tasks: tasks,
          pendingApprovals: const [],
          agentWorkers: workers,
          deviceActivity: const DeviceActivityItem(activeAppCategory: 'coding', continuousActiveMinutes: 35),
          isResolvingApproval: false,
          onResolveApproval: (_, _) {},
          onDispatchCommand: (_) {},
          onPromoteTask: (_) {},
          onCancelTask: (_) {},
        ),
      ),
    ));

    expect(find.text('MULTI-AGENT SWARM STATUS'), findsOneWidget);
    expect(find.text('File & Workspace Agent'), findsOneWidget);
    expect(find.text('PRIORITY QUEUE & TASKS (1)'), findsOneWidget);
    expect(find.text('HIGH'), findsOneWidget);
    expect(find.text('DESKTOP AGENT'), findsOneWidget);
    expect(find.text('Prioritize'), findsOneWidget);
    expect(find.text('Cancel'), findsOneWidget);
  });

  testWidgets('DynamicChatBubble renders bracketed episode filename & snippet and SettingsView shows Cold File Indexer', (WidgetTester tester) async {
    const bracketedMsg = {
      'role': 'assistant',
      'text': 'Found **1** indexed match on `D:\\`:\n'
          '• [One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv](file:///D:/Media/Movies/One Punch Men/One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv) — 180.0 MB • 2026-12-18\n'
          '  > Snippet: Season 1 Episode 9 Multi Audio matched',
    };

    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: SingleChildScrollView(
          child: DynamicChatBubble(message: bracketedMsg),
        ),
      ),
    ));

    expect(find.text('One Punch Man S01E09 [720p BD x265 10bit Multi Audio] ESub.mkv'), findsOneWidget);
    expect(find.text('Season 1 Episode 9 Multi Audio matched'), findsOneWidget);

    final stats = FileIndexStatsItem.fromJson({
      'total_files': 1240,
      'total_chunks': 310,
      'cloud_embedded_chunks': 120,
      'pending_cloud_chunks': 190,
      'drives': ['C:', 'D:', 'F:'],
      'paused': false,
      'online_embedding_enabled': true,
      'include_paths': ['D:\\Media'],
      'exclude_paths': ['D:\\Backups'],
    });

    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: SettingsView(
          isQuietMode: false,
          isSleepMode: false,
          onToggleQuiet: () {},
          onToggleSleep: () {},
          onRefreshAll: () {},
          initialIndexStats: stats,
        ),
      ),
    ));

    expect(find.text('Cold File Indexer & Drives'), findsOneWidget);
    expect(find.text('Files: 1240'), findsOneWidget);
    expect(find.text('Pending: 190'), findsOneWidget);
    expect(find.text('D:\\Media'), findsOneWidget);
    expect(find.text('D:\\Backups'), findsOneWidget);
  });

  testWidgets('WorkspacesTasksView renders live agent thoughts, inter-agent stream, and brain dialog', (WidgetTester tester) async {
    final now = DateTime.now();
    final workers = [
      AgentWorkerItem.fromJson({
        'role': 'supervisor',
        'label': 'Supervisor (Decision 2)',
        'state': 'working',
        'current_task_title': 'Coordinating',
        'last_summary': 'Checking D drive and memory',
      }),
      AgentWorkerItem.fromJson({
        'role': 'file_agent',
        'label': 'File & Workspace Agent',
        'state': 'idle',
        'completed_count': 2,
      }),
    ];
    final traces = [
      AgentTraceItem.fromJson({
        'id': 'tr1',
        'ts': now.toIso8601String(),
        'agent_role': 'supervisor',
        'kind': 'thought',
        'title': 'Step 1: Planning parallel call',
        'detail': 'Running File Agent and Memory Agent together',
      }),
      AgentTraceItem.fromJson({
        'id': 'tr2',
        'ts': now.toIso8601String(),
        'agent_role': 'supervisor',
        'target_role': 'file_agent',
        'kind': 'handoff',
        'title': 'Supervisor → File Agent (handoff)',
        'detail': 'Search D:\\Media',
      }),
    ];
    final messages = [
      AgentMessageItem.fromJson({
        'id': 'am1',
        'ts': now.toIso8601String(),
        'from_role': 'supervisor',
        'to_role': 'file_agent',
        'kind': 'handoff',
        'content': 'Search D:\\Media',
      }),
    ];

    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: WorkspacesTasksView(
          tasks: const [],
          pendingApprovals: const [],
          agentWorkers: workers,
          agentTraces: traces,
          agentMessages: messages,
          isResolvingApproval: false,
          onResolveApproval: (_, _) {},
          onDispatchCommand: (_) {},
        ),
      ),
    ));

    expect(find.text('LIVE AGENT BRAIN & INTER-AGENT STREAM'), findsOneWidget);
    expect(find.text('THINK'), findsOneWidget);
    expect(find.text('TALK →'), findsOneWidget);
    expect(find.text('1 msgs • 2 thoughts'), findsOneWidget);

    await tester.tap(find.text('Supervisor (Decision 2)'));
    await tester.pumpAndSettle();
    expect(find.text('Supervisor (Decision 2) — Brain'), findsOneWidget);
    expect(find.text('THOUGHT & TOOL TIMELINE'), findsOneWidget);
    expect(find.text('INTER-AGENT MESSAGES'), findsOneWidget);
  });

  test('VoiceController self-echo transcript guard filters speaker bleed', () {
    final vc = VoiceController();
    vc.recordAiPhraseForEchoTest('I have checked your Downloads folder and found three PDF files.');
    expect(vc.isLikelySelfEcho('checked your downloads folder and found three pdf', forceCheck: true), isTrue);
    expect(vc.isLikelySelfEcho('open the second resume file please', forceCheck: true), isFalse);
  });

  testWidgets('ScreenPrivacyConsentDialog and ScreenCompanionOverlay render controls', (WidgetTester tester) async {
    ScreenPrivacyConsentResult? consentResult;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: Builder(
          builder: (context) => ElevatedButton(
            onPressed: () async {
              consentResult = await showDialog<ScreenPrivacyConsentResult>(
                context: context,
                builder: (_) => const ScreenPrivacyConsentDialog(),
              );
            },
            child: const Text('Open Consent'),
          ),
        ),
      ),
    ));

    await tester.tap(find.text('Open Consent'));
    await tester.pumpAndSettle();
    expect(find.text('Screen Privacy Consent'), findsOneWidget);
    expect(find.text('Single-App Private Mode'), findsOneWidget);
    expect(find.text('bitwarden'), findsOneWidget);
    await tester.tap(find.text('Allow Screen Watch'));
    await tester.pumpAndSettle();
    expect(consentResult?.granted, isTrue);

    bool panicClicked = false;
    ComputerUseModeUi currentMode = ComputerUseModeUi.guide;
    await tester.pumpWidget(MaterialApp(
      home: Scaffold(
        body: ScreenCompanionOverlay(
          mode: currentMode,
          status: 'Acting',
          screenWatchEnabled: true,
          guideLabel: 'Settings Button',
          guideX: 420,
          guideY: 180,
          steps: [
            ScreenCompanionStep(
              id: 's1',
              event: 'safety_confirm_required',
              label: 'Confirm: Send Email',
              requiresConfirmation: true,
            ),
          ],
          onStopPanic: () => panicClicked = true,
          onModeChanged: (m) => currentMode = m,
        ),
      ),
    ));
    expect(find.text('Screen Agent • Acting'), findsOneWidget);
    expect(find.text('Ctrl+Space'), findsOneWidget);
    expect(find.text('Guide target: Settings Button (420, 180)'), findsOneWidget);
    expect(find.text('Allow'), findsOneWidget);
    await tester.tap(find.text('Stop (Esc ×2)'));
    expect(panicClicked, isTrue);
  });
}

Future<void> _noop() async {}

