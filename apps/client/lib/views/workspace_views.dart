import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/approval.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/models/memory.dart';
import 'package:personal_ai_assistant_apps/models/reminder.dart';
import 'package:personal_ai_assistant_apps/models/task.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';
import 'package:personal_ai_assistant_apps/widgets/approval_card.dart';
import 'package:personal_ai_assistant_apps/widgets/task_card.dart';

class WorkspacesTasksView extends StatefulWidget {
  final List<TaskItem> tasks;
  final List<ApprovalItem> pendingApprovals;
  final List<ReminderItem> reminders;
  final List<AgentWorkerItem> agentWorkers;
  final List<AgentTraceItem> agentTraces;
  final List<AgentMessageItem> agentMessages;
  final DeviceActivityItem? deviceActivity;
  final bool isResolvingApproval;
  final Function(ApprovalItem, bool) onResolveApproval;
  final ValueChanged<String> onDismissReminder;
  final VoidCallback onOpenNewReminder;
  final ValueChanged<String> onDispatchCommand;
  final Future<void> Function()? onRefresh;
  final ValueChanged<TaskItem>? onPromoteTask;
  final ValueChanged<TaskItem>? onCancelTask;

  const WorkspacesTasksView({
    super.key,
    required this.tasks,
    required this.pendingApprovals,
    required this.reminders,
    this.agentWorkers = const [],
    this.agentTraces = const [],
    this.agentMessages = const [],
    this.deviceActivity,
    required this.isResolvingApproval,
    required this.onResolveApproval,
    required this.onDismissReminder,
    required this.onOpenNewReminder,
    required this.onDispatchCommand,
    this.onRefresh,
    this.onPromoteTask,
    this.onCancelTask,
  });

  @override
  State<WorkspacesTasksView> createState() => _WorkspacesTasksViewState();
}

class _WorkspacesTasksViewState extends State<WorkspacesTasksView> {
  String _statusFilter = 'all';
  String _traceRoleFilter = 'all';
  String _traceKindFilter = 'all';

