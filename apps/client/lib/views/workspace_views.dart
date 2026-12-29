import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/models/approval.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/models/memory.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';
import 'package:personal_ai_assistant_apps/widgets/approval_card.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/task_card.dart';

/// `file_agent` reads as `File agent`.
String _words(String code) {
  final words = code.replaceAll('_', ' ').trim();
  return words.isEmpty ? '' : words[0].toUpperCase() + words.substring(1);
}

/// Space above every group of a page but the first.
const _groupGap = SizedBox(height: 24);

class WorkspacesTasksView extends StatefulWidget {
  final List<TaskItem> tasks;
  final List<ApprovalItem> pendingApprovals;
  final List<AgentWorkerItem> agentWorkers;
  final List<AgentTraceItem> agentTraces;
  final List<AgentMessageItem> agentMessages;
  final DeviceActivityItem? deviceActivity;
  final bool isResolvingApproval;
  final Function(ApprovalItem, bool) onResolveApproval;
  final Future<void> Function()? onRefresh;
  final ValueChanged<TaskItem>? onPromoteTask;
  final ValueChanged<TaskItem>? onCancelTask;
  final Future<bool> Function(String title, String? description, String priority, String agentRole)? onCreateTask;

  const WorkspacesTasksView({
    super.key,
    required this.tasks,
    required this.pendingApprovals,
    this.agentWorkers = const [],
    this.agentTraces = const [],
    this.agentMessages = const [],
    this.deviceActivity,
    required this.isResolvingApproval,
    required this.onResolveApproval,
    this.onRefresh,
    this.onPromoteTask,
    this.onCancelTask,
    this.onCreateTask,
  });

  @override
  State<WorkspacesTasksView> createState() => _WorkspacesTasksViewState();
}

class _WorkspacesTasksViewState extends State<WorkspacesTasksView> {
  String _statusFilter = 'all';
  String _traceRoleFilter = 'all';
  String _traceKindFilter = 'all';

  String _agentName(String role) {
    for (final worker in widget.agentWorkers) {
      if (worker.role == role) return worker.label;
    }
    return _words(role);
  }

