import 'dart:convert';
import 'dart:io';
import 'package:personal_ai_assistant_apps/models/approval.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/models/memory.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/route_result.dart';
import 'package:personal_ai_assistant_apps/models/sync_event.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/models/visual.dart';
import 'package:personal_ai_assistant_apps/models/voice_settings.dart';

class ApiService {
  String gatewayBaseUrl;
  final String taskServiceBaseUrl;
  final String routerServiceBaseUrl;
  final String automationServiceBaseUrl;

  bool isPaired = false;
  String? authToken;
  int lastLatencyMs = 0;
  final List<double> latencyHistory = [];

  static final List<String> candidateGatewayUrls = [
    'http://192.168.1.102:8000',
    'http://10.0.2.2:8000',
    'http://127.0.0.1:8000',
    'http://localhost:8000',
  ];

  ApiService({
    String? gatewayUrl,
    String? taskServiceUrl,
    String? routerServiceUrl,
    String? automationServiceUrl,
  })  : gatewayBaseUrl = gatewayUrl ?? _defaultHost(8000),
        taskServiceBaseUrl = taskServiceUrl ?? _defaultHost(8001),
        routerServiceBaseUrl = routerServiceUrl ?? _defaultHost(8002),
        automationServiceBaseUrl = automationServiceUrl ?? _defaultHost(8003);

  void setGatewayUrl(String url) {
    var cleaned = url.trim();
    if (cleaned.endsWith('/')) {
      cleaned = cleaned.substring(0, cleaned.length - 1);
    }
    if (!cleaned.startsWith('http://') && !cleaned.startsWith('https://')) {
      cleaned = 'http://$cleaned';
    }
    gatewayBaseUrl = cleaned;
  }

  static String _defaultHost(int port) {
    // On Android devices, connect directly to the Laptop's Wi-Fi LAN IP
    if (Platform.isAndroid) {
      return 'http://192.168.1.102:$port';
    }
    return 'http://127.0.0.1:$port';
  }

  final HttpClient _client = HttpClient()
    ..connectionTimeout = const Duration(seconds: 4);

  Future<Map<String, dynamic>> _httpPost(String url, Map<String, dynamic> body) async {
    final uri = Uri.parse(url);
    final request = await _client.postUrl(uri);
    request.headers.set(HttpHeaders.contentTypeHeader, 'application/json');
    request.add(utf8.encode(jsonEncode(body)));
    final response = await request.close();
    final responseBody = await response.transform(utf8.decoder).join();

    if (response.statusCode >= 200 && response.statusCode < 300) {
      return jsonDecode(responseBody) as Map<String, dynamic>;
    } else {
      throw HttpException('HTTP ${response.statusCode}: $responseBody', uri: uri);
    }
  }

  Future<dynamic> _httpGet(String url) async {
    final uri = Uri.parse(url);
    final request = await _client.getUrl(uri);
    final response = await request.close();
    final responseBody = await response.transform(utf8.decoder).join();

    if (response.statusCode >= 200 && response.statusCode < 300) {
      return jsonDecode(responseBody);
    } else {
      throw HttpException('HTTP ${response.statusCode}: $responseBody', uri: uri);
    }
  }

  Future<dynamic> _httpRequest(String method, String url, {Map<String, dynamic>? body}) async {
    final uri = Uri.parse(url);
    final request = await _client.openUrl(method, uri);
    if (body != null) {
      request.headers.set(HttpHeaders.contentTypeHeader, 'application/json');
      request.add(utf8.encode(jsonEncode(body)));
    }
    final response = await request.close();
    final responseBody = await response.transform(utf8.decoder).join();
    if (response.statusCode >= 200 && response.statusCode < 300) {
      return responseBody.isNotEmpty ? jsonDecode(responseBody) : {};
    }
    throw HttpException('HTTP ${response.statusCode}: $responseBody', uri: uri);
  }

  /// Sends user prompt to Decision Router to classify and auto-dispatch
  Future<RouteResult> dispatchPrompt(
    String prompt, {
    bool voiceMode = false,
    String languageMode = 'bangla_mixed',
    double emotionalIntensity = 0.65,
  }) async {
    final context = Platform.isAndroid ? 'android' : 'windows';
    final payload = {
      'prompt': prompt,
      'device_context': context,
      'voice_mode': voiceMode,
      'language_mode': languageMode,
      'emotional_intensity': emotionalIntensity,
    };
    try {
      // First attempt dispatch via Unified Gateway
      final data = await _httpPost('$gatewayBaseUrl/api/v1/dispatch', payload);
      return RouteResult.fromDispatchJson(data);
    } catch (_) {
      try {
        // Fallback directly to Decision Router
        final data = await _httpPost('$routerServiceBaseUrl/api/v1/router/dispatch', payload);
        return RouteResult.fromDispatchJson(data);
      } catch (e) {
        // Fallback: If router is unavailable, attempt direct task creation
        final taskData = await _httpPost(
          '$taskServiceBaseUrl/api/v1/tasks',
          {
            'title': prompt,
            'description': prompt,
            'target_device': 'windows',
            'priority': 'normal',
            'payload': {'action': 'organize_folder'},
          },
        );
        return RouteResult(
          intent: 'file_management',
          confidence: 0.8,
          targetService: 'windows-agent',
          createdTask: TaskItem.fromJson(taskData),
          message: 'Dispatched directly to Task Service.',
        );
      }
    }
  }