  void _openAgentBrainDialog(AgentWorkerItem worker) {
    final roleTraces = widget.agentTraces
        .where((t) => t.agentRole == worker.role || t.targetRole == worker.role)
        .toList();
    final roleMessages = widget.agentMessages
        .where((m) => m.fromRole == worker.role || m.toRole == worker.role)
        .toList();
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF141826),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        title: Row(
          children: [
            Icon(
              Icons.psychology_rounded,
              color: worker.isWorking ? const Color(0xFF22D3EE) : const Color(0xFFC084FC),
              size: 22,
            ),
            const SizedBox(width: 8),
            Expanded(
              child: Text(
                '${worker.label} — Brain',
                style: const TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold),
              ),
            ),
          ],
        ),
        content: SizedBox(
          width: 620,
          height: 420,
          child: ListView(
            children: [
              Text(
                worker.isWorking
                    ? 'RUNNING: ${worker.currentTaskTitle ?? "Active task"}'
                    : 'IDLE • Queue: ${worker.queuedCount} • Done: ${worker.completedCount}',
                style: TextStyle(
                  color: worker.isWorking ? const Color(0xFF22D3EE) : Colors.grey.shade400,
                  fontSize: 12.5,
                  fontWeight: FontWeight.w600,
                ),
              ),
              if ((worker.lastSummary ?? '').trim().isNotEmpty) ...[
                const SizedBox(height: 6),
                Text(
                  'Last: ${worker.lastSummary}',
                  style: TextStyle(color: Colors.grey.shade300, fontSize: 12),
                ),
              ],
              const SizedBox(height: 14),
              const Text(
                'THOUGHT & TOOL TIMELINE',
                style: TextStyle(color: Color(0xFFC084FC), fontSize: 11, fontWeight: FontWeight.bold, letterSpacing: 1.0),
              ),
              const SizedBox(height: 6),
              if (roleTraces.isEmpty)
                Text('No thoughts logged yet for this agent.', style: TextStyle(color: Colors.grey.shade500, fontSize: 12))
              else
                ...roleTraces.take(40).map((t) => _TraceTimelineRow(trace: t)),
              if (roleMessages.isNotEmpty) ...[
                const SizedBox(height: 14),
                const Text(
                  'INTER-AGENT MESSAGES',
                  style: TextStyle(color: Colors.amberAccent, fontSize: 11, fontWeight: FontWeight.bold, letterSpacing: 1.0),
                ),
                const SizedBox(height: 6),
                ...roleMessages.take(20).map(
                      (m) => Container(
                        margin: const EdgeInsets.only(bottom: 6),
                        padding: const EdgeInsets.all(8),
                        decoration: BoxDecoration(
                          color: const Color(0xFF1A1F30),
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: Colors.amberAccent.withValues(alpha: 0.25)),
                        ),
                        child: Text(
                          '${m.fromRole} → ${m.toRole} (${m.kind}): ${m.content}',
                          style: const TextStyle(color: Colors.white70, fontSize: 11.5),
                        ),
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

  @override
  Widget build(BuildContext context) {
    final filteredTasks = widget.tasks.where((t) {
      if (_statusFilter == 'all') return true;
      if (_statusFilter == 'active') {
        return t.isRunning || t.isPending || t.isAwaitingApproval;
      }
      return t.status.toLowerCase() == _statusFilter;
    }).toList();

    return ListView(
      padding: const EdgeInsets.all(18),
      children: [
        // Quick Workspace Actions
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            _ActionPillButton(
              icon: Icons.folder_special_outlined,
              label: 'Organize Downloads',
              color: const Color(0xFF8B5CF6),
              onTap: () => widget.onDispatchCommand('Organize my Downloads folder'),
            ),
            _ActionPillButton(
              icon: Icons.picture_as_pdf_outlined,
              label: 'List PDFs',
              color: const Color(0xFF22D3EE),
              onTap: () => widget.onDispatchCommand('Find all PDF files in Downloads'),
            ),
            _ActionPillButton(
              icon: Icons.alarm_add_outlined,
              label: 'New Reminder',
              color: const Color(0xFFFBBF24),
              onTap: widget.onOpenNewReminder,
            ),
          ],
        ),
        const SizedBox(height: 18),

        // Pending Approvals
        if (widget.pendingApprovals.isNotEmpty) ...[
          _SectionTitle(
            title: 'Pending Approvals (${widget.pendingApprovals.length})',
            color: Colors.amberAccent,
          ),
          ...widget.pendingApprovals.map(
            (appr) => ApprovalCard(
              approval: appr,
              isResolving: widget.isResolvingApproval,
              onResolve: (approved) => widget.onResolveApproval(appr, approved),
            ),
          ),
          const SizedBox(height: 16),
        ],

        // Scheduled Reminders
        Row(
          children: [
            Expanded(
              child: _SectionTitle(
                title: 'Scheduled Reminders (${widget.reminders.length})',
                color: const Color(0xFFFBBF24),
              ),
            ),
            TextButton.icon(
              onPressed: widget.onOpenNewReminder,
              icon: const Icon(Icons.add, size: 16),
              label: const Text('Add'),
            ),
          ],
        ),
        if (widget.reminders.isEmpty)
          _EmptyStateBox(message: 'No reminders scheduled yet.')
        else
          ...widget.reminders.map((r) {
            final isDue = r.isDue;
            return Container(
              margin: const EdgeInsets.only(bottom: 8),
              padding: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: const Color(0xFF1A1F30),
                borderRadius: BorderRadius.circular(12),
                border: Border.all(
                  color: isDue
                      ? Colors.amber.withValues(alpha: 0.7)
                      : Colors.white.withValues(alpha: 0.08),
                ),
              ),
              child: Row(
                children: [
                  Icon(
                    isDue ? Icons.notifications_active_rounded : Icons.alarm_rounded,
                    color: isDue ? Colors.amberAccent : const Color(0xFF60A5FA),
                    size: 20,
                  ),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(
                          r.title,
                          style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 13.5),
                        ),
                        const SizedBox(height: 2),
                        Text(
                          'Status: ${r.status.toUpperCase()} • Target: ${r.targetDevice} • ${r.triggerAt.toLocal().toString().substring(0, 16)}',
                          style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5),
                        ),
                      ],
                    ),
                  ),
                  if (isDue || r.isPending)
                    TextButton(
                      onPressed: () => widget.onDismissReminder(r.id),
                      child: const Text('Dismiss', style: TextStyle(fontSize: 12)),
                    ),
                ],
              ),
            );
          }),

        const SizedBox(height: 18),

        // Multi-Agent Background Workers Strip
        if (widget.agentWorkers.isNotEmpty) ...[
          Row(
            children: [
              const Expanded(
                child: _SectionTitle(
                  title: 'Multi-Agent Swarm Status',
                  color: Color(0xFFC084FC),
                ),
              ),
              if (widget.deviceActivity != null)
                Text(
                  '${widget.deviceActivity!.activeAppCategory.toUpperCase()} • ${widget.deviceActivity!.continuousActiveMinutes.toStringAsFixed(0)}m active',
                  style: TextStyle(color: Colors.grey.shade400, fontSize: 11),
                ),
            ],
          ),
          Wrap(
            spacing: 10,
            runSpacing: 10,
            children: widget.agentWorkers.map((w) {
              final activeColor = w.isWorking
                  ? const Color(0xFF22D3EE)
                  : (w.isWaitingApproval ? Colors.amberAccent : const Color(0xFF34D399));
              return InkWell(
                onTap: () => _openAgentBrainDialog(w),
                borderRadius: BorderRadius.circular(12),
                child: Container(
                  width: 220,
                  padding: const EdgeInsets.all(11),
                  decoration: BoxDecoration(
                    color: const Color(0xFF1A1F30),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(
                      color: w.isWorking
                          ? const Color(0xFF22D3EE).withValues(alpha: 0.65)
                          : Colors.white.withValues(alpha: 0.08),
                    ),
                  ),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Container(
                            width: 8,
                            height: 8,
                            decoration: BoxDecoration(shape: BoxShape.circle, color: activeColor),
                          ),
                          const SizedBox(width: 7),
                          Expanded(
                            child: Text(
                              w.label,
                              style: const TextStyle(color: Colors.white, fontSize: 12.5, fontWeight: FontWeight.w600),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                            ),
                          ),
                          Icon(Icons.psychology_outlined, size: 14, color: Colors.grey.shade500),
                        ],
                      ),
                      const SizedBox(height: 5),
                      Text(
                        w.isWorking
                            ? 'Running: ${w.currentTaskTitle ?? 'Active task'}'
                            : 'Queue: ${w.queuedCount} • Done: ${w.completedCount}',
                        style: TextStyle(color: w.isWorking ? const Color(0xFF22D3EE) : Colors.grey.shade400, fontSize: 11),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                      if ((w.lastSummary ?? '').trim().isNotEmpty) ...[
                        const SizedBox(height: 3),
                        Text(
                          w.lastSummary!,
                          style: TextStyle(color: Colors.grey.shade500, fontSize: 10),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis,
                        ),
                      ],
                    ],
                  ),
                ),
              );
            }).toList(),
          ),
          const SizedBox(height: 16),
          _buildLiveBrainStreamPanel(),
          const SizedBox(height: 18),
        ],

        // Tasks Header & Filter Chips
        Row(
          children: [
            Expanded(
              child: _SectionTitle(
                title: 'Priority Queue & Tasks (${filteredTasks.length})',
                color: const Color(0xFF22D3EE),
              ),
            ),
            if (widget.onRefresh != null)
              TextButton.icon(
                onPressed: widget.onRefresh,
                icon: const Icon(Icons.refresh_rounded, size: 16),
                label: const Text('Refresh'),
              ),
          ],
        ),
        Wrap(
          spacing: 8,
          children: ['all', 'active', 'completed', 'failed'].map((f) {
            final selected = _statusFilter == f;
            return ChoiceChip(
              label: Text(f.toUpperCase(), style: const TextStyle(fontSize: 11)),
              selected: selected,
              selectedColor: const Color(0xFF8B5CF6).withValues(alpha: 0.35),
              backgroundColor: const Color(0xFF1A1F30),
              onSelected: (_) => setState(() => _statusFilter = f),
            );
          }).toList(),
        ),
        const SizedBox(height: 8),

        if (filteredTasks.isEmpty)
          _EmptyStateBox(message: 'No tasks match this filter.')
        else
          ...filteredTasks.map((t) => TaskCard(
                task: t,
                onPromotePriority: widget.onPromoteTask != null ? () => widget.onPromoteTask!(t) : null,
                onCancel: widget.onCancelTask != null ? () => widget.onCancelTask!(t) : null,
              )),
      ],
    );
  }

  Widget _buildLiveBrainStreamPanel() {
    final traces = widget.agentTraces.where((t) {
      if (_traceRoleFilter != 'all' && t.agentRole != _traceRoleFilter && t.targetRole != _traceRoleFilter) {
        return false;
      }
      if (_traceKindFilter == 'thoughts') return t.kind == 'thought';
      if (_traceKindFilter == 'tools') return t.kind == 'tool_call' || t.kind == 'tool_result';
      if (_traceKindFilter == 'talk') return t.kind == 'handoff' || t.kind == 'reply';
      return true;
    }).take(25).toList();

    return Container(
      padding: const EdgeInsets.all(14),
      decoration: BoxDecoration(
        color: const Color(0xFF141826),
        borderRadius: BorderRadius.circular(14),
        border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Icon(Icons.psychology_rounded, size: 17, color: Color(0xFFC084FC)),
              const SizedBox(width: 7),
              const Expanded(
                child: Text(
                  'LIVE AGENT BRAIN & INTER-AGENT STREAM',
                  style: TextStyle(color: Color(0xFFC084FC), fontSize: 11.5, fontWeight: FontWeight.bold, letterSpacing: 1.0),
                ),
              ),
              Text(
                '${widget.agentMessages.length} msgs • ${widget.agentTraces.length} thoughts',
                style: TextStyle(color: Colors.grey.shade500, fontSize: 10.5),
              ),
            ],
          ),
          const SizedBox(height: 8),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (final pair in const [
                  ('all', 'All'),
                  ('thoughts', 'Thoughts'),
                  ('tools', 'Tools'),
                  ('talk', 'Agent Talk'),
                ]) ...[
                  ChoiceChip(
                    label: Text(pair.$2, style: const TextStyle(fontSize: 10.5)),
                    selected: _traceKindFilter == pair.$1,
                    selectedColor: const Color(0xFF8B5CF6).withValues(alpha: 0.35),
                    backgroundColor: const Color(0xFF1A1F30),
                    labelStyle: TextStyle(color: _traceKindFilter == pair.$1 ? Colors.white : Colors.grey.shade400),
                    visualDensity: VisualDensity.compact,
                    onSelected: (_) => setState(() => _traceKindFilter = pair.$1),
                  ),
                  const SizedBox(width: 6),
                ],
                const SizedBox(width: 6),
                for (final pair in const [
                  ('all', 'All Agents'),
                  ('supervisor', 'Supervisor'),
                  ('file_agent', 'File Agent'),
                  ('desktop_agent', 'Desktop'),
                  ('research_agent', 'Research'),
                  ('scheduler_agent', 'Scheduler'),
                  ('memory_agent', 'Memory'),
                ]) ...[
                  ChoiceChip(
                    label: Text(pair.$2, style: const TextStyle(fontSize: 10.5)),
                    selected: _traceRoleFilter == pair.$1,
                    selectedColor: const Color(0xFF0891B2).withValues(alpha: 0.35),
                    backgroundColor: const Color(0xFF1A1F30),
                    labelStyle: TextStyle(color: _traceRoleFilter == pair.$1 ? Colors.white : Colors.grey.shade400),
                    visualDensity: VisualDensity.compact,
                    onSelected: (_) => setState(() => _traceRoleFilter = pair.$1),
                  ),
                  const SizedBox(width: 6),
                ],
              ],
            ),
          ),
          const SizedBox(height: 8),
          if (traces.isEmpty)
            Text(
              'No live agent thoughts recorded yet. Tap any agent card above to inspect its brain.',
              style: TextStyle(color: Colors.grey.shade500, fontSize: 11.5),
            )
          else
            ConstrainedBox(
              constraints: const BoxConstraints(maxHeight: 240),
              child: ListView.builder(
                shrinkWrap: true,
                itemCount: traces.length,
                itemBuilder: (ctx, i) => _TraceTimelineRow(trace: traces[i]),
              ),
            ),
        ],
      ),
    );
  }
}