  void _openAgentDialog(AgentWorkerItem worker) {
    final roleTraces = widget.agentTraces
        .where((t) => t.agentRole == worker.role || t.targetRole == worker.role)
        .toList();
    final roleMessages = widget.agentMessages
        .where((m) => m.fromRole == worker.role || m.toRole == worker.role)
        .toList();
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(worker.label),
        content: Container(
          width: 620,
          constraints: const BoxConstraints(maxHeight: 420),
          child: ListView(
            shrinkWrap: true,
            children: [
              Text(
                worker.isWorking
                    ? 'Working on: ${worker.currentTaskTitle ?? 'a task'}'
                    : 'Free now, ${worker.queuedCount} waiting, ${worker.completedCount} done',
                style: HudText.strong,
              ),
              if ((worker.lastSummary ?? '').trim().isNotEmpty) ...[
                const SizedBox(height: 4),
                Text('Last result: ${worker.lastSummary}', style: HudText.dim),
              ],
              const SizedBox(height: 16),
              const HudHeading(title: 'Thoughts and tools'),
              const SizedBox(height: 4),
              if (roleTraces.isEmpty)
                const Text('This agent has not done anything yet.', style: HudText.dim)
              else
                ...roleTraces.take(40).map((t) => _TraceRow(trace: t, agent: _agentName(t.agentRole))),
              if (roleMessages.isNotEmpty) ...[
                const SizedBox(height: 16),
                const HudHeading(title: 'Messages between agents'),
                const SizedBox(height: 4),
                for (final m in roleMessages.take(20))
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 6),
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('${_agentName(m.fromRole)} to ${_agentName(m.toRole)}', style: HudText.dim),
                        Text(m.content, style: HudText.body),
                      ],
                    ),
                  ),
              ],
            ],
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(ctx).pop(), child: const Text('Close')),
        ],
      ),
    );
  }

  Future<void> _openQueueTaskDialog() async {
    final onCreate = widget.onCreateTask;
    if (onCreate == null) return;
    final titleCtrl = TextEditingController();
    final descCtrl = TextEditingController();
    var priority = 'normal';
    var role = 'scheduler_agent';
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setD) => AlertDialog(
          title: const Text('Add Task to Queue'),
          content: SizedBox(
            width: 420,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: titleCtrl,
                  autofocus: true,
                  decoration: const InputDecoration(labelText: 'Task Title *', hintText: 'e.g. Sync remaining TMDb titles'),
                ),
                const SizedBox(height: 8),
                TextField(
                  controller: descCtrl,
                  maxLines: 2,
                  decoration: const InputDecoration(labelText: 'Notes / Details (optional)'),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: DropdownButtonFormField<String>(
                        initialValue: priority,
                        decoration: const InputDecoration(labelText: 'Priority'),
                        items: const [
                          DropdownMenuItem(value: 'low', child: Text('Low')),
                          DropdownMenuItem(value: 'normal', child: Text('Normal')),
                          DropdownMenuItem(value: 'high', child: Text('High')),
                          DropdownMenuItem(value: 'critical', child: Text('Critical')),
                        ],
                        onChanged: (v) => setD(() => priority = v ?? 'normal'),
                      ),
                    ),
                    const SizedBox(width: 8),
                    Expanded(
                      child: DropdownButtonFormField<String>(
                        initialValue: role,
                        decoration: const InputDecoration(labelText: 'Agent'),
                        items: const [
                          DropdownMenuItem(value: 'scheduler_agent', child: Text('Scheduler / Entertainment')),
                          DropdownMenuItem(value: 'file_agent', child: Text('File Agent')),
                          DropdownMenuItem(value: 'desktop_agent', child: Text('Desktop Agent')),
                          DropdownMenuItem(value: 'research_agent', child: Text('Research Agent')),
                          DropdownMenuItem(value: 'memory_agent', child: Text('Memory Agent')),
                          DropdownMenuItem(value: 'supervisor', child: Text('Main Supervisor')),
                        ],
                        onChanged: (v) => setD(() => role = v ?? 'scheduler_agent'),
                      ),
                    ),
                  ],
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.of(ctx).pop(false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.of(ctx).pop(true), child: const Text('Add to Queue')),
          ],
        ),
      ),
    );
    if (ok == true && titleCtrl.text.trim().isNotEmpty) {
      await onCreate(titleCtrl.text.trim(), descCtrl.text.trim().isEmpty ? null : descCtrl.text.trim(), priority, role);
    }
    titleCtrl.dispose();
    descCtrl.dispose();
  }

  static int _prioWeight(String p) => switch (p.toLowerCase()) {
        'critical' => 4,
        'high' => 3,
        'normal' => 2,
        'low' => 1,
        _ => 0,
      };

  @override
  Widget build(BuildContext context) {
    final queueTasks = widget.tasks
        .where((t) => t.isRunning || t.isPending || t.isAwaitingApproval)
        .toList()
      ..sort((a, b) {
        final sa = a.isRunning ? 0 : (a.isAwaitingApproval ? 1 : 2);
        final sb = b.isRunning ? 0 : (b.isAwaitingApproval ? 1 : 2);
        if (sa != sb) return sa.compareTo(sb);
        final pw = _prioWeight(b.priority).compareTo(_prioWeight(a.priority));
        if (pw != 0) return pw;
        return a.createdAt.compareTo(b.createdAt);
      });

    final filteredTasks = widget.tasks.where((t) {
      if (_statusFilter == 'all') {
        return !t.isRunning && !t.isPending && !t.isAwaitingApproval;
      }
      if (_statusFilter == 'active') {
        return t.isRunning || t.isPending || t.isAwaitingApproval;
      }
      return t.status.toLowerCase() == _statusFilter;
    }).toList();

    final activity = widget.deviceActivity;
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        if (widget.pendingApprovals.isNotEmpty) ...[
          HudHeading(title: 'Waiting for your OK (${widget.pendingApprovals.length})'),
          const SizedBox(height: 10),
          ...widget.pendingApprovals.map(
            (appr) => ApprovalCard(
              approval: appr,
              isResolving: widget.isResolvingApproval,
              onResolve: (approved) => widget.onResolveApproval(appr, approved),
            ),
          ),
          const SizedBox(height: 14),
        ],
        if (widget.agentWorkers.isNotEmpty) ...[
          HudHeading(
            title: 'Agents',
            detail: activity == null
                ? null
                : 'You have been active for ${activity.continuousActiveMinutes.toStringAsFixed(0)} min (${activity.activeAppCategory})',
          ),
          const SizedBox(height: 10),
          HudGrid(minWidth: 230, children: [for (final worker in widget.agentWorkers) _buildAgentCard(worker)]),
          _groupGap,
        ],
        HudHeading(
          title: 'Task Queue (${queueTasks.length})',
          detail: 'Running and saved pending work persisted in the database so Jarvis never forgets it.',
          actions: [
            if (widget.onCreateTask != null)
              FilledButton.icon(
                onPressed: _openQueueTaskDialog,
                icon: const Icon(Icons.playlist_add_rounded, size: 17),
                label: const Text('Queue Task'),
              ),
            if (widget.onRefresh != null)
              HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Refresh queue', onTap: widget.onRefresh),
          ],
        ),
        const SizedBox(height: 10),
        if (queueTasks.isEmpty)
          const HudCard(
            child: Row(
              children: [
                Icon(Icons.playlist_add_check_rounded, color: HudColors.textDim, size: 18),
                SizedBox(width: 10),
                Expanded(
                  child: Text('No tasks waiting or running right now. Say "পরে করো" or press Queue Task to save one.', style: HudText.dim),
                ),
              ],
            ),
          )
        else
          ...queueTasks.map((t) => TaskCard(
                task: t,
                onPromotePriority: widget.onPromoteTask != null ? () => widget.onPromoteTask!(t) : null,
                onCancel: widget.onCancelTask != null ? () => widget.onCancelTask!(t) : null,
              )),
        _groupGap,
        if (widget.agentWorkers.isNotEmpty) ...[
          _buildActivity(),
          _groupGap,
        ],
        HudHeading(
          title: 'Task History (${filteredTasks.length})',
          actions: [
            if (widget.onRefresh != null)
              HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Refresh', onTap: widget.onRefresh),
          ],
        ),
        const SizedBox(height: 10),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final name in const ['all', 'active', 'completed', 'failed'])
              ChoiceChip(
                label: Text(_words(name)),
                selected: _statusFilter == name,
                onSelected: (_) => setState(() => _statusFilter = name),
              ),
          ],
        ),
        const SizedBox(height: 12),
        if (filteredTasks.isEmpty)
          HudEmpty(
            icon: Icons.task_alt_rounded,
            message: _statusFilter == 'all' ? 'The agents have no tasks.' : 'No $_statusFilter tasks.',
          )
        else
          ...filteredTasks.map((t) => TaskCard(
                task: t,
                onPromotePriority: widget.onPromoteTask != null ? () => widget.onPromoteTask!(t) : null,
                onCancel: widget.onCancelTask != null ? () => widget.onCancelTask!(t) : null,
              )),
      ],
    );
  }

  Widget _buildAgentCard(AgentWorkerItem worker) {
    final (state, color) = worker.isWorking
        ? ('Working', HudColors.teal)
        : worker.isWaitingApproval
            ? ('Needs your OK', HudColors.amber)
            : ('Free', HudColors.steel);
    final last = (worker.lastSummary ?? '').trim();
    return HudCard(
      onTap: () => _openAgentDialog(worker),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(child: Text(worker.label, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong)),
              const SizedBox(width: 6),
              HudBadge(state, color: color),
            ],
          ),
          const SizedBox(height: 6),
          Text(
            worker.isWorking
                ? (worker.currentTaskTitle ?? 'Working on a task')
                : last.isEmpty
                    ? 'Nothing done yet'
                    : last,
            maxLines: 1,
            overflow: TextOverflow.ellipsis,
            style: HudText.body,
          ),
          const SizedBox(height: 2),
          Text('${worker.queuedCount} waiting, ${worker.completedCount} done', style: HudText.dim),
        ],
      ),
    );
  }

  Widget _buildActivity() {
    final traces = widget.agentTraces.where((t) {
      if (_traceRoleFilter != 'all' && t.agentRole != _traceRoleFilter && t.targetRole != _traceRoleFilter) {
        return false;
      }
      if (_traceKindFilter == 'thoughts') return t.kind == 'thought';
      if (_traceKindFilter == 'tools') return t.kind == 'tool_call' || t.kind == 'tool_result';
      if (_traceKindFilter == 'talk') return t.kind == 'handoff' || t.kind == 'reply';
      return true;
    }).take(25).toList();

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        const HudHeading(title: 'What the agents are doing', detail: 'Newest first. Press an agent above to see only its own work.'),
        const SizedBox(height: 10),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          crossAxisAlignment: WrapCrossAlignment.center,
          children: [
            for (final (kind, label) in const [
              ('all', 'All'),
              ('thoughts', 'Thoughts'),
              ('tools', 'Tools'),
              ('talk', 'Messages'),
            ])
              ChoiceChip(
                label: Text(label),
                selected: _traceKindFilter == kind,
                onSelected: (_) => setState(() => _traceKindFilter = kind),
              ),
            DropdownButton<String>(
              value: _traceRoleFilter,
              underline: const SizedBox.shrink(),
              borderRadius: HudRadius.medium,
              dropdownColor: HudColors.raised,
              style: Theme.of(context).textTheme.bodyMedium?.merge(HudText.strong),
              items: [
                const DropdownMenuItem(value: 'all', child: Text('Every agent')),
                for (final worker in widget.agentWorkers) DropdownMenuItem(value: worker.role, child: Text(worker.label)),
              ],
              onChanged: (role) => setState(() => _traceRoleFilter = role ?? 'all'),
            ),
          ],
        ),
        const SizedBox(height: 10),
        HudCard(
          child: SizedBox(
            width: double.infinity,
            child: traces.isEmpty
                ? const Text('Nothing has happened here yet.', style: HudText.dim)
                : ConstrainedBox(
                    constraints: const BoxConstraints(maxHeight: 260),
                    child: ListView.builder(
                      shrinkWrap: true,
                      itemCount: traces.length,
                      itemBuilder: (_, i) => _TraceRow(trace: traces[i], agent: _agentName(traces[i].agentRole)),
                    ),
                  ),
          ),
        ),
      ],
    );
  }
}