  /// Fetches all active tasks
  Future<List<TaskItem>> getTasks() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/tasks');
      final items = (data['items'] as List<dynamic>?) ?? [];
      return items.map((i) => TaskItem.fromJson(i as Map<String, dynamic>)).toList();
    } catch (_) {
      try {
        final data = await _httpGet('$taskServiceBaseUrl/api/v1/tasks');
        final items = (data['items'] as List<dynamic>?) ?? [];
        return items.map((i) => TaskItem.fromJson(i as Map<String, dynamic>)).toList();
      } catch (_) {
        return [];
      }
    }
  }

  /// Fetches all pending approval requests (used prominently on Android)
  Future<List<ApprovalItem>> getPendingApprovals() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/approvals?status=pending');
      final list = data as List<dynamic>? ?? [];
      return list.map((i) => ApprovalItem.fromJson(i as Map<String, dynamic>)).toList();
    } catch (_) {
      try {
        final data = await _httpGet('$taskServiceBaseUrl/api/v1/approvals?status=pending');
        final list = data as List<dynamic>? ?? [];
        return list.map((i) => ApprovalItem.fromJson(i as Map<String, dynamic>)).toList();
      } catch (_) {
        return [];
      }
    }
  }

  /// Resolves an approval request (Approve or Reject)
  Future<bool> resolveApproval(String approvalId, bool approved, {String? reason}) async {
    try {
      await _httpPost(
        '$gatewayBaseUrl/api/v1/approvals/$approvalId/resolve',
        {'approved': approved, 'reason': reason},
      );
      return true;
    } catch (_) {
      try {
        await _httpPost(
          '$taskServiceBaseUrl/api/v1/approvals/$approvalId/resolve',
          {'approved': approved, 'reason': reason},
        );
        return true;
      } catch (_) {
        return false;
      }
    }
  }

  /// Fetches all active reminders
  Future<List<ReminderItem>> getReminders() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/reminders');
      final items = (data['items'] as List<dynamic>?) ?? [];
      return items.map((i) => ReminderItem.fromJson(i as Map<String, dynamic>)).toList();
    } catch (_) {
      try {
        final data = await _httpGet('$automationServiceBaseUrl/api/v1/reminders');
        final items = (data['items'] as List<dynamic>?) ?? [];
        return items.map((i) => ReminderItem.fromJson(i as Map<String, dynamic>)).toList();
      } catch (_) {
        return [];
      }
    }
  }

  /// Fetches currently due reminders
  Future<List<ReminderItem>> getDueReminders() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/reminders/due');
      final list = (data as List<dynamic>?) ?? [];
      return list.map((i) => ReminderItem.fromJson(i as Map<String, dynamic>)).toList();
    } catch (_) {
      try {
        final data = await _httpGet('$automationServiceBaseUrl/api/v1/reminders/due');
        final list = (data as List<dynamic>?) ?? [];
        return list.map((i) => ReminderItem.fromJson(i as Map<String, dynamic>)).toList();
      } catch (_) {
        return [];
      }
    }
  }

  /// Dismisses a due reminder
  Future<bool> dismissReminder(String reminderId) async {
    try {
      await _httpPost(
        '$gatewayBaseUrl/api/v1/reminders/$reminderId/dismiss',
        {},
      );
      return true;
    } catch (_) {
      try {
        await _httpPost(
          '$automationServiceBaseUrl/api/v1/reminders/$reminderId/dismiss',
          {},
        );
        return true;
      } catch (_) {
        return false;
      }
    }
  }

  int _consecutiveFailures = 0;
  bool _isAutoPairing = false;

  /// Checks if backend is reachable (Gateway preferred) and automatically syncs pairing
  Future<bool> checkHealth() async {
    // 1. Probe current gatewayBaseUrl
    if (await _probeUrl('$gatewayBaseUrl/health')) {
      _consecutiveFailures = 0;
      if (!isPaired && !_isAutoPairing) {
        _isAutoPairing = true;
        autoPair().whenComplete(() => _isAutoPairing = false);
      }
      return true;
    }

    _consecutiveFailures++;

    // 2. Only probe candidate URLs if current gateway failed repeatedly (prevents mobile lag)
    if (_consecutiveFailures >= 2) {
      for (final candidate in candidateGatewayUrls) {
        if (candidate == gatewayBaseUrl) continue;
        if (await _probeUrl('$candidate/health')) {
          gatewayBaseUrl = candidate;
          _consecutiveFailures = 0;
          if (!isPaired && !_isAutoPairing) {
            _isAutoPairing = true;
            autoPair().whenComplete(() => _isAutoPairing = false);
          }
          return true;
        }
      }
    }

    // 3. Fallback direct to task service
    try {
      final res = await _httpGet('$taskServiceBaseUrl/health');
      return res['status'] == 'ok';
    } catch (_) {
      return false;
    }
  }

  Future<bool> _probeUrl(String url) async {
    final sw = Stopwatch()..start();
    try {
      final uri = Uri.parse(url);
      final request = await _client.getUrl(uri).timeout(const Duration(milliseconds: 900));
      final response = await request.close().timeout(const Duration(milliseconds: 900));
      sw.stop();
      if (response.statusCode >= 200 && response.statusCode < 300) {
        _recordLatency(sw.elapsedMilliseconds);
        return true;
      }
      return false;
    } catch (_) {
      return false;
    }
  }

  void _recordLatency(int ms) {
    lastLatencyMs = ms;
    latencyHistory.add(ms.toDouble());
    if (latencyHistory.length > 18) {
      latencyHistory.removeAt(0);
    }
  }

  /// Creates a scheduled reminder directly via Gateway -> Automation Service
  Future<ReminderItem?> createReminder({
    required String title,
    String? description,
    required DateTime triggerAt,
    String targetDevice = 'any',
  }) async {
    final body = {
      'title': title,
      'description': description,
      'trigger_at': triggerAt.toUtc().toIso8601String(),
      'target_device': targetDevice,
    };
    try {
      final data = await _httpPost('$gatewayBaseUrl/api/v1/reminders', body);
      return ReminderItem.fromJson(data);
    } catch (_) {
      try {
        final data = await _httpPost('$automationServiceBaseUrl/api/v1/reminders', body);
        return ReminderItem.fromJson(data);
      } catch (_) {
        return null;
      }
    }
  }

  /// Fetches contextual memories across Working, Short-Term, Long-Term & Archival tiers
  Future<List<MemoryEntryItem>> getMemories({
    String? category,
    String? tier,
    bool includeArchived = true,
  }) async {
    final qp = <String, String>{};
    if (category != null && category.isNotEmpty) qp['category'] = category;
    if (tier != null && tier.isNotEmpty) qp['tier'] = tier;
    qp['include_archived'] = includeArchived.toString();
    final query = '?${Uri(queryParameters: qp).query}';
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/memory$query');
      final list = (data as List<dynamic>?) ?? [];
      return list.map((e) => MemoryEntryItem.fromJson(e as Map<String, dynamic>)).toList();
    } catch (_) {
      try {
        final data = await _httpGet('$automationServiceBaseUrl/api/v1/memory$query');
        final list = (data as List<dynamic>?) ?? [];
        return list.map((e) => MemoryEntryItem.fromJson(e as Map<String, dynamic>)).toList();
      } catch (_) {
        return [];
      }
    }
  }

  /// Stores a new memory fact, preference, procedural rule, or note
  Future<MemoryEntryItem?> storeMemory({
    required String content,
    String category = 'note',
    String? tier,
    double importance = 0.65,
    Map<String, dynamic> metadata = const {},
  }) async {
    final body = {
      'content': content,
      'category': category,
      if (tier != null && tier.isNotEmpty) 'tier': tier,
      'importance': importance,
      'metadata': metadata,
    };
    try {
      final data = await _httpPost('$gatewayBaseUrl/api/v1/memory', body);
      return MemoryEntryItem.fromJson(data);
    } catch (_) {
      try {
        final data = await _httpPost('$automationServiceBaseUrl/api/v1/memory', body);
        return MemoryEntryItem.fromJson(data);
      } catch (_) {
        return null;
      }
    }
  }

  /// Fetches the 4 memory tiers compiled into one editable text block per section
  Future<Map<String, String>?> getMemoryTierDocuments() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/memory/tier-documents');
      final docs = (data['documents'] as Map<String, dynamic>?) ?? {};
      return docs.map((k, v) => MapEntry(k, (v ?? '').toString()));
    } catch (_) {
      try {
        final data = await _httpGet('$automationServiceBaseUrl/api/v1/memory/tier-documents');
        final docs = (data['documents'] as Map<String, dynamic>?) ?? {};
        return docs.map((k, v) => MapEntry(k, (v ?? '').toString()));
      } catch (_) {
        return null;
      }
    }
  }

  /// Replaces a memory tier with the user's single edited text box
  Future<bool> saveMemoryTierDocument(String tier, String text) async {
    final body = {'text': text};
    try {
      await _httpRequest('PUT', '$gatewayBaseUrl/api/v1/memory/tier-document/$tier', body: body);
      return true;
    } catch (_) {
      try {
        await _httpRequest('PUT', '$automationServiceBaseUrl/api/v1/memory/tier-document/$tier', body: body);
        return true;
      } catch (_) {
        return false;
      }
    }
  }

  /// Updates, promotes, or archives a memory entry
  Future<MemoryEntryItem?> updateMemory(
    String entryId, {
    String? content,
    String? tier,
    String? category,
    bool? archived,
  }) async {
    final body = <String, dynamic>{
      'content': ?content,
      'tier': ?tier,
      'category': ?category,
      'archived': ?archived,
    };
    try {
      final data = await _httpRequest('PATCH', '$gatewayBaseUrl/api/v1/memory/$entryId', body: body);
      return MemoryEntryItem.fromJson(data as Map<String, dynamic>);
    } catch (_) {
      try {
        final data = await _httpRequest('PATCH', '$automationServiceBaseUrl/api/v1/memory/$entryId', body: body);
        return MemoryEntryItem.fromJson(data as Map<String, dynamic>);
      } catch (_) {
        return null;
      }
    }
  }

  /// Deletes a memory entry
  Future<bool> deleteMemory(String entryId) async {
    try {
      await _httpRequest('DELETE', '$gatewayBaseUrl/api/v1/memory/$entryId');
      return true;
    } catch (_) {
      try {
        await _httpRequest('DELETE', '$automationServiceBaseUrl/api/v1/memory/$entryId');
        return true;
      } catch (_) {
        return false;
      }
    }
  }

  /// Searches contextual memories semantically across tiers
  Future<List<MemoryEntryItem>> searchMemories({
    required String query,
    String? category,
    String? tier,
    int limit = 10,
    double minSimilarity = 0.1,
  }) async {
    final body = {
      'query': query,
      if (category != null && category.isNotEmpty) 'category': category,
      if (tier != null && tier.isNotEmpty) 'tier': tier,
      'limit': limit,
      'min_similarity': minSimilarity,
    };
    try {
      final data = await _httpPost('$gatewayBaseUrl/api/v1/memory/search', body);
      final list = (data['results'] as List<dynamic>?) ?? [];
      return list.map((e) => MemoryEntryItem.fromJson(e as Map<String, dynamic>)).toList();
    } catch (_) {
      try {
        final data = await _httpPost('$automationServiceBaseUrl/api/v1/memory/search', body);
        final list = (data['results'] as List<dynamic>?) ?? [];
        return list.map((e) => MemoryEntryItem.fromJson(e as Map<String, dynamic>)).toList();
      } catch (_) {
        return [];
      }
    }
  }

  Future<MemoryStatsItem?> getMemoryStats() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/memory/stats');
      return MemoryStatsItem.fromJson(data as Map<String, dynamic>);
    } catch (_) {
      try {
        final data = await _httpGet('$automationServiceBaseUrl/api/v1/memory/stats');
        return MemoryStatsItem.fromJson(data as Map<String, dynamic>);
      } catch (_) {
        return null;
      }
    }
  }

  Future<List<MemoryEventItem>> getMemoryEvents({int limit = 25}) async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/memory/events?limit=$limit');
      final list = (data as List<dynamic>?) ?? [];
      return list.map((e) => MemoryEventItem.fromJson(e as Map<String, dynamic>)).toList();
    } catch (_) {
      try {
        final data = await _httpGet('$automationServiceBaseUrl/api/v1/memory/events?limit=$limit');
        final list = (data as List<dynamic>?) ?? [];
        return list.map((e) => MemoryEventItem.fromJson(e as Map<String, dynamic>)).toList();
      } catch (_) {
        return [];
      }
    }
  }

  Future<Map<String, dynamic>?> consolidateMemories() async {
    try {
      return await _httpPost('$gatewayBaseUrl/api/v1/memory/consolidate', {});
    } catch (_) {
      try {
        return await _httpPost('$automationServiceBaseUrl/api/v1/memory/consolidate', {});
      } catch (_) {
        return null;
      }
    }
  }

  /// Fetches aggregated microservices cluster health
  Future<Map<String, dynamic>?> getClusterHealth() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/health/cluster');
      return data as Map<String, dynamic>?;
    } catch (_) {
      return null;
    }
  }

  /// Fetches recent gateway security audit logs
  Future<List<Map<String, dynamic>>> getAuditLogs({int limit = 25}) async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/audit/logs?limit=$limit');
      final list = (data as List<dynamic>?) ?? [];
      return list.cast<Map<String, dynamic>>();
    } catch (_) {
      return [];
    }
  }

  /// Performs SSRF-safe web research directly via Gateway
  Future<Map<String, dynamic>?> performResearch({
    required String query,
    int maxSources = 3,
  }) async {
    try {
      return await _httpPost(
        '$gatewayBaseUrl/api/v1/research/search',
        {'query': query, 'max_sources': maxSources},
      );
    } catch (_) {
      return null;
    }
  }

  /// Fetches shared cross-device chat history from Gateway database
  Future<List<Map<String, String>>> getChatHistory({int limit = 250, String? query}) async {
    try {
      final params = <String, String>{'limit': '$limit'};
      if (query != null && query.trim().isNotEmpty) {
        params['q'] = query.trim();
      }
      final uri = Uri.parse('$gatewayBaseUrl/api/v1/chats').replace(queryParameters: params);
      final data = await _httpGet(uri.toString());
      final list = (data as List<dynamic>?) ?? [];
      return list.map((item) {
        final map = item as Map<String, dynamic>;
        return {
          'id': (map['id'] as String?) ?? '',
          'role': (map['role'] as String?) ?? 'assistant',
          'text': (map['text'] as String?) ?? '',
          'device': (map['device'] as String?) ?? 'unknown',
          'created_at': (map['created_at'] as String?) ?? '',
        };
      }).toList();
    } catch (_) {
      return [];
    }
  }

  /// Diagrams the assistant drew, newest first, or null when they could not be loaded.
  Future<List<VisualDiagram>?> getVisuals() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/visuals');
      if (data is! List) return null;
      return data.map(VisualDiagram.tryParse).nonNulls.toList();
    } catch (_) {
      return null;
    }
  }

  Future<bool> deleteVisual(String id) async {
    try {
      await _httpRequest('DELETE', '$gatewayBaseUrl/api/v1/visuals/${Uri.encodeComponent(id)}');
      return true;
    } catch (_) {
      return false;
    }
  }

  /// Clears synchronized chat history in Gateway database
  Future<bool> clearChatHistory() async {
    try {
      final uri = Uri.parse('$gatewayBaseUrl/api/v1/chats');
      final request = await _client.deleteUrl(uri);
      final response = await request.close();
      await response.drain<void>();
      return response.statusCode >= 200 && response.statusCode < 300;
    } catch (_) {
      return false;
    }
  }

  /// Initiates device pairing handshake with Windows workstation
  Future<Map<String, dynamic>?> initiatePairing({
    required String deviceId,
    required String deviceName,
    String deviceType = 'android',
  }) async {
    try {
      return await _httpPost(
        '$gatewayBaseUrl/api/v1/devices/pair/init',
        {
          'device_id': deviceId,
          'device_name': deviceName,
          'device_type': deviceType,
        },
      );
    } catch (_) {
      try {
        return await _httpPost(
          '$taskServiceBaseUrl/api/v1/devices/pair/init',
          {
            'device_id': deviceId,
            'device_name': deviceName,
            'device_type': deviceType,
          },
        );
      } catch (_) {
        return null;
      }
    }
  }

  /// Confirms device pairing with 6-digit PIN code
  Future<bool> confirmPairing({
    required String pairingSessionId,
    required String pinCode,
    required String deviceId,
  }) async {
    try {
      final res = await _httpPost(
        '$gatewayBaseUrl/api/v1/devices/pair/confirm',
        {
          'pairing_session_id': pairingSessionId,
          'pin_code': pinCode,
          'device_id': deviceId,
        },
      );
      if (res['status'] == 'confirmed') {
        isPaired = true;
        authToken = res['auth_token'] as String?;
        return true;
      }
      return false;
    } catch (_) {
      try {
        final res = await _httpPost(
          '$taskServiceBaseUrl/api/v1/devices/pair/confirm',
          {
            'pairing_session_id': pairingSessionId,
            'pin_code': pinCode,
            'device_id': deviceId,
          },
        );
        if (res['status'] == 'confirmed') {
          isPaired = true;
          authToken = res['auth_token'] as String?;
          return true;
        }
        return false;
      } catch (_) {
        return false;
      }
    }
  }

  /// Automatically pairs device on local network without PIN
  Future<bool> autoPair({
    String deviceId = 'android_companion_phone',
    String deviceName = 'Android Phone',
    String deviceType = 'android',
  }) async {
    try {
      final res = await _httpPost(
        '$gatewayBaseUrl/api/v1/devices/pair/auto',
        {
          'device_id': deviceId,
          'device_name': deviceName,
          'device_type': deviceType,
        },
      );
      if (res['status'] == 'confirmed') {
        isPaired = true;
        authToken = res['auth_token'] as String?;
        return true;
      }
      return false;
    } catch (_) {
      try {
        final res = await _httpPost(
          '$taskServiceBaseUrl/api/v1/devices/pair/auto',
          {
            'device_id': deviceId,
            'device_name': deviceName,
            'device_type': deviceType,
          },
        );
        if (res['status'] == 'confirmed') {
          isPaired = true;
          authToken = res['auth_token'] as String?;
          return true;
        }
        return false;
      } catch (_) {
        return false;
      }
    }
  }

  /// Fetches all active paired companion devices
  Future<List<Map<String, dynamic>>> getPairedDevices() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/devices/paired');
      final list = (data as List<dynamic>?) ?? [];
      return list.cast<Map<String, dynamic>>();
    } catch (_) {
      try {
        final data = await _httpGet('$taskServiceBaseUrl/api/v1/devices/paired');
        final list = (data as List<dynamic>?) ?? [];
        return list.cast<Map<String, dynamic>>();
      } catch (_) {
        return [];
      }
    }
  }

  /// Syncs offline action batch with Gateway and fetches new events
  Future<SyncBatchResult?> syncBatch({
    required String deviceId,
    String? lastEventId,
    List<OfflineAction> offlineActions = const [],
  }) async {
    try {
      final data = await _httpPost(
        '$gatewayBaseUrl/api/v1/sync/batch',
        {
          'device_id': deviceId,
          'last_event_id': lastEventId,
          'offline_actions': offlineActions.map((a) => a.toJson()).toList(),
        },
      );
      return SyncBatchResult.fromJson(data);
    } catch (_) {
      return null;
    }
  }

  /// Fetches new sync events since watermark from Gateway
  Future<List<SyncEventItem>> fetchSyncEvents({String? lastEventId}) async {
    try {
      final url = lastEventId != null
          ? '$gatewayBaseUrl/api/v1/sync/events?last_event_id=$lastEventId'
          : '$gatewayBaseUrl/api/v1/sync/events';
      final data = await _httpGet(url);
      final list = (data as List<dynamic>?) ?? [];
      return list.map((e) => SyncEventItem.fromJson(e as Map<String, dynamic>)).toList();
    } catch (_) {
      return [];
    }
  }

  /// Opens or reveals a file/folder on the Windows workstation.
  Future<bool> openPath(String path, {bool reveal = true}) async {
    // 1. If running on Windows desktop natively, launch explorer directly
    if (Platform.isWindows) {
      try {
        if (reveal) {
          await Process.run('explorer.exe', ['/select,', path]);
        } else {
          await Process.run('explorer.exe', [path]);
        }
        return true;
      } catch (_) {
        // Fall back to gateway API
      }
    }

    // 2. Cross-device or fallback via Gateway endpoint
    try {
      await _httpPost(
        '$gatewayBaseUrl/api/v1/files/open',
        {'path': path, 'reveal': reveal},
      );
      return true;
    } catch (_) {
      return false;
    }
  }

  /// Safely previews text content of a file on the workstation
  Future<Map<String, dynamic>?> readFile(String path, {int maxBytes = 15000}) async {
    try {
      final res = await _httpPost(
        '$gatewayBaseUrl/api/v1/files/read',
        {'file_path': path, 'max_bytes': maxBytes},
      );
      return res;
    } catch (_) {
      return null;
    }
  }

  /// Renames a file on the workstation
  Future<Map<String, dynamic>?> renameFile(String path, String newName) async {
    try {
      final res = await _httpPost(
        '$gatewayBaseUrl/api/v1/files/rename',
        {'file_path': path, 'new_name': newName},
      );
      return res;
    } catch (_) {
      return null;
    }
  }

  /// Moves a file to destination folder or path
  Future<Map<String, dynamic>?> moveFile(String sourcePath, String destinationPath, {bool overwrite = false}) async {
    try {
      final res = await _httpPost(
        '$gatewayBaseUrl/api/v1/files/move',
        {
          'source_path': sourcePath,
          'destination_path': destinationPath,
          'overwrite': overwrite,
        },
      );
      return res;
    } catch (_) {
      return null;
    }
  }

  /// Safely recycles or deletes a file on the workstation
  Future<bool> deleteFile(String path, {bool permanent = false}) async {
    try {
      await _httpPost(
        '$gatewayBaseUrl/api/v1/files/delete',
        {'file_path': path, 'permanent': permanent},
      );
      return true;
    } catch (_) {
      return false;
    }
  }

  /// Fetches available expressive AI voice profiles
  Future<List<VoiceProfileItem>> getVoices() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/voice/voices');
      final list = (data as List<dynamic>?) ?? [];
      return list.map((e) => VoiceProfileItem.fromJson(e as Map<String, dynamic>)).toList();
    } catch (_) {
      try {
        final data = await _httpGet('$routerServiceBaseUrl/api/v1/router/voice/voices');
        final list = (data as List<dynamic>?) ?? [];
        return list.map((e) => VoiceProfileItem.fromJson(e as Map<String, dynamic>)).toList();
      } catch (_) {
        return [];
      }
    }
  }

  /// Synthesizes emotion-modulated spoken segments via Edge Neural TTS
  Future<VoiceSynthesisResult?> synthesizeVoice({
    required String text,
    required VoiceSettings settings,
    String? userPrompt,
  }) async {
    final body = {
      'text': text,
      'user_prompt': userPrompt,
      'voice_id': settings.voiceId,
      'speed': settings.speed,
      'pitch': settings.pitch,
      'volume': settings.volume,
      'pause_ms': settings.pauseMs,
      'expressiveness': settings.expressiveness,
      'emotional_intensity': settings.emotionalIntensity,
      'mix_bangla_english': settings.mixBanglaEnglish,
      'language_mode': settings.languageMode,
      'use_live_voice': settings.geminiLiveMode,
      'live_model': settings.liveModel,
    };
    try {
      final data = await _httpPost('$gatewayBaseUrl/api/v1/voice/synthesize', body);
      return VoiceSynthesisResult.fromJson(data);
    } catch (_) {
      try {
        final data = await _httpPost('$routerServiceBaseUrl/api/v1/router/voice/synthesize', body);
        return VoiceSynthesisResult.fromJson(data);
      } catch (_) {
        return null;
      }
    }
  }

  /// Transcribes spoken audio (English, Bangla, or mixed Banglish) via Gemini STT
  Future<Map<String, dynamic>?> transcribeVoice({
    required String audioBase64,
    String mimeType = 'audio/wav',
    String languageHint = 'bangla_mixed',
  }) async {
    final body = {
      'audio_base64': audioBase64,
      'mime_type': mimeType,
      'language_hint': languageHint,
    };
    try {
      return await _httpPost('$gatewayBaseUrl/api/v1/voice/transcribe', body);
    } catch (_) {
      try {
        return await _httpPost('$routerServiceBaseUrl/api/v1/router/voice/transcribe', body);
      } catch (_) {
        return null;
      }
    }
  }

  /// Streams real-time NDJSON events from either /voice/synthesize/stream or /voice/converse/stream
  Stream<Map<String, dynamic>> _postNdjsonStream(
    String primaryUrl,
    String fallbackUrl,
    Map<String, dynamic> body,
  ) async* {
    HttpClientResponse? response;
    for (final url in [primaryUrl, fallbackUrl]) {
      try {
        final uri = Uri.parse(url);
        final request = await _client.postUrl(uri);
        request.headers.set(HttpHeaders.contentTypeHeader, 'application/json');
        request.add(utf8.encode(jsonEncode(body)));
        final resp = await request.close();
        if (resp.statusCode >= 200 && resp.statusCode < 300) {
          response = resp;
          break;
        }
      } catch (_) {
        continue;
      }
    }
    if (response == null) {
      yield {'type': 'error', 'detail': 'Voice streaming endpoint unreachable.'};
      return;
    }

    await for (final line in response.transform(utf8.decoder).transform(const LineSplitter())) {
      final trimmed = line.trim();
      if (trimmed.isEmpty) continue;
      try {
        yield jsonDecode(trimmed) as Map<String, dynamic>;
      } catch (_) {}
    }
  }

  /// Streams TTS audio segments sentence-by-sentence in real time
  Stream<Map<String, dynamic>> synthesizeVoiceStream({
    required String text,
    required VoiceSettings settings,
    String? userPrompt,
  }) {
    final body = {
      'text': text,
      'user_prompt': userPrompt,
      'voice_id': settings.voiceId,
      'speed': settings.speed,
      'pitch': settings.pitch,
      'volume': settings.volume,
      'pause_ms': settings.pauseMs,
      'expressiveness': settings.expressiveness,
      'emotional_intensity': settings.emotionalIntensity,
      'mix_bangla_english': settings.mixBanglaEnglish,
      'language_mode': settings.languageMode,
      'use_live_voice': settings.geminiLiveMode,
      'live_model': settings.liveModel,
    };
    return _postNdjsonStream(
      '$gatewayBaseUrl/api/v1/voice/synthesize/stream',
      '$routerServiceBaseUrl/api/v1/router/voice/synthesize/stream',
      body,
    );
  }

  /// Streams real-time voice turn: audio -> STT transcript -> AI reply -> TTS chunks
  Stream<Map<String, dynamic>> converseVoiceStream({
    String? audioBase64,
    String? prompt,
    required VoiceSettings settings,
    bool speakReply = true,
  }) {
    final context = Platform.isAndroid ? 'android' : 'windows';
    final body = {
      'audio_base64': ?audioBase64,
      'mime_type': 'audio/wav',
      'prompt': ?prompt,
      'device_context': context,
      'language_mode': settings.languageMode,
      'voice_id': settings.voiceId,
      'speed': settings.speed,
      'pitch': settings.pitch,
      'volume': settings.volume,
      'pause_ms': settings.pauseMs,
      'expressiveness': settings.expressiveness,
      'emotional_intensity': settings.emotionalIntensity,
      'mix_bangla_english': settings.mixBanglaEnglish,
      'speak_reply': speakReply,
      'use_live_voice': settings.geminiLiveMode,
      'live_model': settings.liveModel,
    };
    return _postNdjsonStream(
      '$gatewayBaseUrl/api/v1/voice/converse/stream',
      '$routerServiceBaseUrl/api/v1/router/voice/converse/stream',
      body,
    );
  }

  /// Builds primary Gateway and fallback Router WebSocket URIs for Gemini 4 Live audio.
  /// Voice always goes through the gateway. Connecting straight to the router would leave the conversation unsaved.
  Uri buildLiveVoiceUri(
    VoiceSettings settings, {
    bool screenConsentGranted = false,
    bool screenWatchEnabled = false,
  }) {
    final context = Platform.isAndroid ? 'android' : 'windows';
    final query = {
      'voice_id': settings.voiceId,
      'language_mode': settings.languageMode,
      'emotional_intensity': settings.emotionalIntensity.toStringAsFixed(2),
      'speed': settings.speed.toStringAsFixed(2),
      'pitch': settings.pitch.toString(),
      'pause_ms': settings.pauseMs.toString(),
      'expressiveness': settings.expressiveness.toStringAsFixed(2),
      'live_model': settings.liveModel,
      'device_context': context,
      'device_id': context,
      'screen_consent_granted': screenConsentGranted ? 'true' : 'false',
      'screen_watch_enabled': screenWatchEnabled ? 'true' : 'false',
    };

    final parsed = Uri.parse(gatewayBaseUrl);
    final wsScheme = parsed.scheme == 'https' ? 'wss' : 'ws';
    return parsed.replace(scheme: wsScheme, path: '/api/v1/voice/ws/live', queryParameters: query);
  }

  /// Builds Gateway WebSocket URI for real-time agent queue & proactive companion events.
  Uri buildEventsWsUri() {
    final device = Platform.isAndroid ? 'android' : 'windows';
    final parsed = Uri.parse(gatewayBaseUrl);
    final wsScheme = parsed.scheme == 'https' ? 'wss' : 'ws';
    return parsed.replace(scheme: wsScheme, path: '/ws/events/$device');
  }

  Future<Map<String, dynamic>?> getAgentsStatus() async {
    try {
      return await _httpGet('$gatewayBaseUrl/api/v1/agents/status') as Map<String, dynamic>;
    } catch (_) {
      try {
        return await _httpGet('$routerServiceBaseUrl/api/v1/router/agents/status') as Map<String, dynamic>;
      } catch (_) {
        return null;
      }
    }
  }

  Future<CharacterProfileItem?> getCharacterProfile() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/character');
      return CharacterProfileItem.fromJson(data as Map<String, dynamic>);
    } catch (_) {
      try {
        final data = await _httpGet('$routerServiceBaseUrl/api/v1/router/character');
        return CharacterProfileItem.fromJson(data as Map<String, dynamic>);
      } catch (_) {
        return null;
      }
    }
  }

  Future<CharacterProfileItem?> updateCharacterProfile(Map<String, dynamic> patch) async {
    try {
      final data = await _httpRequest('PATCH', '$gatewayBaseUrl/api/v1/character', body: patch);
      return CharacterProfileItem.fromJson(data as Map<String, dynamic>);
    } catch (_) {
      try {
        final data = await _httpRequest('PATCH', '$routerServiceBaseUrl/api/v1/router/character', body: patch);
        return CharacterProfileItem.fromJson(data as Map<String, dynamic>);
      } catch (_) {
        return null;
      }
    }
  }

  Future<bool> updateTaskPriority(String taskId, String priority) async {
    try {
      await _httpRequest('PATCH', '$gatewayBaseUrl/api/v1/tasks/$taskId', body: {'priority': priority});
      return true;
    } catch (_) {
      try {
        await _httpRequest('PATCH', '$taskServiceBaseUrl/api/v1/tasks/$taskId', body: {'priority': priority});
        return true;
      } catch (_) {
        return false;
      }
    }
  }

  Future<bool> cancelTask(String taskId) async {
    try {
      await _httpPost('$gatewayBaseUrl/api/v1/tasks/$taskId/cancel', {});
      return true;
    } catch (_) {
      try {
        await _httpPost('$taskServiceBaseUrl/api/v1/tasks/$taskId/cancel', {});
        return true;
      } catch (_) {
        return false;
      }
    }
  }

  Future<FileIndexStatsItem?> getFileIndexStats() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/files/index/stats');
      return FileIndexStatsItem.fromJson(data as Map<String, dynamic>);
    } catch (_) {
      try {
        final data = await _httpGet('$automationServiceBaseUrl/api/v1/files/index/stats');
        return FileIndexStatsItem.fromJson(data as Map<String, dynamic>);
      } catch (_) {
        return null;
      }
    }
  }

  Future<FileIndexStatsItem?> updateFileIndexConfig(Map<String, dynamic> patch) async {
    try {
      final data = await _httpRequest('PATCH', '$gatewayBaseUrl/api/v1/files/index/config', body: patch);
      return FileIndexStatsItem.fromJson(data as Map<String, dynamic>);
    } catch (_) {
      try {
        final data = await _httpRequest('PATCH', '$automationServiceBaseUrl/api/v1/files/index/config', body: patch);
        return FileIndexStatsItem.fromJson(data as Map<String, dynamic>);
      } catch (_) {
        return null;
      }
    }
  }

  Future<Map<String, dynamic>> browseFileIndex({
    String driveLetter = '',
    String mediaKind = 'all',
    String query = '',
    int limit = 80,
    int offset = 0,
  }) async {
    final qs = Uri(queryParameters: {
      'drive_letter': driveLetter,
      'media_kind': mediaKind,
      'query': query,
      'limit': '$limit',
      'offset': '$offset',
    }).query;
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/files/index/browse?$qs');
      return data as Map<String, dynamic>;
    } catch (_) {
      final data = await _httpGet('$automationServiceBaseUrl/api/v1/files/index/browse?$qs');
      return data as Map<String, dynamic>;
    }
  }

  Future<Map<String, dynamic>> searchFileIndexHybrid(String query, {int limit = 25}) async {
    final body = {'query': query, 'limit': limit};
    try {
      return await _httpPost('$gatewayBaseUrl/api/v1/files/search', body);
    } catch (_) {
      return await _httpPost('$automationServiceBaseUrl/api/v1/files/search', body);
    }
  }

  Future<List<Map<String, dynamic>>> getFileChunks(String fileId) async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/files/index/chunks/$fileId');
      final chunks = (data['chunks'] as List<dynamic>?) ?? [];
      return chunks.cast<Map<String, dynamic>>();
    } catch (_) {
      final data = await _httpGet('$automationServiceBaseUrl/api/v1/files/index/chunks/$fileId');
      final chunks = (data['chunks'] as List<dynamic>?) ?? [];
      return chunks.cast<Map<String, dynamic>>();
    }
  }

  Future<List<Map<String, dynamic>>> listSkills() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/skills');
      return (data as List<dynamic>).cast<Map<String, dynamic>>();
    } catch (_) {
      try {
        final data = await _httpGet('$routerServiceBaseUrl/api/v1/router/skills');
        return (data as List<dynamic>).cast<Map<String, dynamic>>();
      } catch (_) {
        return [];
      }
    }
  }

  Future<Map<String, dynamic>?> getSkillDetail(String name) async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/skills/$name');
      return data as Map<String, dynamic>;
    } catch (_) {
      try {
        final data = await _httpGet('$routerServiceBaseUrl/api/v1/router/skills/$name');
        return data as Map<String, dynamic>;
      } catch (_) {
        return null;
      }
    }
  }

  Future<List<Map<String, dynamic>>> listPlugins() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/plugins');
      final items = (data['items'] as List<dynamic>?) ?? [];
      return items.cast<Map<String, dynamic>>();
    } catch (_) {
      return [];
    }
  }

  Future<Map<String, dynamic>?> getEnginesStatus() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/engines/status');
      return data as Map<String, dynamic>;
    } catch (_) {
      try {
        final data = await _httpGet('$routerServiceBaseUrl/api/v1/router/engines/status');
        return data as Map<String, dynamic>;
      } catch (_) {
        return null;
      }
    }
  }

  Future<Map<String, dynamic>?> getMonitorStatus() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/monitor/status');
      return data as Map<String, dynamic>;
    } catch (_) {
      try {
        final data = await _httpGet('$routerServiceBaseUrl/api/v1/router/monitor/status');
        return data as Map<String, dynamic>;
      } catch (_) {
        return null;
      }
    }
  }

  Future<List<Map<String, dynamic>>> listCronJobs() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/jobs');
      return (data as List<dynamic>).cast<Map<String, dynamic>>();
    } catch (_) {
      try {
        final data = await _httpGet('$automationServiceBaseUrl/api/v1/jobs');
        return (data as List<dynamic>).cast<Map<String, dynamic>>();
      } catch (_) {
        return [];
      }
    }
  }

  Future<Map<String, dynamic>?> createCronJob(Map<String, dynamic> payload) async {
    try {
      return await _httpPost('$gatewayBaseUrl/api/v1/jobs', payload);
    } catch (_) {
      try {
        return await _httpPost('$automationServiceBaseUrl/api/v1/jobs', payload);
      } catch (_) {
        return null;
      }
    }
  }

  Future<bool> deleteCronJob(String jobId) async {
    try {
      await _httpRequest('DELETE', '$gatewayBaseUrl/api/v1/jobs/$jobId');
      return true;
    } catch (_) {
      try {
        await _httpRequest('DELETE', '$automationServiceBaseUrl/api/v1/jobs/$jobId');
        return true;
      } catch (_) {
        return false;
      }
    }
  }

  Future<List<Map<String, dynamic>>> getUndoHistory() async {
    try {
      final data = await _httpGet('$gatewayBaseUrl/api/v1/undo/history');
      final items = (data['items'] as List<dynamic>?) ?? [];
      return items.cast<Map<String, dynamic>>();
    } catch (_) {
      return [];
    }
  }

  Future<Map<String, dynamic>?> triggerUndoLast() async {
    try {
      return await _httpPost('$gatewayBaseUrl/api/v1/undo/last', {});
    } catch (_) {
      return null;
    }
  }
}

final apiService = ApiService();