class _TraceTimelineRow extends StatelessWidget {
  final AgentTraceItem trace;

  const _TraceTimelineRow({required this.trace});

  @override
  Widget build(BuildContext context) {
    final (badge, color) = switch (trace.kind) {
      'thought' => ('THINK', const Color(0xFFC084FC)),
      'tool_call' => ('TOOL', const Color(0xFF22D3EE)),
      'tool_result' => ('RESULT', Colors.tealAccent),
      'handoff' => ('TALK →', Colors.amberAccent),
      'reply' => ('REPLY', const Color(0xFF34D399)),
      'error' => ('ERROR', Colors.redAccent),
      _ => ('STATUS', Colors.lightBlueAccent),
    };
    final local = trace.ts.toLocal();
    final timeStr =
        '${local.hour.toString().padLeft(2, '0')}:${local.minute.toString().padLeft(2, '0')}:${local.second.toString().padLeft(2, '0')}';

    return Container(
      margin: const EdgeInsets.only(bottom: 5),
      padding: const EdgeInsets.symmetric(horizontal: 9, vertical: 6),
      decoration: BoxDecoration(
        color: const Color(0xFF1A1F30),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: color.withValues(alpha: 0.22)),
      ),
      child: Row(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Container(
            padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
            decoration: BoxDecoration(
              color: color.withValues(alpha: 0.16),
              borderRadius: BorderRadius.circular(4),
            ),
            child: Text(badge, style: TextStyle(color: color, fontSize: 9.5, fontWeight: FontWeight.bold)),
          ),
          const SizedBox(width: 8),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  '[${trace.agentRole}] ${trace.title}',
                  style: const TextStyle(color: Colors.white, fontSize: 11.5, fontWeight: FontWeight.w600),
                ),
                if (trace.detail.trim().isNotEmpty)
                  Text(
                    trace.detail,
                    style: TextStyle(color: Colors.grey.shade400, fontSize: 10.5),
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                  ),
              ],
            ),
          ),
          const SizedBox(width: 6),
          Text(timeStr, style: TextStyle(color: Colors.grey.shade600, fontSize: 10)),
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

class _MemoryKnowledgeViewState extends State<MemoryKnowledgeView> {
  final TextEditingController _contentController = TextEditingController();
  final TextEditingController _searchController = TextEditingController();
  String _selectedCategory = 'preference';
  String _selectedTier = 'long_term';
  String _activeTabFilter = 'all'; // all, long_term, short_term, working, archival, events
  bool _showComposer = false;
  bool _isSaving = false;
  bool _isSearching = false;
  bool _isConsolidating = false;
  List<MemoryEntryItem>? _searchResults;
  List<MemoryEventItem> _events = [];
  final Set<String> _hiddenIds = <String>{};
  final Map<String, MemoryEntryItem> _localOverrides = <String, MemoryEntryItem>{};

  static String _memoryFingerprint(List<MemoryEntryItem> items) =>
      items.map((m) => '${m.id}:${m.tier}:${m.archived}:${m.recallCount}').join('|');

  @override
  void initState() {
    super.initState();
    _loadTelemetry();
  }

  @override
  void didUpdateWidget(covariant MemoryKnowledgeView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (_memoryFingerprint(oldWidget.memories) != _memoryFingerprint(widget.memories)) {
      final incomingIds = widget.memories.map((m) => m.id).toSet();
      _hiddenIds.removeWhere((id) => !incomingIds.contains(id));
      _localOverrides.removeWhere((id, _) => !incomingIds.contains(id));
      _loadTelemetry();
    }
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
    super.dispose();
  }