class _TraceRow extends StatelessWidget {
  final AgentTraceItem trace;
  final String agent;

  const _TraceRow({required this.trace, required this.agent});

  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (trace.kind) {
      'thought' => ('Thought', HudColors.steel),
      'tool_call' => ('Tool', HudColors.teal),
      'tool_result' => ('Result', HudColors.green),
      'handoff' => ('Message', HudColors.sky),
      'reply' => ('Reply', HudColors.sky),
      'error' => ('Error', HudColors.red),
      _ => ('Status', HudColors.steel),
    };
    final time = trace.ts.toLocal();
    final clock = [time.hour, time.minute, time.second].map((n) => n.toString().padLeft(2, '0')).join(':');

    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          SizedBox(width: 76, child: Align(alignment: Alignment.centerLeft, child: HudBadge(label, color: color))),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text('$agent: ${trace.title}', style: HudText.strong),
                if (trace.detail.trim().isNotEmpty)
                  Text(trace.detail, style: HudText.dim, maxLines: 3, overflow: TextOverflow.ellipsis),
              ],
            ),
          ),
          const SizedBox(width: 8),
          Text(clock, style: HudText.number(color: HudColors.textDim)),
        ],
      ),
    );
  }
}

class MemoryKnowledgeView extends StatefulWidget {
  final List<MemoryEntryItem> memories;
  final Future<void> Function() onRefreshMemories;

  const MemoryKnowledgeView({
    super.key,
    required this.memories,
    required this.onRefreshMemories,
  });

  @override
  State<MemoryKnowledgeView> createState() => _MemoryKnowledgeViewState();
}

class _MemoryTierMeta {
  final String key;
  final String title;
  final String shortLabel;
  final String meaning;

  const _MemoryTierMeta({
    required this.key,
    required this.title,
    required this.shortLabel,
    required this.meaning,
  });
}

const List<_MemoryTierMeta> _kMemoryTiers = [
  _MemoryTierMeta(
    key: 'long_term',
    title: 'Long-term memory',
    shortLabel: 'Long-term',
    meaning: 'Facts, wishes and rules that stay',
  ),
  _MemoryTierMeta(
    key: 'short_term',
    title: 'Short-term memory',
    shortLabel: 'Short-term',
    meaning: 'Things that matter for a few days',
  ),
  _MemoryTierMeta(
    key: 'working',
    title: 'Working memory',
    shortLabel: 'Working',
    meaning: 'What you are busy with now',
  ),
  _MemoryTierMeta(
    key: 'archival',
    title: 'Archive',
    shortLabel: 'Archived',
    meaning: 'Old notes, used only when you ask for them',
  ),
];

class _MemoryKnowledgeViewState extends State<MemoryKnowledgeView> {
  final TextEditingController _contentController = TextEditingController();
  final TextEditingController _searchController = TextEditingController();
  final Map<String, TextEditingController> _tierControllers = {};
  final Map<String, String> _savedDocs = {};
  final Map<String, bool> _dirty = {};
  final Map<String, bool> _savingTier = {};
  bool _suppressControllerEvents = false;

  String _activeTabFilter = 'all'; // all, long_term, short_term, working, archival, events
  String _searchQuery = '';
  bool _showComposer = false;
  bool _isSaving = false;
  bool _isConsolidating = false;
  bool _isLoadingDocs = false;
  List<MemoryEventItem> _events = [];

  static String _memoryFingerprint(List<MemoryEntryItem> items) =>
      items.map((m) => '${m.id}:${m.tier}:${m.archived}:${m.content.hashCode}').join('|');

  static Map<String, String> _compileDocsFromMemories(List<MemoryEntryItem> items) {
    final grouped = <String, List<String>>{
      for (final meta in _kMemoryTiers) meta.key: <String>[],
    };
    final seen = <String, Set<String>>{
      for (final meta in _kMemoryTiers) meta.key: <String>{},
    };
    for (final m in items) {
      final key = (m.archived || m.tier == 'archival')
          ? 'archival'
          : (grouped.containsKey(m.tier) ? m.tier : 'long_term');
      final line = m.content.replaceAll(RegExp(r'\s+'), ' ').trim();
      if (line.isEmpty) continue;
      final sig = line.toLowerCase();
      if (seen[key]!.add(sig)) {
        grouped[key]!.add(line);
      }
    }
    return {
      for (final entry in grouped.entries) entry.key: entry.value.join('\n'),
    };
  }

  static int _countLines(String text) {
    if (text.trim().isEmpty) return 0;
    return text.split('\n').where((l) => l.trim().isNotEmpty).length;
  }

  static String _filterLines(String text, String query) {
    final q = query.trim().toLowerCase();
    if (q.isEmpty) return text;
    return text
        .split('\n')
        .where((line) => line.toLowerCase().contains(q))
        .join('\n');
  }

  @override
  void initState() {
    super.initState();
    final initialDocs = _compileDocsFromMemories(widget.memories);
    for (final meta in _kMemoryTiers) {
      final key = meta.key;
      final text = initialDocs[key] ?? '';
      _savedDocs[key] = text;
      _dirty[key] = false;
      _savingTier[key] = false;
      final ctrl = TextEditingController(text: text);
      ctrl.addListener(() => _onTierTextChanged(key));
      _tierControllers[key] = ctrl;
    }
    _searchController.addListener(() {
      final next = _searchController.text;
      if (next != _searchQuery && mounted) {
        setState(() => _searchQuery = next);
      }
    });
    _loadTierDocuments();
    _loadTelemetry();
  }

  @override
  void didUpdateWidget(covariant MemoryKnowledgeView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_memoryFingerprint(oldWidget.memories) != _memoryFingerprint(widget.memories)) {
      _applyIncomingDocs(_compileDocsFromMemories(widget.memories));
      _loadTelemetry();
    }
  }

  void _onTierTextChanged(String key) {
    if (_suppressControllerEvents || _searchQuery.trim().isNotEmpty) return;
    final current = _tierControllers[key]?.text ?? '';
    final orig = _savedDocs[key] ?? '';
    final isDirty = current.trim() != orig.trim();
    if (isDirty != (_dirty[key] ?? false) && mounted) {
      setState(() => _dirty[key] = isDirty);
    }
  }

  void _applyIncomingDocs(Map<String, String> docs) {
    _suppressControllerEvents = true;
    try {
      for (final meta in _kMemoryTiers) {
        final key = meta.key;
        final incoming = docs[key] ?? '';
        _savedDocs[key] = incoming;
        if (!(_dirty[key] ?? false)) {
          final ctrl = _tierControllers[key];
          if (ctrl != null && ctrl.text != incoming) {
            ctrl.text = incoming;
          }
        }
      }
    } finally {
      _suppressControllerEvents = false;
    }
    if (mounted) setState(() {});
  }

  Future<void> _loadTierDocuments() async {
    if (mounted) setState(() => _isLoadingDocs = true);
    final docs = await apiService.getMemoryTierDocuments();
    if (!mounted) return;
    if (docs != null) {
      _applyIncomingDocs(docs);
    }
    setState(() => _isLoadingDocs = false);
  }

  Future<void> _loadTelemetry() async {
    final events = await apiService.getMemoryEvents(limit: 30);
    if (!mounted) return;
    setState(() {
      _events = events;
    });
  }

  @override
  void dispose() {
    _contentController.dispose();
    _searchController.dispose();
    for (final ctrl in _tierControllers.values) {
      ctrl.dispose();
    }
    super.dispose();
  }

  Future<void> _saveQuickMemory() async {
    final text = _contentController.text.trim();
    if (text.isEmpty) return;
    setState(() => _isSaving = true);
    final created = await apiService.storeMemory(content: text);
    if (!mounted) return;
    setState(() => _isSaving = false);

    if (created != null) {
      _contentController.clear();
      setState(() => _showComposer = false);
      await widget.onRefreshMemories();
      await _loadTierDocuments();
      await _loadTelemetry();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Added to ${_tierLabel(created.tier, created.archived)}.'),
        ),
      );
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('This could not be saved. Are the services running?'),
          backgroundColor: HudColors.redDeep,
        ),
      );
    }
  }

  Future<void> _saveTierDocument(String tierKey, String text, {String? customSuccessMessage}) async {
    final messenger = ScaffoldMessenger.of(context);
    setState(() => _savingTier[tierKey] = true);
    final ok = await apiService.saveMemoryTierDocument(tierKey, text);
    if (!mounted) return;
    setState(() => _savingTier[tierKey] = false);

    if (ok) {
      final normalized = text
          .split('\n')
          .map((l) => l.trim().replaceFirst(RegExp(r'^[-•*]\s+'), '').trim())
          .where((l) => l.isNotEmpty)
          .toSet()
          .join('\n');
      _suppressControllerEvents = true;
      try {
        _savedDocs[tierKey] = normalized;
        _tierControllers[tierKey]?.text = normalized;
        _dirty[tierKey] = false;
      } finally {
        _suppressControllerEvents = false;
      }
      setState(() {});
      await widget.onRefreshMemories();
      await _loadTelemetry();
      if (!mounted) return;
      messenger.showSnackBar(
        SnackBar(
          content: Text(
            customSuccessMessage ?? 'Saved ${_tierLabel(tierKey, tierKey == 'archival')} (${_countLines(normalized)} lines).',
          ),
          duration: const Duration(seconds: 2),
        ),
      );
    } else {
      messenger.showSnackBar(
        const SnackBar(
          content: Text('This could not be saved. Are the services running?'),
          backgroundColor: HudColors.redDeep,
        ),
      );
    }
  }

  Future<void> _confirmAndClearTier(_MemoryTierMeta meta) async {
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete everything in ${meta.title.toLowerCase()}?', style: const TextStyle(color: HudColors.text, fontSize: 16)),
        content: Text(
          'All ${_countLines(_savedDocs[meta.key] ?? '')} lines are deleted for good. The other boxes stay as they are.',
          style: const TextStyle(color: HudColors.steel, fontSize: 13),
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.of(ctx).pop(false),
            child: const Text('Cancel'),
          ),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: HudColors.redDeep, foregroundColor: HudColors.text),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Delete all'),
          ),
        ],
      ),
    );
    if (confirmed == true && mounted) {
      await _saveTierDocument(meta.key, '', customSuccessMessage: '${meta.title} is empty now.');
    }
  }

  Future<void> _shrinkArchive() async {
    final messenger = ScaffoldMessenger.of(context);
    void say(String text, {bool failed = false}) => messenger.showSnackBar(
          SnackBar(content: Text(text), backgroundColor: failed ? HudColors.redDeep : HudColors.tealDeep),
        );
    final found = await apiService.cleanMemoryArchive(confirmed: false);
    if (!mounted) return;
    if (found == null) return say('The archive could not be checked. Are the services running?', failed: true);
    if (found.removable == 0) return say('Nothing useless is in the archive.');
    final confirmed = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Shrink the archive?'),
        content: Text(
          '${found.removable} old session notes and copies are deleted for good. This cannot be undone.\n'
          '${found.kept} archived facts, preferences, rules and recent events stay.',
          style: const TextStyle(color: HudColors.steel, fontSize: 13),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(ctx).pop(false), child: const Text('Cancel')),
          FilledButton(
            style: FilledButton.styleFrom(backgroundColor: HudColors.redDeep, foregroundColor: HudColors.text),
            onPressed: () => Navigator.of(ctx).pop(true),
            child: const Text('Delete old notes'),
          ),
        ],
      ),
    );
    if (confirmed != true || !mounted) return;
    final done = await apiService.cleanMemoryArchive(confirmed: true);
    if (!mounted) return;
    say(done == null ? 'The archive could not be changed.' : '${done.removed} old notes deleted.', failed: done == null);
    await widget.onRefreshMemories();
    await _loadTierDocuments();
  }

  Future<void> _runConsolidation() async {
    setState(() => _isConsolidating = true);
    final res = await apiService.organizeMemories();
    if (!mounted) return;
    setState(() => _isConsolidating = false);
    await widget.onRefreshMemories();
    await _loadTierDocuments();
    await _loadTelemetry();
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(res?['message']?.toString() ?? 'The memory could not be tidied. Are the services running?'),
        backgroundColor: res?['ok'] == true ? HudColors.tealDeep : HudColors.raised,
      ),
    );
  }

  String _tierLabel(String tier, bool archived) {
    if (archived || tier == 'archival') return 'the archive';
    switch (tier) {
      case 'working':
        return 'the working memory';
      case 'short_term':
        return 'the short-term memory';
      case 'long_term':
      default:
        return 'the long-term memory';
    }
  }

  @override
  Widget build(BuildContext context) {
    final counts = <String, int>{
      for (final meta in _kMemoryTiers) meta.key: _countLines(_savedDocs[meta.key] ?? ''),
    };
    final totalCount = counts.values.fold<int>(0, (a, b) => a + b);
    final isFiltered = _searchQuery.trim().isNotEmpty;
    final visibleTiers = _kMemoryTiers
        .where((m) => _activeTabFilter == 'all' || _activeTabFilter == m.key)
        .toList();

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        Row(
          children: [
            Expanded(
              child: TextField(
                controller: _searchController,
                style: HudText.body,
                decoration: InputDecoration(
                  hintText: 'Search memories...',
                  prefixIcon: const Icon(Icons.search_rounded, size: 18),
                  suffixIcon: isFiltered
                      ? IconButton(
                          tooltip: 'Clear search',
                          icon: const Icon(Icons.close_rounded, size: 18),
                          onPressed: _searchController.clear,
                        )
                      : null,
                ),
              ),
            ),
            const SizedBox(width: 8),
            IconButton(
              tooltip: 'Refresh Memories',
              onPressed: () async {
                await widget.onRefreshMemories();
                await _loadTierDocuments();
                await _loadTelemetry();
              },
              icon: _isLoadingDocs
                  ? const SizedBox.square(dimension: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.refresh_rounded, size: 20),
            ),
            IconButton(
              tooltip: 'Tidy up: merge copies, archive old notes',
              onPressed: _isConsolidating ? null : _runConsolidation,
              icon: _isConsolidating
                  ? const SizedBox.square(dimension: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.auto_fix_high_rounded, size: 20),
            ),
            const SizedBox(width: 4),
            if (MediaQuery.sizeOf(context).width < 750)
              IconButton.filled(
                tooltip: _showComposer ? 'Close' : 'Add memory',
                onPressed: () => setState(() => _showComposer = !_showComposer),
                icon: Icon(_showComposer ? Icons.close_rounded : Icons.add_rounded, color: HudColors.background),
              )
            else
              FilledButton.icon(
                onPressed: () => setState(() => _showComposer = !_showComposer),
                icon: Icon(_showComposer ? Icons.close_rounded : Icons.add_rounded, size: 18),
                label: Text(_showComposer ? 'Close' : 'Add memory'),
              ),
          ],
        ),
        const SizedBox(height: 12),
        Wrap(
          spacing: 8,
          runSpacing: 8,
          children: [
            for (final (key, label) in [
              ('all', 'All ($totalCount)'),
              for (final meta in _kMemoryTiers) (meta.key, '${meta.shortLabel} (${counts[meta.key] ?? 0})'),
              ('events', 'What was learned (${_events.length})'),
            ])
              ChoiceChip(
                label: Text(label),
                selected: _activeTabFilter == key,
                onSelected: (_) {
                  setState(() => _activeTabFilter = key);
                  if (key == 'events') _loadTelemetry();
                },
              ),
          ],
        ),
        if (_showComposer) ...[
          const SizedBox(height: 14),
          HudCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                TextField(
                  controller: _contentController,
                  autofocus: true,
                  style: HudText.body,
                  maxLines: 2,
                  decoration: const InputDecoration(hintText: 'What should be remembered?'),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    const Expanded(
                      child: Text('One thing at a time. It is sorted into the right box for you.', style: HudText.dim),
                    ),
                    const SizedBox(width: 12),
                    FilledButton(
                      onPressed: _isSaving ? null : _saveQuickMemory,
                      child: Text(_isSaving ? 'Saving...' : 'Save'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],
        const SizedBox(height: 16),
        if (_activeTabFilter == 'events') ...[
          if (_events.isEmpty)
            const HudEmpty(icon: Icons.psychology_outlined, message: 'Nothing was learned yet.')
          else
            for (final event in _events)
              HudCard(
                margin: const EdgeInsets.only(bottom: 8),
                child: SizedBox(width: double.infinity, child: Text(event.detail, style: HudText.body)),
              ),
        ] else ...[
          if (isFiltered)
            const Padding(
              padding: EdgeInsets.only(bottom: 12),
              child: Text('Only matching lines are shown. Clear the search to edit them.', style: HudText.dim),
            ),
          for (final meta in visibleTiers)
            _TierDocumentBox(
              meta: meta,
              controller: _tierControllers[meta.key]!,
              filteredText: isFiltered ? _filterLines(_tierControllers[meta.key]!.text, _searchQuery) : null,
              totalLines: counts[meta.key] ?? 0,
              dirty: !isFiltered && (_dirty[meta.key] ?? false),
              saving: _savingTier[meta.key] ?? false,
              expandedSingle: _activeTabFilter != 'all',
              onSave: () => _saveTierDocument(meta.key, _tierControllers[meta.key]!.text),
              onReset: () {
                final orig = _savedDocs[meta.key] ?? '';
                _suppressControllerEvents = true;
                try {
                  _tierControllers[meta.key]?.text = orig;
                  _dirty[meta.key] = false;
                } finally {
                  _suppressControllerEvents = false;
                }
                setState(() {});
              },
              onClear: () => _confirmAndClearTier(meta),
              onShrink: meta.key == 'archival' ? _shrinkArchive : null,
            ),
        ],
      ],
    );
  }
}