  Future<void> _saveMemory() async {
    final text = _contentController.text.trim();
    if (text.isEmpty) return;
    setState(() => _isSaving = true);
    final created = await apiService.storeMemory(
      content: text,
      category: _selectedCategory,
      tier: _selectedTier,
    );
    if (!mounted) return;
    setState(() => _isSaving = false);

    if (created != null) {
      _contentController.clear();
      setState(() {
        _showComposer = false;
        if (_searchResults != null) {
          _searchResults = [created, ..._searchResults!];
        }
      });
      await widget.onRefreshMemories();
      await _loadTelemetry();
      if (!mounted) return;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Saved to ${_tierLabel(created.tier, created.archived)} memory.'),
          backgroundColor: Colors.teal,
        ),
      );
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Failed to save memory. Is automation-service running?'),
          backgroundColor: Colors.redAccent,
        ),
      );
    }
  }

  Future<void> _runSearch() async {
    final query = _searchController.text.trim();
    if (query.isEmpty) {
      setState(() => _searchResults = null);
      return;
    }
    setState(() => _isSearching = true);
    final tierFilter = (_activeTabFilter == 'all' || _activeTabFilter == 'events') ? null : _activeTabFilter;
    final results = await apiService.searchMemories(query: query, tier: tierFilter);
    if (!mounted) return;
    setState(() {
      _isSearching = false;
      _searchResults = results;
    });
  }

  Future<void> _runConsolidation() async {
    setState(() => _isConsolidating = true);
    final res = await apiService.consolidateMemories();
    if (!mounted) return;
    setState(() {
      _isConsolidating = false;
      _localOverrides.clear();
      _searchResults = null;
    });
    await widget.onRefreshMemories();
    await _loadTelemetry();
    if (!mounted) return;
    if (res != null) {
      final promoted = res['promoted_to_long_term'] ?? 0;
      final archived = res['archived_count'] ?? 0;
      final deduped = res['deduplicated_count'] ?? 0;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Consolidated: $promoted promoted, $archived archived, $deduped merged.'),
          backgroundColor: const Color(0xFF6366F1),
        ),
      );
    }
  }

  Future<void> _promoteToLongTerm(MemoryEntryItem item) async {
    final updated = await apiService.updateMemory(item.id, tier: 'long_term', archived: false);
    if (!mounted) return;
    if (updated != null) {
      setState(() {
        _localOverrides[updated.id] = updated;
        if (_searchResults != null) {
          _searchResults = _searchResults!.map((m) => m.id == updated.id ? updated : m).toList();
        }
      });
      await widget.onRefreshMemories();
      await _loadTelemetry();
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Failed to promote memory.'), backgroundColor: Colors.redAccent),
      );
    }
  }

  Future<void> _toggleArchive(MemoryEntryItem item) async {
    final nextArchive = !(item.archived || item.tier == 'archival');
    final updated = await apiService.updateMemory(
      item.id,
      tier: nextArchive ? 'archival' : 'short_term',
      archived: nextArchive,
    );
    if (!mounted) return;
    if (updated != null) {
      setState(() {
        _localOverrides[updated.id] = updated;
        if (_searchResults != null) {
          _searchResults = _searchResults!.map((m) => m.id == updated.id ? updated : m).toList();
        }
      });
      await widget.onRefreshMemories();
      await _loadTelemetry();
    } else {
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(content: Text('Failed to update memory.'), backgroundColor: Colors.redAccent),
      );
    }
  }

  Future<void> _deleteMemory(MemoryEntryItem item) async {
    setState(() {
      _hiddenIds.add(item.id);
      _localOverrides.remove(item.id);
      if (_searchResults != null) {
        _searchResults = _searchResults!.where((m) => m.id != item.id).toList();
      }
    });
    final ok = await apiService.deleteMemory(item.id);
    if (!mounted) return;
    if (ok) {
      await widget.onRefreshMemories();
      await _loadTelemetry();
    } else {
      setState(() => _hiddenIds.remove(item.id));
      ScaffoldMessenger.of(context).showSnackBar(
        const SnackBar(
          content: Text('Failed to delete memory. Check automation-service.'),
          backgroundColor: Colors.redAccent,
        ),
      );
    }
  }

  Color _tierColor(String tier, bool archived) {
    if (archived || tier == 'archival') return const Color(0xFF94A3B8);
    switch (tier) {
      case 'working':
        return const Color(0xFF22D3EE);
      case 'short_term':
        return const Color(0xFFFBBF24);
      case 'long_term':
      default:
        return const Color(0xFF34D399);
    }
  }

  String _tierLabel(String tier, bool archived) {
    if (archived || tier == 'archival') return 'Archived';
    switch (tier) {
      case 'working':
        return 'Working';
      case 'short_term':
        return 'Short-Term';
      case 'long_term':
      default:
        return 'Long-Term';
    }
  }

  String _categoryLabel(String raw) {
    if (raw.isEmpty) return 'Note';
    return raw[0].toUpperCase() + raw.substring(1);
  }

  @override
  Widget build(BuildContext context) {
    final visibleMemories = widget.memories
        .where((m) => !_hiddenIds.contains(m.id))
        .map((m) => _localOverrides[m.id] ?? m)
        .toList();
    final baseList = (_searchResults ?? visibleMemories)
        .where((m) => !_hiddenIds.contains(m.id))
        .map((m) => _localOverrides[m.id] ?? m)
        .toList();
    final displayed = baseList.where((m) {
      if (_activeTabFilter == 'all' || _activeTabFilter == 'events') return true;
      if (_activeTabFilter == 'archival') return m.archived || m.tier == 'archival';
      return !m.archived && m.tier == _activeTabFilter;
    }).toList();

    final workingCount = visibleMemories.where((m) => !m.archived && m.tier == 'working').length;
    final stmCount = visibleMemories.where((m) => !m.archived && m.tier == 'short_term').length;
    final ltmCount = visibleMemories.where((m) => !m.archived && m.tier == 'long_term').length;
    final archivalCount = visibleMemories.where((m) => m.archived || m.tier == 'archival').length;

    return ListView(
      padding: const EdgeInsets.all(20),
      children: [
        // Simple Top Header & Actions
        Row(
          children: [
            Expanded(
              child: Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  _MemoryTierPill(
                    label: 'All (${visibleMemories.length})',
                    selected: _activeTabFilter == 'all',
                    color: const Color(0xFFC084FC),
                    onTap: () => setState(() => _activeTabFilter = 'all'),
                  ),
                  _MemoryTierPill(
                    label: 'Long-Term ($ltmCount)',
                    selected: _activeTabFilter == 'long_term',
                    color: const Color(0xFF34D399),
                    onTap: () => setState(() => _activeTabFilter = 'long_term'),
                  ),
                  _MemoryTierPill(
                    label: 'Short-Term ($stmCount)',
                    selected: _activeTabFilter == 'short_term',
                    color: const Color(0xFFFBBF24),
                    onTap: () => setState(() => _activeTabFilter = 'short_term'),
                  ),
                  _MemoryTierPill(
                    label: 'Working ($workingCount)',
                    selected: _activeTabFilter == 'working',
                    color: const Color(0xFF22D3EE),
                    onTap: () => setState(() => _activeTabFilter = 'working'),
                  ),
                  _MemoryTierPill(
                    label: 'Archived ($archivalCount)',
                    selected: _activeTabFilter == 'archival',
                    color: const Color(0xFF94A3B8),
                    onTap: () => setState(() => _activeTabFilter = 'archival'),
                  ),
                  _MemoryTierPill(
                    label: 'Log (${_events.length})',
                    selected: _activeTabFilter == 'events',
                    color: const Color(0xFFF472B6),
                    onTap: () {
                      setState(() => _activeTabFilter = 'events');
                      _loadTelemetry();
                    },
                  ),
                ],
              ),
            ),
            const SizedBox(width: 8),
            IconButton(
              tooltip: 'Refresh Memories',
              onPressed: () async {
                setState(() => _hiddenIds.clear());
                await widget.onRefreshMemories();
                await _loadTelemetry();
              },
              icon: const Icon(Icons.refresh_rounded, size: 19, color: Colors.white70),
            ),
            IconButton(
              tooltip: 'Consolidate Memories',
              onPressed: _isConsolidating ? null : _runConsolidation,
              icon: _isConsolidating
                  ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                  : const Icon(Icons.auto_fix_high_rounded, size: 19, color: Color(0xFFC084FC)),
            ),
            ElevatedButton.icon(
              onPressed: () => setState(() => _showComposer = !_showComposer),
              style: ElevatedButton.styleFrom(
                backgroundColor: _showComposer ? const Color(0xFF2A314A) : const Color(0xFF8B5CF6),
                foregroundColor: Colors.white,
                padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
              ),
              icon: Icon(_showComposer ? Icons.close_rounded : Icons.add_rounded, size: 17),
              label: Text(_showComposer ? 'Close' : 'Add Memory', style: const TextStyle(fontSize: 12.5)),
            ),
          ],
        ),

        // Optional Compact Add Memory Composer
        if (_showComposer) ...[
          const SizedBox(height: 14),
          Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: const Color(0xFF1A1F30),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: const Color(0xFF8B5CF6).withValues(alpha: 0.35)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                TextField(
                  controller: _contentController,
                  style: const TextStyle(color: Colors.white, fontSize: 13.5),
                  maxLines: 2,
                  decoration: InputDecoration(
                    hintText: 'Write something for Jarvis to remember...',
                    hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 13),
                    filled: true,
                    fillColor: const Color(0xFF121624),
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: BorderSide.none),
                  ),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    DropdownButton<String>(
                      value: _selectedTier,
                      dropdownColor: const Color(0xFF1E2438),
                      style: const TextStyle(color: Colors.white, fontSize: 12.5),
                      underline: const SizedBox(),
                      items: const [
                        DropdownMenuItem(value: 'long_term', child: Text('Long-Term')),
                        DropdownMenuItem(value: 'short_term', child: Text('Short-Term')),
                        DropdownMenuItem(value: 'working', child: Text('Working')),
                      ],
                      onChanged: (v) {
                        if (v != null) setState(() => _selectedTier = v);
                      },
                    ),
                    const SizedBox(width: 12),
                    DropdownButton<String>(
                      value: _selectedCategory,
                      dropdownColor: const Color(0xFF1E2438),
                      style: const TextStyle(color: Colors.white, fontSize: 12.5),
                      underline: const SizedBox(),
                      items: const [
                        DropdownMenuItem(value: 'preference', child: Text('Preference')),
                        DropdownMenuItem(value: 'fact', child: Text('Fact')),
                        DropdownMenuItem(value: 'procedural', child: Text('Routine')),
                        DropdownMenuItem(value: 'note', child: Text('Note')),
                      ],
                      onChanged: (v) {
                        if (v != null) setState(() => _selectedCategory = v);
                      },
                    ),
                    const Spacer(),
                    ElevatedButton(
                      onPressed: _isSaving ? null : _saveMemory,
                      style: ElevatedButton.styleFrom(
                        backgroundColor: const Color(0xFF8B5CF6),
                        foregroundColor: Colors.white,
                      ),
                      child: Text(_isSaving ? 'Saving...' : 'Save'),
                    ),
                  ],
                ),
              ],
            ),
          ),
        ],

        const SizedBox(height: 14),

        if (_activeTabFilter == 'events') ...[
          if (_events.isEmpty)
            const _EmptyStateBox(message: 'No memory learning events recorded yet.')
          else
            ..._events.map((ev) => Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 11),
                  decoration: BoxDecoration(
                    color: const Color(0xFF181D2E),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
                  ),
                  child: Row(
                    children: [
                      const Icon(Icons.bolt_rounded, size: 15, color: Color(0xFFF472B6)),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(ev.detail, style: const TextStyle(color: Colors.white, fontSize: 13)),
                      ),
                    ],
                  ),
                )),
        ] else ...[
          // Clean Single-Row Search Bar
          TextField(
            controller: _searchController,
            style: const TextStyle(color: Colors.white, fontSize: 13.5),
            decoration: InputDecoration(
              hintText: 'Search memories...',
              hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 13),
              prefixIcon: const Icon(Icons.search_rounded, color: Color(0xFFC084FC), size: 20),
              suffixIcon: _isSearching
                  ? const Padding(
                      padding: EdgeInsets.all(12),
                      child: SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2)),
                    )
                  : (_searchController.text.isNotEmpty
                      ? IconButton(
                          icon: const Icon(Icons.clear, size: 18),
                          onPressed: () {
                            _searchController.clear();
                            setState(() => _searchResults = null);
                          },
                        )
                      : null),
              filled: true,
              fillColor: const Color(0xFF181D2E),
              contentPadding: const EdgeInsets.symmetric(horizontal: 14, vertical: 12),
              border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
            ),
            onSubmitted: (_) => _runSearch(),
          ),

          const SizedBox(height: 14),

          if (displayed.isEmpty)
            const _EmptyStateBox(message: 'No memories here yet. Chat naturally with Jarvis to build memory.')
          else
            ...displayed.map((m) {
              final tColor = _tierColor(m.tier, m.archived);
              final tLabel = _tierLabel(m.tier, m.archived);
              final isArchivedItem = m.archived || m.tier == 'archival';
              return Container(
                margin: const EdgeInsets.only(bottom: 10),
                padding: const EdgeInsets.fromLTRB(14, 12, 10, 12),
                decoration: BoxDecoration(
                  color: const Color(0xFF181D2E),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: Colors.white.withValues(alpha: 0.07)),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 2),
                          decoration: BoxDecoration(
                            color: tColor.withValues(alpha: 0.16),
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Text(
                            tLabel,
                            style: TextStyle(color: tColor, fontSize: 11, fontWeight: FontWeight.w600),
                          ),
                        ),
                        const SizedBox(width: 8),
                        Text(
                          _categoryLabel(m.category),
                          style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5),
                        ),
                        if (m.similarity != null) ...[
                          const SizedBox(width: 8),
                          Text(
                            '• ${(m.similarity! * 100).round()}% match',
                            style: const TextStyle(color: Color(0xFF34D399), fontSize: 11, fontWeight: FontWeight.w600),
                          ),
                        ],
                        const Spacer(),
                        PopupMenuButton<String>(
                          icon: Icon(Icons.more_horiz_rounded, color: Colors.grey.shade400, size: 18),
                          color: const Color(0xFF1E2438),
                          padding: EdgeInsets.zero,
                          onSelected: (action) {
                            if (action == 'promote') {
                              _promoteToLongTerm(m);
                            } else if (action == 'archive') {
                              _toggleArchive(m);
                            } else if (action == 'delete') {
                              _deleteMemory(m);
                            }
                          },
                          itemBuilder: (context) => [
                            if (m.tier != 'long_term' || isArchivedItem)
                              const PopupMenuItem(value: 'promote', child: Text('Promote to Long-Term', style: TextStyle(color: Colors.white, fontSize: 13))),
                            PopupMenuItem(
                              value: 'archive',
                              child: Text(isArchivedItem ? 'Restore to Short-Term' : 'Move to Archived', style: const TextStyle(color: Colors.white, fontSize: 13)),
                            ),
                            const PopupMenuItem(value: 'delete', child: Text('Delete', style: TextStyle(color: Colors.redAccent, fontSize: 13))),
                          ],
                        ),
                      ],
                    ),
                    const SizedBox(height: 6),
                    Text(
                      m.content,
                      style: const TextStyle(color: Colors.white, fontSize: 13.8, height: 1.45),
                    ),
                  ],
                ),
              );
            }),
        ],
      ],
    );
  }
}