class _TierDocumentBox extends StatelessWidget {
  final _MemoryTierMeta meta;
  final TextEditingController controller;
  final String? filteredText;
  final int totalLines;
  final bool dirty;
  final bool saving;
  final bool expandedSingle;
  final VoidCallback onSave;
  final VoidCallback onReset;
  final VoidCallback onClear;

  /// Removes only what is of no use. Null where that does not apply.
  final VoidCallback? onShrink;

  const _TierDocumentBox({
    required this.meta,
    required this.controller,
    required this.filteredText,
    required this.totalLines,
    required this.dirty,
    required this.saving,
    required this.expandedSingle,
    required this.onSave,
    required this.onReset,
    required this.onClear,
    this.onShrink,
  });

  @override
  Widget build(BuildContext context) {
    final isFiltered = filteredText != null;
    final matchCount = isFiltered
        ? filteredText!.split('\n').where((l) => l.trim().isNotEmpty).length
        : totalLines;
    final countText = isFiltered ? '$matchCount of $totalLines match' : '$totalLines ${totalLines == 1 ? 'line' : 'lines'}';

    return HudCard(
      margin: const EdgeInsets.only(bottom: 14),
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 16),
      border: dirty ? HudColors.amber.withValues(alpha: 0.6) : null,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          HudHeading(
            title: meta.title,
            detail: '${meta.meaning}. $countText',
            actions: [
              if (dirty) ...[
                TextButton(onPressed: saving ? null : onReset, child: const Text('Reset')),
                const SizedBox(width: 4),
                FilledButton(
                  onPressed: isFiltered || saving ? null : onSave,
                  child: Text(saving ? 'Saving...' : 'Save'),
                ),
              ],
              PopupMenuButton<VoidCallback>(
                tooltip: 'More for ${meta.title.toLowerCase()}',
                icon: const Icon(Icons.more_vert_rounded, size: 20, color: HudColors.textDim),
                enabled: !isFiltered && !saving && totalLines > 0,
                onSelected: (action) => action(),
                itemBuilder: (_) => [
                  if (onShrink != null)
                    PopupMenuItem(value: onShrink, enabled: !dirty, child: const Text('Delete old notes and copies')),
                  PopupMenuItem(
                    value: onClear,
                    child: const Text('Delete everything here', style: TextStyle(color: HudColors.red)),
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 10),
          if (isFiltered)
            TextFormField(
              key: ValueKey('filtered_${meta.key}_${filteredText.hashCode}'),
              initialValue: filteredText!.isEmpty ? '' : filteredText,
              readOnly: true,
              minLines: 2,
              maxLines: expandedSingle ? 20 : 8,
              style: const TextStyle(color: HudColors.steel, fontSize: 13, height: 1.5),
              decoration: const InputDecoration(hintText: 'No line matches.'),
            )
          else
            TextField(
              controller: controller,
              minLines: expandedSingle ? 12 : 3,
              maxLines: expandedSingle ? 28 : 14,
              style: const TextStyle(color: HudColors.text, fontSize: 13, height: 1.5),
              decoration: const InputDecoration(hintText: 'Empty. Write one thing per line.'),
            ),
        ],
      ),
    );
  }
}

class SystemIntegrationView extends StatelessWidget {
  final Map<String, dynamic>? clusterHealth;
  final List<Map<String, dynamic>> pairedDevices;
  final List<Map<String, dynamic>> auditLogs;
  final double? cpuPercent;
  final double? ramPercent;
  final double? ramTotalGb;
  final int? batteryPercent;
  final VoidCallback onRefreshCluster;
  final VoidCallback onOpenSync;
  final ValueChanged<String> onDispatchCommand;

  const SystemIntegrationView({
    super.key,
    required this.clusterHealth,
    required this.pairedDevices,
    required this.auditLogs,
    this.cpuPercent,
    this.ramPercent,
    this.ramTotalGb,
    this.batteryPercent,
    required this.onRefreshCluster,
    required this.onOpenSync,
    required this.onDispatchCommand,
  });

  @override
  Widget build(BuildContext context) {
    final services = (clusterHealth?['services'] as Map<String, dynamic>?) ?? {};

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        HudHeading(
          title: 'This PC',
          actions: [
            TextButton.icon(
              onPressed: () => onDispatchCommand('show system telemetry'),
              icon: const Icon(Icons.speed_rounded, size: 18),
              label: const Text('Measure now'),
            ),
          ],
        ),
        const SizedBox(height: 10),
        HudCard(
          child: SizedBox(
            width: double.infinity,
            child: HudStats([
              ('CPU', cpuPercent == null ? '–' : '${cpuPercent!.toStringAsFixed(1)}%'),
              (
                ramTotalGb == null ? 'Memory' : 'Memory of ${ramTotalGb!.toStringAsFixed(1)} GB',
                ramPercent == null ? '–' : '${ramPercent!.toStringAsFixed(1)}%',
              ),
              ('Battery', batteryPercent == null ? '–' : '$batteryPercent%'),
            ]),
          ),
        ),
        _groupGap,
        HudHeading(
          title: 'Services',
          detail: 'The parts that run in the background',
          actions: [HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Check again', onTap: onRefreshCluster)],
        ),
        const SizedBox(height: 10),
        HudGrid(
          minWidth: 210,
          children: [
            _ServiceCard(
              name: 'gateway',
              status: clusterHealth != null ? 'online' : 'offline',
              latencyMs: apiService.lastLatencyMs.toDouble(),
            ),
            for (final MapEntry(key: name, value: info) in services.entries)
              _ServiceCard(
                name: name,
                status: (info as Map<String, dynamic>)['status'] as String? ?? 'unknown',
                latencyMs: (info['latency_ms'] as num?)?.toDouble() ?? 0,
              ),
          ],
        ),
        _groupGap,
        HudHeading(
          title: 'Paired devices',
          actions: [
            TextButton.icon(
              onPressed: onOpenSync,
              icon: const Icon(Icons.phonelink_rounded, size: 18),
              label: const Text('Pair a device'),
            ),
          ],
        ),
        const SizedBox(height: 10),
        if (pairedDevices.isEmpty)
          const HudEmpty(icon: Icons.phonelink_rounded, message: 'No phone is paired yet.')
        else
          for (final device in pairedDevices)
            HudCard(
              margin: const EdgeInsets.only(bottom: 8),
              child: Row(
                children: [
                  Icon(
                    device['device_type'] == 'android' ? Icons.smartphone_rounded : Icons.computer_rounded,
                    size: 20,
                    color: HudColors.steel,
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Text('${device['device_name'] ?? device['device_id'] ?? 'Device'}', style: HudText.strong),
                  ),
                  const HudBadge('Paired', color: HudColors.green),
                ],
              ),
            ),
        _groupGap,
        const HudHeading(title: 'Security log', detail: 'The last 10 things that were allowed or refused'),
        const SizedBox(height: 10),
        if (auditLogs.isEmpty)
          const HudEmpty(icon: Icons.verified_user_outlined, message: 'Nothing in the log yet.')
        else
          HudCard(
            padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 6),
            child: Column(
              children: [
                for (final log in auditLogs.take(10))
                  Padding(
                    padding: const EdgeInsets.symmetric(vertical: 7),
                    child: Row(
                      children: [
                        SizedBox(width: 96, child: Align(alignment: Alignment.centerLeft, child: _logBadge('${log['status'] ?? ''}'))),
                        Expanded(
                          child: Text(
                            _words('${log['action'] ?? ''}'.toLowerCase()),
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: HudText.body,
                          ),
                        ),
                        const SizedBox(width: 8),
                        Flexible(
                          child: Text('${log['actor'] ?? ''}', maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.dim),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
      ],
    );
  }

  /// Only a real success is green; a word this page does not know stays grey.
  static HudBadge _logBadge(String status) => switch (status.toUpperCase()) {
        'SUCCESS' => const HudBadge('Done', color: HudColors.green),
        'REJECTED' || 'DENIED' => const HudBadge('Refused', color: HudColors.amber),
        'FAILED' || 'ERROR' => const HudBadge('Failed', color: HudColors.red),
        _ => HudBadge(status.isEmpty ? 'Note' : _words(status.toLowerCase())),
      };
}

class MarketToolsView extends StatelessWidget {
  final ValueChanged<String> onDispatchCommand;
  final VoidCallback onOpenResearchModal;
  final VoidCallback onOpenReminderModal;

  const MarketToolsView({
    super.key,
    required this.onDispatchCommand,
    required this.onOpenResearchModal,
    required this.onOpenReminderModal,
  });

  @override
  Widget build(BuildContext context) {
    final tools = <(IconData, String, String, VoidCallback)>[
      (
        Icons.cleaning_services_outlined,
        'Tidy up Downloads',
        'Sorts the files into folders by kind',
        () => onDispatchCommand('Organize my Downloads folder'),
      ),
      (
        Icons.preview_outlined,
        'Preview the tidy-up',
        'Shows it without moving anything',
        () => onDispatchCommand('Preview organizing Downloads'),
      ),
      (
        Icons.picture_as_pdf_outlined,
        'Find PDFs',
        'Lists every PDF in Downloads',
        () => onDispatchCommand('Find all PDF files in Downloads'),
      ),
      (
        Icons.monitor_heart_outlined,
        'Check the PC',
        'CPU, memory and battery',
        () => onDispatchCommand('Show system telemetry'),
      ),
      (Icons.public_rounded, 'Research on the web', 'Reads pages and sums them up', onOpenResearchModal),
      (Icons.alarm_add_rounded, 'New reminder', 'Rings once or again and again', onOpenReminderModal),
      (Icons.terminal_rounded, 'Open Terminal', 'Starts Windows Terminal', () => onDispatchCommand('Launch terminal')),
      (Icons.edit_note_rounded, 'Open Notepad', 'Starts Notepad', () => onDispatchCommand('Launch notepad')),
    ];

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        const Text('One press and it is done. You can also just ask for these in the chat.', style: HudText.dim),
        const SizedBox(height: 14),
        HudGrid(
          minWidth: 280,
          children: [
            for (final (icon, title, detail, onTap) in tools)
              HudCard(
                onTap: onTap,
                child: Row(
                  children: [
                    Icon(icon, size: 24, color: HudColors.teal),
                    const SizedBox(width: 14),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(title, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong),
                          const SizedBox(height: 2),
                          Text(detail, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.dim),
                        ],
                      ),
                    ),
                  ],
                ),
              ),
          ],
        ),
      ],
    );
  }
}

class SettingsView extends StatefulWidget {
  final bool isQuietMode;
  final bool isSleepMode;
  final VoidCallback onToggleQuiet;
  final VoidCallback onToggleSleep;
  final VoidCallback onRefreshAll;
  final CharacterProfileItem? characterProfile;
  final Future<void> Function(Map<String, dynamic> patch)? onUpdateCharacter;
  final FileIndexStatsItem? initialIndexStats;