class _MemoryTierPill extends StatelessWidget {
  final String label;
  final bool selected;
  final Color color;
  final VoidCallback onTap;

  const _MemoryTierPill({
    required this.label,
    required this.selected,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return InkWell(
      onTap: onTap,
      borderRadius: BorderRadius.circular(18),
      child: Container(
        padding: const EdgeInsets.symmetric(horizontal: 11, vertical: 6),
        decoration: BoxDecoration(
          color: selected ? color.withValues(alpha: 0.22) : const Color(0xFF121624),
          borderRadius: BorderRadius.circular(18),
          border: Border.all(
            color: selected ? color : Colors.white.withValues(alpha: 0.1),
          ),
        ),
        child: Text(
          label,
          style: TextStyle(
            color: selected ? color : Colors.grey.shade300,
            fontSize: 11.5,
            fontWeight: selected ? FontWeight.w700 : FontWeight.w500,
          ),
        ),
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
      padding: const EdgeInsets.all(18),
      children: [
        Row(
          children: [
            const Expanded(
              child: _SectionTitle(title: 'Microservices Cluster Health', color: Color(0xFF34D399)),
            ),
            TextButton.icon(
              onPressed: onRefreshCluster,
              icon: const Icon(Icons.refresh_rounded, size: 16),
              label: const Text('Refresh'),
            ),
          ],
        ),
        Wrap(
          spacing: 10,
          runSpacing: 10,
          children: [
            _ServiceHealthChip(
              name: 'gateway',
              status: clusterHealth != null ? 'online' : 'offline',
              latencyMs: apiService.lastLatencyMs.toDouble(),
            ),
            ...services.entries.map((e) {
              final info = e.value as Map<String, dynamic>;
              return _ServiceHealthChip(
                name: e.key,
                status: info['status'] as String? ?? 'unknown',
                latencyMs: (info['latency_ms'] as num?)?.toDouble() ?? 0.0,
              );
            }),
          ],
        ),

        const SizedBox(height: 20),

        Row(
          children: [
            const Expanded(
              child: _SectionTitle(title: 'Workstation Telemetry Snapshot', color: Color(0xFF38BDF8)),
            ),
            TextButton.icon(
              onPressed: () => onDispatchCommand('show system telemetry'),
              icon: const Icon(Icons.speed_rounded, size: 16),
              label: const Text('Sample Now'),
            ),
          ],
        ),
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: const Color(0xFF1A1F30),
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.spaceAround,
            children: [
              _MetricCol(label: 'CPU', value: cpuPercent != null ? '${cpuPercent!.toStringAsFixed(1)}%' : '--'),
              _MetricCol(
                label: 'RAM',
                value: ramPercent != null
                    ? '${ramPercent!.toStringAsFixed(1)}%${ramTotalGb != null ? ' (${ramTotalGb!.toStringAsFixed(1)}G)' : ''}'
                    : '--',
              ),
              _MetricCol(label: 'Battery', value: batteryPercent != null ? '$batteryPercent%' : 'AC / N/A'),
            ],
          ),
        ),

        const SizedBox(height: 20),

        Row(
          children: [
            Expanded(
              child: _SectionTitle(
                title: 'Paired Companion Devices (${pairedDevices.length})',
                color: const Color(0xFFC084FC),
              ),
            ),
            TextButton.icon(
              onPressed: onOpenSync,
              icon: const Icon(Icons.qr_code_2_rounded, size: 16),
              label: const Text('Pair / Sync'),
            ),
          ],
        ),
        if (pairedDevices.isEmpty)
          _EmptyStateBox(message: 'No companion devices paired yet. Click Pair / Sync to connect Android.')
        else
          ...pairedDevices.map((d) => Container(
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: const Color(0xFF1A1F30),
                  borderRadius: BorderRadius.circular(12),
                  border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.devices_rounded, color: Color(0xFF22D3EE)),
                    const SizedBox(width: 12),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            '${d['device_name'] ?? d['device_id'] ?? 'Device'}',
                            style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600),
                          ),
                          Text(
                            'Type: ${d['device_type'] ?? 'unknown'} • ID: ${d['device_id'] ?? ''}',
                            style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5),
                          ),
                        ],
                      ),
                    ),
                    const Icon(Icons.check_circle, color: Colors.tealAccent, size: 16),
                  ],
                ),
              )),

        const SizedBox(height: 20),
        _SectionTitle(title: 'Recent Security Audit Logs (${auditLogs.length})', color: Colors.grey.shade300),
        if (auditLogs.isEmpty)
          _EmptyStateBox(message: 'No audit log entries recorded yet.')
        else
          ...auditLogs.take(10).map((log) => Container(
                margin: const EdgeInsets.only(bottom: 6),
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 9),
                decoration: BoxDecoration(
                  color: const Color(0xFF161A29),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
                ),
                child: Row(
                  children: [
                    Text(
                      '${log['status'] ?? 'INFO'}',
                      style: const TextStyle(color: Color(0xFF34D399), fontSize: 10.5, fontWeight: FontWeight.bold),
                    ),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Text(
                        '${log['action'] ?? ''} — ${log['actor'] ?? ''}',
                        style: const TextStyle(color: Colors.white70, fontSize: 12),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
              )),
      ],
    );
  }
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
    final tools = [
      {
        'icon': Icons.cleaning_services_rounded,
        'title': 'Organize Downloads',
        'desc': 'Sort files in Downloads into Documents, Images, Videos & Archives.',
        'color': const Color(0xFF8B5CF6),
        'action': () => onDispatchCommand('Organize my Downloads folder'),
      },
      {
        'icon': Icons.preview_rounded,
        'title': 'Preview Folder Clean',
        'desc': 'Dry-run preview of file organization without moving anything yet.',
        'color': const Color(0xFF38BDF8),
        'action': () => onDispatchCommand('Preview organizing Downloads'),
      },
      {
        'icon': Icons.picture_as_pdf_rounded,
        'title': 'Find All PDFs',
        'desc': 'Zero-token recursive search for PDF files across Downloads.',
        'color': const Color(0xFFEC4899),
        'action': () => onDispatchCommand('Find all PDF files in Downloads'),
      },
      {
        'icon': Icons.monitor_heart_rounded,
        'title': 'System Telemetry',
        'desc': 'Capture live CPU, RAM, Battery & active desktop windows.',
        'color': const Color(0xFF34D399),
        'action': () => onDispatchCommand('Show system telemetry'),
      },
      {
        'icon': Icons.public_rounded,
        'title': 'SSRF-Safe Web Research',
        'desc': 'Crawl and synthesize live web summaries safely.',
        'color': const Color(0xFF60A5FA),
        'action': onOpenResearchModal,
      },
      {
        'icon': Icons.alarm_add_rounded,
        'title': 'Schedule Reminder',
        'desc': 'Create persistent PostgreSQL reminders across devices.',
        'color': const Color(0xFFFBBF24),
        'action': onOpenReminderModal,
      },
      {
        'icon': Icons.terminal_rounded,
        'title': 'Launch Terminal',
        'desc': 'Open Windows Terminal via allowlisted Windows Agent.',
        'color': const Color(0xFFA78BFA),
        'action': () => onDispatchCommand('Launch terminal'),
      },
      {
        'icon': Icons.edit_note_rounded,
        'title': 'Launch Notepad',
        'desc': 'Open Notepad immediately on your Windows workstation.',
        'color': const Color(0xFF22D3EE),
        'action': () => onDispatchCommand('Launch notepad'),
      },
    ];

    return GridView.builder(
      padding: const EdgeInsets.all(18),
      gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
        maxCrossAxisExtent: 280,
        mainAxisSpacing: 12,
        crossAxisSpacing: 12,
        childAspectRatio: 1.32,
      ),
      itemCount: tools.length,
      itemBuilder: (context, idx) {
        final t = tools[idx];
        final color = t['color'] as Color;
        return Material(
          color: const Color(0xFF1A1F30),
          borderRadius: BorderRadius.circular(16),
          child: InkWell(
            onTap: t['action'] as VoidCallback,
            borderRadius: BorderRadius.circular(16),
            child: Container(
              padding: const EdgeInsets.all(15),
              decoration: BoxDecoration(
                borderRadius: BorderRadius.circular(16),
                border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
              ),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Container(
                    padding: const EdgeInsets.all(8),
                    decoration: BoxDecoration(
                      color: color.withValues(alpha: 0.16),
                      borderRadius: BorderRadius.circular(10),
                    ),
                    child: Icon(t['icon'] as IconData, color: color, size: 20),
                  ),
                  const Spacer(),
                  Text(
                    t['title'] as String,
                    style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 14),
                  ),
                  const SizedBox(height: 4),
                  Text(
                    t['desc'] as String,
                    style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5, height: 1.3),
                    maxLines: 2,
                    overflow: TextOverflow.ellipsis,
                  ),
                ],
              ),
            ),
          ),
        );
      },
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
          : 'Failed to reach ${apiService.gatewayBaseUrl}';
    });
    if (ok) widget.onRefreshAll();
  }

  @override
  Widget build(BuildContext context) {
    return ListView(
      padding: const EdgeInsets.all(18),
      children: [
        Container(
          padding: const EdgeInsets.all(16),
          decoration: BoxDecoration(
            color: const Color(0xFF1A1F30),
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Gateway Endpoint Configuration',
                style: TextStyle(color: Colors.white, fontSize: 15, fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 10),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _gatewayController,
                      style: const TextStyle(color: Colors.white, fontSize: 13),
                      decoration: InputDecoration(
                        hintText: 'http://127.0.0.1:8000',
                        filled: true,
                        fillColor: const Color(0xFF121624),
                        border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                      ),
                    ),
                  ),
                  const SizedBox(width: 10),
                  ElevatedButton(
                    onPressed: _testing ? null : _saveAndTest,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFF8B5CF6),
                      foregroundColor: Colors.white,
                      padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
                    ),
                    child: Text(_testing ? 'Testing...' : 'Apply & Test'),
                  ),
                ],
              ),
              if (_statusMsg != null) ...[
                const SizedBox(height: 8),
                Text(
                  _statusMsg!,
                  style: TextStyle(
                    color: _statusMsg!.startsWith('Connected') ? Colors.tealAccent : Colors.redAccent,
                    fontSize: 12,
                  ),
                ),
              ],
            ],
          ),
        ),
        const SizedBox(height: 14),
        SwitchListTile(
          title: const Text('Quiet Mode', style: TextStyle(color: Colors.white)),
          subtitle: Text('Subdued orb waveform and minimal visual alerts', style: TextStyle(color: Colors.grey.shade400, fontSize: 12)),
          value: widget.isQuietMode,
          activeThumbColor: const Color(0xFFC084FC),
          tileColor: const Color(0xFF1A1F30),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
          onChanged: (_) => widget.onToggleQuiet(),
        ),
        const SizedBox(height: 10),
        SwitchListTile(
          title: const Text('Sleep Mode', style: TextStyle(color: Colors.white)),
          subtitle: Text('Pauses periodic background polling until woken up', style: TextStyle(color: Colors.grey.shade400, fontSize: 12)),
          value: widget.isSleepMode,
          activeThumbColor: const Color(0xFF22D3EE),
          tileColor: const Color(0xFF1A1F30),
          shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(14)),
          onChanged: (_) => widget.onToggleSleep(),
        ),
        if (widget.characterProfile != null && widget.onUpdateCharacter != null) ...[
          const SizedBox(height: 16),
          Container(
            padding: const EdgeInsets.all(16),
            decoration: BoxDecoration(
              color: const Color(0xFF1A1F30),
              borderRadius: BorderRadius.circular(16),
              border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Text(
                  'Living Character & Proactive Awareness',
                  style: TextStyle(color: Colors.white, fontSize: 15, fontWeight: FontWeight.w600),
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _charNameController,
                        style: const TextStyle(color: Colors.white, fontSize: 13),
                        decoration: InputDecoration(
                          labelText: 'Companion Name',
                          filled: true,
                          fillColor: const Color(0xFF121624),
                          border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                        ),
                      ),
                    ),
                    const SizedBox(width: 10),
                    ElevatedButton(
                      onPressed: () {
                        final name = _charNameController.text.trim();
                        if (name.isNotEmpty) {
                          widget.onUpdateCharacter!({'name': name});
                        }
                      },
                      style: ElevatedButton.styleFrom(backgroundColor: const Color(0xFF8B5CF6), foregroundColor: Colors.white),
                      child: const Text('Save Name'),
                    ),
                  ],
                ),
                const SizedBox(height: 10),
                SwitchListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Proactive Unprompted Friend Check-ins', style: TextStyle(color: Colors.white, fontSize: 13)),
                  subtitle: Text('Speaks automatically when tasks finish or break alerts trigger (respects mute/quiet)', style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5)),
                  value: widget.characterProfile!.proactiveEnabled,
                  onChanged: (v) => widget.onUpdateCharacter!({'proactive_enabled': v}),
                ),
                SwitchListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Full Workstation Activity Awareness', style: TextStyle(color: Colors.white, fontSize: 13)),
                  subtitle: Text('Tracks active session hours, app category, battery & CPU locally', style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5)),
                  value: widget.characterProfile!.awarenessEnabled,
                  onChanged: (v) => widget.onUpdateCharacter!({'awareness_enabled': v}),
                ),
                SwitchListTile(
                  dense: true,
                  contentPadding: EdgeInsets.zero,
                  title: const Text('Camera Snapshot Check-ins (Opt-In)', style: TextStyle(color: Colors.white, fontSize: 13)),
                  subtitle: Text('Disabled by default; all OS power/close actions always require your approval', style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5)),
                  value: widget.characterProfile!.cameraAwarenessEnabled,
                  onChanged: (v) => widget.onUpdateCharacter!({'camera_awareness_enabled': v}),
                ),
                const SizedBox(height: 8),
                Container(
                  width: double.infinity,
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: const Color(0xFF121624),
                    borderRadius: BorderRadius.circular(10),
                    border: Border.all(color: const Color(0xFF8B5CF6).withValues(alpha: 0.3)),
                  ),
                  child: Text(
                    'Companion Bond: ${(widget.characterProfile!.bondLevel * 100).round()}% • '
                    '${widget.characterProfile!.interactionCount} chats'
                    '${widget.characterProfile!.adaptedTraits.isNotEmpty ? " • Mirroring: ${widget.characterProfile!.adaptedTraits.join(', ')}" : ""}',
                    style: const TextStyle(color: Color(0xFFC084FC), fontSize: 11.5),
                  ),
                ),
              ],
            ),
          ),
        ],
        const SizedBox(height: 16),
        _buildColdIndexerCard(),
      ],
    );
  }

  Widget _buildColdIndexerCard() {
    final stats = _indexStats ?? const FileIndexStatsItem();
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF1A1F30),
        borderRadius: BorderRadius.circular(16),
        border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  'Cold File Indexer & Drives',
                  style: TextStyle(color: Colors.white, fontSize: 15, fontWeight: FontWeight.w600),
                ),
              ),
              IconButton(
                icon: const Icon(Icons.refresh, size: 18, color: Colors.cyanAccent),
                tooltip: 'Refresh indexer stats',
                onPressed: _updatingIndex ? null : _loadIndexStats,
              ),
              ElevatedButton.icon(
                onPressed: _updatingIndex ? null : () => _patchIndexConfig({'trigger_rescan': true}),
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF0891B2),
                  foregroundColor: Colors.white,
                  padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                ),
                icon: const Icon(Icons.youtube_searched_for, size: 15),
                label: Text(stats.rescanRequested ? 'Rescan Queued' : 'Rescan Now', style: const TextStyle(fontSize: 12)),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 8,
            runSpacing: 6,
            children: [
              _IndexMetricBadge(label: 'Files', value: '${stats.totalFiles}', color: const Color(0xFF22D3EE)),
              _IndexMetricBadge(label: 'Chunks', value: '${stats.totalChunks}', color: const Color(0xFFA78BFA)),
              _IndexMetricBadge(label: 'Vectors', value: '${stats.cloudEmbeddedChunks}', color: Colors.tealAccent),
              _IndexMetricBadge(label: 'Pending', value: '${stats.pendingCloudChunks}', color: Colors.amberAccent),
              if (stats.drives.isNotEmpty)
                _IndexMetricBadge(label: 'Drives', value: stats.drives.join(', '), color: Colors.lightBlueAccent),
            ],
          ),
          const SizedBox(height: 8),
          SwitchListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: const Text('Pause Background Indexing', style: TextStyle(color: Colors.white, fontSize: 13)),
            subtitle: Text('Temporarily pauses cold disk scanning and embedding queue', style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5)),
            value: stats.paused,
            activeThumbColor: Colors.amberAccent,
            onChanged: _updatingIndex ? null : (v) => _patchIndexConfig({'paused': v}),
          ),
          SwitchListTile(
            dense: true,
            contentPadding: EdgeInsets.zero,
            title: const Text('Quota-Safe Cloud Embeddings', style: TextStyle(color: Colors.white, fontSize: 13)),
            subtitle: Text('Enriches documents with 768d Gemini vectors at low RPM/RPD caps', style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5)),
            value: stats.onlineEmbeddingEnabled,
            activeThumbColor: const Color(0xFF22D3EE),
            onChanged: _updatingIndex ? null : (v) => _patchIndexConfig({'online_embedding_enabled': v}),
          ),
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _includePathController,
                  style: const TextStyle(color: Colors.white, fontSize: 12.5),
                  decoration: InputDecoration(
                    hintText: 'Include folder/drive (e.g. D:\\Media)',
                    hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 12),
                    filled: true,
                    fillColor: const Color(0xFF121624),
                    isDense: true,
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: BorderSide.none),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              ElevatedButton(
                onPressed: _updatingIndex
                    ? null
                    : () {
                        final p = _includePathController.text.trim();
                        if (p.isNotEmpty && !stats.includePaths.contains(p)) {
                          _includePathController.clear();
                          _patchIndexConfig({'include_paths': [...stats.includePaths, p]});
                        }
                      },
                style: ElevatedButton.styleFrom(backgroundColor: const Color(0xFF8B5CF6), foregroundColor: Colors.white),
                child: const Text('Include', style: TextStyle(fontSize: 12)),
              ),
            ],
          ),
          if (stats.includePaths.isNotEmpty) ...[
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 4,
              children: stats.includePaths
                  .map(
                    (p) => Chip(
                      label: Text(p, style: const TextStyle(color: Colors.white, fontSize: 11)),
                      backgroundColor: const Color(0xFF121624),
                      deleteIconColor: Colors.grey.shade400,
                      onDeleted: _updatingIndex
                          ? null
                          : () => _patchIndexConfig({
                                'include_paths': stats.includePaths.where((x) => x != p).toList(),
                              }),
                    ),
                  )
                  .toList(),
            ),
          ],
          const SizedBox(height: 8),
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _excludePathController,
                  style: const TextStyle(color: Colors.white, fontSize: 12.5),
                  decoration: InputDecoration(
                    hintText: 'Exclude folder/pattern (e.g. D:\\Backups)',
                    hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 12),
                    filled: true,
                    fillColor: const Color(0xFF121624),
                    isDense: true,
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(10), borderSide: BorderSide.none),
                  ),
                ),
              ),
              const SizedBox(width: 8),
              ElevatedButton(
                onPressed: _updatingIndex
                    ? null
                    : () {
                        final p = _excludePathController.text.trim();
                        if (p.isNotEmpty && !stats.excludePaths.contains(p)) {
                          _excludePathController.clear();
                          _patchIndexConfig({'exclude_paths': [...stats.excludePaths, p]});
                        }
                      },
                style: ElevatedButton.styleFrom(backgroundColor: const Color(0xFF334155), foregroundColor: Colors.white),
                child: const Text('Exclude', style: TextStyle(fontSize: 12)),
              ),
            ],
          ),
          if (stats.excludePaths.isNotEmpty) ...[
            const SizedBox(height: 6),
            Wrap(
              spacing: 6,
              runSpacing: 4,
              children: stats.excludePaths
                  .map(
                    (p) => Chip(
                      label: Text(p, style: const TextStyle(color: Colors.white70, fontSize: 11)),
                      backgroundColor: const Color(0xFF121624),
                      deleteIconColor: Colors.grey.shade400,
                      onDeleted: _updatingIndex
                          ? null
                          : () => _patchIndexConfig({
                                'exclude_paths': stats.excludePaths.where((x) => x != p).toList(),
                              }),
                    ),
                  )
                  .toList(),
            ),
          ],
        ],
      ),
    );
  }
}

class _IndexMetricBadge extends StatelessWidget {
  final String label;
  final String value;
  final Color color;

  const _IndexMetricBadge({required this.label, required this.value, required this.color});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
      decoration: BoxDecoration(
        color: color.withValues(alpha: 0.12),
        borderRadius: BorderRadius.circular(8),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Text(
        '$label: $value',
        style: TextStyle(color: color, fontSize: 11.5, fontWeight: FontWeight.w600),
      ),
    );
  }
}

class _SectionTitle extends StatelessWidget {
  final String title;
  final Color color;

  const _SectionTitle({required this.title, required this.color});

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.only(bottom: 10),
      child: Text(
        title.toUpperCase(),
        style: TextStyle(
          color: color,
          fontSize: 11.5,
          fontWeight: FontWeight.bold,
          letterSpacing: 1.1,
        ),
      ),
    );
  }
}

class _EmptyStateBox extends StatelessWidget {
  final String message;

  const _EmptyStateBox({required this.message});

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: const Color(0xFF161A29),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
      ),
      child: Text(message, style: TextStyle(color: Colors.grey.shade500, fontSize: 12.5)),
    );
  }
}

class _ActionPillButton extends StatelessWidget {
  final IconData icon;
  final String label;
  final Color color;
  final VoidCallback onTap;