  const SettingsView({
    super.key,
    required this.isQuietMode,
    required this.isSleepMode,
    required this.onToggleQuiet,
    required this.onToggleSleep,
    required this.onRefreshAll,
    this.characterProfile,
    this.onUpdateCharacter,
    this.initialIndexStats,
  });

  @override
  State<SettingsView> createState() => _SettingsViewState();
}

class _SettingsViewState extends State<SettingsView> {
  late TextEditingController _gatewayController;
  late TextEditingController _charNameController;
  late TextEditingController _includePathController;
  late TextEditingController _excludePathController;
  String? _statusMsg;
  bool _testing = false;
  FileIndexStatsItem? _indexStats;
  bool _updatingIndex = false;

  @override
  void initState() {
    super.initState();
    _gatewayController = TextEditingController(text: apiService.gatewayBaseUrl);
    _charNameController = TextEditingController(text: widget.characterProfile?.name ?? 'Jarvis');
    _includePathController = TextEditingController();
    _excludePathController = TextEditingController();
    _indexStats = widget.initialIndexStats;
    if (_indexStats == null) {
      _loadIndexStats();
    }
  }

  Future<void> _loadIndexStats() async {
    final stats = await apiService.getFileIndexStats();
    if (!mounted || stats == null) return;
    setState(() => _indexStats = stats);
  }

  Future<void> _patchIndexConfig(Map<String, dynamic> patch) async {
    setState(() => _updatingIndex = true);
    final updated = await apiService.updateFileIndexConfig(patch);
    if (!mounted) return;
    setState(() {
      _updatingIndex = false;
      if (updated != null) _indexStats = updated;
    });
  }

  @override
  void didUpdateWidget(covariant SettingsView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.characterProfile != null &&
        widget.characterProfile!.name != oldWidget.characterProfile?.name &&
        _charNameController.text != widget.characterProfile!.name) {
      _charNameController.text = widget.characterProfile!.name;
    }
  }

  @override
  void dispose() {
    _gatewayController.dispose();
    _charNameController.dispose();
    _includePathController.dispose();
    _excludePathController.dispose();
    super.dispose();
  }

  Future<void> _saveAndTest() async {
    setState(() {
      _testing = true;
      _statusMsg = null;
    });
    apiService.setGatewayUrl(_gatewayController.text);
    final ok = await apiService.checkHealth();
    if (!mounted) return;
    setState(() {
      _testing = false;
      _statusMsg = ok
          ? 'Connected to ${apiService.gatewayBaseUrl} (${apiService.lastLatencyMs} ms)'
          : 'No answer from ${apiService.gatewayBaseUrl}';
    });
    if (ok) widget.onRefreshAll();
  }

  @override
  Widget build(BuildContext context) {
    final character = widget.characterProfile;
    final onUpdate = widget.onUpdateCharacter;
    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        // Long lines of settings are hard to read, so the page keeps one comfortable width.
        Center(
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 800),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (character != null && onUpdate != null) _buildCharacterCard(character, onUpdate),
                HudCard(
                  margin: const EdgeInsets.only(bottom: 14),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const HudHeading(title: 'Sound and movement'),
                      _SettingSwitch(
                        title: 'Quiet',
                        detail: 'No sounds and less movement',
                        value: widget.isQuietMode,
                        onChanged: (_) => widget.onToggleQuiet(),
                      ),
                      _SettingSwitch(
                        title: 'Sleep',
                        detail: 'Does not speak first and stands still until you write or talk to it',
                        value: widget.isSleepMode,
                        onChanged: (_) => widget.onToggleSleep(),
                      ),
                    ],
                  ),
                ),
                _buildFilesCard(),
                _buildConnectionCard(),
              ],
            ),
          ),
        ),
      ],
    );
  }

  Widget _buildCharacterCard(CharacterProfileItem character, Future<void> Function(Map<String, dynamic>) onUpdate) {
    final name = character.name;
    return HudCard(
      margin: const EdgeInsets.only(bottom: 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          HudHeading(
            title: 'Your assistant',
            detail: '${character.interactionCount} chats so far, ${(character.bondLevel * 100).round()}% bond'
                '${character.adaptedTraits.isEmpty ? '' : '. Learned from you: ${character.adaptedTraits.join(', ')}'}',
          ),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _charNameController,
                  style: HudText.body,
                  decoration: const InputDecoration(labelText: 'Name'),
                ),
              ),
              const SizedBox(width: 10),
              OutlinedButton(
                onPressed: () {
                  final newName = _charNameController.text.trim();
                  if (newName.isNotEmpty) onUpdate({'name': newName});
                },
                child: const Text('Save name'),
              ),
            ],
          ),
          const SizedBox(height: 6),
          _SettingSwitch(
            title: '$name may speak first',
            detail: 'Tells you when a task is done or a break is due. Never while Quiet is on',
            value: character.proactiveEnabled,
            onChanged: (v) => onUpdate({'proactive_enabled': v}),
          ),
          _SettingSwitch(
            title: 'Awareness',
            detail: 'Keeps track of the app you use and for how long, the battery and the CPU on this PC',
            value: character.awarenessEnabled,
            onChanged: (v) => onUpdate({'awareness_enabled': v}),
          ),
          _SettingSwitch(
            title: 'Camera pictures',
            detail: 'Lets $name take a picture to see how you are. Off unless you turn it on',
            value: character.cameraAwarenessEnabled,
            onChanged: (v) => onUpdate({'camera_awareness_enabled': v}),
          ),
          _SettingSwitch(
            title: '$name may turn on screen sharing',
            detail: 'Only when it helps. The Screen switch lights up and hidden apps stay hidden',
            value: character.screenAutoEnabled,
            onChanged: (v) => onUpdate({'screen_auto_enabled': v}),
          ),
          _SettingSwitch(
            title: 'Ask before every chat message',
            detail: 'Off: asks once per chat app in a voice conversation. Deleting, paying and submitting forms always ask',
            value: character.confirmEveryMessage,
            onChanged: (v) => onUpdate({'confirm_every_message': v}),
          ),
        ],
      ),
    );
  }

  Widget _buildConnectionCard() {
    final message = _statusMsg;
    return HudCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          const HudHeading(title: 'Connection', detail: 'Address of the PC that runs the services'),
          const SizedBox(height: 12),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _gatewayController,
                  style: HudText.body,
                  decoration: const InputDecoration(hintText: 'http://127.0.0.1:8000'),
                ),
              ),
              const SizedBox(width: 10),
              OutlinedButton(
                onPressed: _testing ? null : _saveAndTest,
                child: Text(_testing ? 'Testing...' : 'Save and test'),
              ),
            ],
          ),
          if (message != null) ...[
            const SizedBox(height: 8),
            Text(
              message,
              style: HudText.body.copyWith(color: message.startsWith('Connected') ? HudColors.green : HudColors.red),
            ),
          ],
        ],
      ),
    );
  }

  Widget _buildFilesCard() {
    final stats = _indexStats ?? const FileIndexStatsItem();
    return HudCard(
      margin: const EdgeInsets.only(bottom: 14),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          HudHeading(
            title: 'File search',
            detail: 'Which files can be found by asking for them',
            actions: [
              HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Refresh', onTap: _updatingIndex ? null : _loadIndexStats),
              const SizedBox(width: 4),
              TextButton(
                onPressed: _updatingIndex ? null : () => _patchIndexConfig({'trigger_rescan': true}),
                child: Text(stats.rescanRequested ? 'Scan is waiting' : 'Scan again'),
              ),
            ],
          ),
          const SizedBox(height: 12),
          HudStats([
            ('Files', '${stats.totalFiles}'),
            ('Pieces of text', '${stats.totalChunks}'),
            ('Ready for search by meaning', '${stats.cloudEmbeddedChunks}'),
            ('Waiting', '${stats.pendingCloudChunks}'),
            if (stats.drives.isNotEmpty) ('Drives', stats.drives.join(', ')),
          ]),
          const SizedBox(height: 8),
          _SettingSwitch(
            title: 'Pause',
            detail: 'Stops reading new files for now',
            value: stats.paused,
            onChanged: _updatingIndex ? null : (v) => _patchIndexConfig({'paused': v}),
          ),
          _SettingSwitch(
            title: 'Send files to Gemini',
            detail: 'Off: file text and pictures stay on this PC. On: Google gets them, for better search and photo descriptions',
            value: stats.onlineEmbeddingEnabled,
            onChanged: _updatingIndex ? null : (v) => _patchIndexConfig({'online_embedding_enabled': v}),
          ),
          const SizedBox(height: 8),
          _buildPaths(
            controller: _includePathController,
            hint: r'Folder to search, for example D:\Media',
            button: 'Include',
            paths: stats.includePaths,
            field: 'include_paths',
          ),
          const SizedBox(height: 12),
          _buildPaths(
            controller: _excludePathController,
            hint: r'Folder to leave out, for example D:\Backups',
            button: 'Exclude',
            paths: stats.excludePaths,
            field: 'exclude_paths',
          ),
        ],
      ),
    );
  }

  Widget _buildPaths({
    required TextEditingController controller,
    required String hint,
    required String button,
    required List<String> paths,
    required String field,
  }) {
    void add() {
      final path = controller.text.trim();
      if (path.isEmpty || paths.contains(path)) return;
      controller.clear();
      _patchIndexConfig({field: [...paths, path]});
    }

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Row(
          children: [
            Expanded(
              child: TextField(controller: controller, style: HudText.body, decoration: InputDecoration(hintText: hint)),
            ),
            const SizedBox(width: 10),
            OutlinedButton(onPressed: _updatingIndex ? null : add, child: Text(button)),
          ],
        ),
        if (paths.isNotEmpty) ...[
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              for (final path in paths)
                Chip(
                  label: Text(path),
                  onDeleted: _updatingIndex
                      ? null
                      : () => _patchIndexConfig({field: paths.where((other) => other != path).toList()}),
                ),
            ],
          ),
        ],
      ],
    );
  }
}

class _SettingSwitch extends StatelessWidget {
  final String title;
  final String detail;
  final bool value;
  final ValueChanged<bool>? onChanged;

  const _SettingSwitch({required this.title, required this.detail, required this.value, required this.onChanged});

  @override
  Widget build(BuildContext context) {
    return SwitchListTile(
      contentPadding: EdgeInsets.zero,
      title: Text(title),
      subtitle: Text(detail),
      value: value,
      onChanged: onChanged,
    );
  }
}

class _ServiceCard extends StatelessWidget {
  final String name;
  final String status;
  final double latencyMs;

  const _ServiceCard({required this.name, required this.status, required this.latencyMs});

  @override
  Widget build(BuildContext context) {
    final (label, color) = switch (status) {
      'online' => ('Online', HudColors.green),
      'unhealthy' => ('Has a problem', HudColors.amber),
      'offline' => ('Offline', HudColors.red),
      _ => (_words(status), HudColors.steel),
    };
    return HudCard(
      child: Row(
        children: [
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  _words(name.replaceAll('-', ' ')),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: HudText.strong,
                ),
                Text(status == 'online' ? '${latencyMs.toStringAsFixed(0)} ms' : 'No answer', style: HudText.dim),
              ],
            ),
          ),
          const SizedBox(width: 8),
          HudBadge(label, color: color),
        ],
      ),
    );
  }
}