  const _ActionPillButton({
    required this.icon,
    required this.label,
    required this.color,
    required this.onTap,
  });

  @override
  Widget build(BuildContext context) {
    return ElevatedButton.icon(
      onPressed: onTap,
      style: ElevatedButton.styleFrom(
        backgroundColor: color.withValues(alpha: 0.16),
        foregroundColor: Colors.white,
        side: BorderSide(color: color.withValues(alpha: 0.45)),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(12)),
        padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      ),
      icon: Icon(icon, size: 17, color: color),
      label: Text(label, style: const TextStyle(fontSize: 12.5)),
    );
  }
}

class _ServiceHealthChip extends StatelessWidget {
  final String name;
  final String status;
  final double latencyMs;

  const _ServiceHealthChip({
    required this.name,
    required this.status,
    required this.latencyMs,
  });

  @override
  Widget build(BuildContext context) {
    final isOnline = status == 'online';
    final color = isOnline ? const Color(0xFF34D399) : Colors.redAccent;
    return Container(
      width: 195,
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: const Color(0xFF1A1F30),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: color.withValues(alpha: 0.35)),
      ),
      child: Row(
        children: [
          Container(width: 9, height: 9, decoration: BoxDecoration(shape: BoxShape.circle, color: color)),
          const SizedBox(width: 9),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(name, style: const TextStyle(color: Colors.white, fontSize: 12.5, fontWeight: FontWeight.w600)),
                Text(
                  isOnline ? '${latencyMs.toStringAsFixed(0)} ms' : status.toUpperCase(),
                  style: TextStyle(color: color, fontSize: 11),
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _MetricCol extends StatelessWidget {
  final String label;
  final String value;

  const _MetricCol({required this.label, required this.value});

  @override
  Widget build(BuildContext context) {
    return Column(
      children: [
        Text(label, style: TextStyle(color: Colors.grey.shade400, fontSize: 11)),
        const SizedBox(height: 4),
        Text(value, style: const TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold)),
      ],
    );
  }
}
