import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/approval.dart';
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
  final bool isResolvingApproval;
  final Function(ApprovalItem, bool) onResolveApproval;
  final ValueChanged<String> onDismissReminder;
  final VoidCallback onOpenNewReminder;
  final ValueChanged<String> onDispatchCommand;

  const WorkspacesTasksView({
    super.key,
    required this.tasks,
    required this.pendingApprovals,
    required this.reminders,
    required this.isResolvingApproval,
    required this.onResolveApproval,
    required this.onDismissReminder,
    required this.onOpenNewReminder,
    required this.onDispatchCommand,
  });

  @override
  State<WorkspacesTasksView> createState() => _WorkspacesTasksViewState();
}

class _WorkspacesTasksViewState extends State<WorkspacesTasksView> {
  String _statusFilter = 'all';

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

        // Tasks Header & Filter Chips
        Row(
          children: [
            Expanded(
              child: _SectionTitle(
                title: 'Tasks (${filteredTasks.length})',
                color: const Color(0xFF22D3EE),
              ),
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
          ...filteredTasks.map((t) => TaskCard(task: t)),
      ],
    );
  }
}

class MemoryKnowledgeView extends StatefulWidget {
  final List<MemoryEntryItem> memories;
  final VoidCallback onRefreshMemories;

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
  String _activeTabFilter = 'all'; // all, working, short_term, long_term, archival, events
  bool _isSaving = false;
  bool _isSearching = false;
  bool _isConsolidating = false;
  List<MemoryEntryItem>? _searchResults;
  MemoryStatsItem? _stats;
  List<MemoryEventItem> _events = [];

  @override
  void initState() {
    super.initState();
    _loadTelemetry();
  }

  @override
  void didUpdateWidget(covariant MemoryKnowledgeView oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (oldWidget.memories.length != widget.memories.length) {
      _loadTelemetry();
    }
  }

  Future<void> _loadTelemetry() async {
    final results = await Future.wait([
      apiService.getMemoryStats(),
      apiService.getMemoryEvents(limit: 30),
    ]);
    if (!mounted) return;
    setState(() {
      _stats = results[0] as MemoryStatsItem?;
      _events = results[1] as List<MemoryEventItem>;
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
      widget.onRefreshMemories();
      _loadTelemetry();
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('Saved to ${created.tier.replaceAll('_', ' ').toUpperCase()} memory.'),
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
    setState(() => _isConsolidating = false);
    widget.onRefreshMemories();
    _loadTelemetry();
    if (res != null) {
      final promoted = res['promoted_to_long_term'] ?? 0;
      final archived = res['archived_count'] ?? 0;
      final deduped = res['deduplicated_count'] ?? 0;
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text('AI Memory Consolidated: $promoted promoted to Long-Term, $archived archived, $deduped merged.'),
          backgroundColor: const Color(0xFF6366F1),
        ),
      );
    }
  }

  Future<void> _promoteToLongTerm(MemoryEntryItem item) async {
    final updated = await apiService.updateMemory(item.id, tier: 'long_term', archived: false);
    if (updated != null && mounted) {
      widget.onRefreshMemories();
      _loadTelemetry();
    }
  }

  Future<void> _toggleArchive(MemoryEntryItem item) async {
    final nextArchive = !(item.archived || item.tier == 'archival');
    final updated = await apiService.updateMemory(
      item.id,
      tier: nextArchive ? 'archival' : 'short_term',
      archived: nextArchive,
    );
    if (updated != null && mounted) {
      widget.onRefreshMemories();
      _loadTelemetry();
    }
  }

  Future<void> _deleteMemory(MemoryEntryItem item) async {
    final ok = await apiService.deleteMemory(item.id);
    if (ok && mounted) {
      widget.onRefreshMemories();
      _loadTelemetry();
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
    if (archived || tier == 'archival') return 'ARCHIVAL';
    switch (tier) {
      case 'working':
        return 'WORKING';
      case 'short_term':
        return 'SHORT-TERM';
      case 'long_term':
      default:
        return 'LONG-TERM';
    }
  }

  @override
  Widget build(BuildContext context) {
    final baseList = _searchResults ?? widget.memories;
    final displayed = baseList.where((m) {
      if (_activeTabFilter == 'all' || _activeTabFilter == 'events') return true;
      if (_activeTabFilter == 'archival') return m.archived || m.tier == 'archival';
      return !m.archived && m.tier == _activeTabFilter;
    }).toList();

    final workingCount = _stats?.working ?? widget.memories.where((m) => !m.archived && m.tier == 'working').length;
    final stmCount = _stats?.shortTerm ?? widget.memories.where((m) => !m.archived && m.tier == 'short_term').length;
    final ltmCount = _stats?.longTerm ?? widget.memories.where((m) => !m.archived && m.tier == 'long_term').length;
    final archivalCount = _stats?.archival ?? widget.memories.where((m) => m.archived || m.tier == 'archival').length;

    return ListView(
      padding: const EdgeInsets.all(18),
      children: [
        // Cognitive Memory Tier Overview Banner
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            gradient: const LinearGradient(
              colors: [Color(0xFF192038), Color(0xFF1E1B3A)],
            ),
            borderRadius: BorderRadius.circular(16),
            border: Border.all(color: const Color(0xFF8B5CF6).withValues(alpha: 0.35)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  const Icon(Icons.psychology_rounded, color: Color(0xFFC084FC), size: 20),
                  const SizedBox(width: 8),
                  const Expanded(
                    child: Text(
                      'Cognitive AI Memory Architecture',
                      style: TextStyle(color: Colors.white, fontSize: 14.5, fontWeight: FontWeight.w700),
                    ),
                  ),
                  if (_stats != null)
                    Container(
                      padding: const EdgeInsets.symmetric(horizontal: 8, vertical: 3),
                      decoration: BoxDecoration(
                        color: const Color(0xFF22D3EE).withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Text(
                        '${_stats!.backend.toUpperCase()} • ${_stats!.autoLearned} Learned • ${_stats!.totalRecalls} Recalls',
                        style: const TextStyle(color: Color(0xFF67E8F9), fontSize: 10.5, fontWeight: FontWeight.w600),
                      ),
                    ),
                  const SizedBox(width: 8),
                  OutlinedButton.icon(
                    onPressed: _isConsolidating ? null : _runConsolidation,
                    style: OutlinedButton.styleFrom(
                      foregroundColor: const Color(0xFFC084FC),
                      side: BorderSide(color: const Color(0xFFC084FC).withValues(alpha: 0.45)),
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      visualDensity: VisualDensity.compact,
                    ),
                    icon: _isConsolidating
                        ? const SizedBox(width: 13, height: 13, child: CircularProgressIndicator(strokeWidth: 2))
                        : const Icon(Icons.auto_fix_high_rounded, size: 15),
                    label: const Text('Consolidate AI', style: TextStyle(fontSize: 11.5)),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  _MemoryTierPill(
                    label: 'All (${widget.memories.length})',
                    selected: _activeTabFilter == 'all',
                    color: const Color(0xFFC084FC),
                    onTap: () => setState(() => _activeTabFilter = 'all'),
                  ),
                  _MemoryTierPill(
                    label: 'Working ($workingCount)',
                    selected: _activeTabFilter == 'working',
                    color: const Color(0xFF22D3EE),
                    onTap: () => setState(() => _activeTabFilter = 'working'),
                  ),
                  _MemoryTierPill(
                    label: 'Short-Term ($stmCount)',
                    selected: _activeTabFilter == 'short_term',
                    color: const Color(0xFFFBBF24),
                    onTap: () => setState(() => _activeTabFilter = 'short_term'),
                  ),
                  _MemoryTierPill(
                    label: 'Long-Term ($ltmCount)',
                    selected: _activeTabFilter == 'long_term',
                    color: const Color(0xFF34D399),
                    onTap: () => setState(() => _activeTabFilter = 'long_term'),
                  ),
                  _MemoryTierPill(
                    label: 'Archival ($archivalCount)',
                    selected: _activeTabFilter == 'archival',
                    color: const Color(0xFF94A3B8),
                    onTap: () => setState(() => _activeTabFilter = 'archival'),
                  ),
                  _MemoryTierPill(
                    label: 'AI Learning Log (${_events.length})',
                    selected: _activeTabFilter == 'events',
                    color: const Color(0xFFF472B6),
                    onTap: () {
                      setState(() => _activeTabFilter = 'events');
                      _loadTelemetry();
                    },
                  ),
                ],
              ),
            ],
          ),
        ),

        const SizedBox(height: 14),

        // Store Memory Card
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
                'Teach or Store Memory',
                style: TextStyle(color: Colors.white, fontSize: 14.5, fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 10),
              TextField(
                controller: _contentController,
                style: const TextStyle(color: Colors.white, fontSize: 13.5),
                maxLines: 2,
                decoration: InputDecoration(
                  hintText: 'e.g. "My resume PDFs are in Downloads/Documents" or "Always answer briefly in Banglish"',
                  hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 12.5),
                  filled: true,
                  fillColor: const Color(0xFF121624),
                  border: OutlineInputBorder(borderRadius: BorderRadius.circular(12), borderSide: BorderSide.none),
                ),
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 12,
                runSpacing: 8,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  DropdownButton<String>(
                    value: _selectedTier,
                    dropdownColor: const Color(0xFF1E2438),
                    style: const TextStyle(color: Colors.white, fontSize: 13),
                    items: const [
                      DropdownMenuItem(value: 'long_term', child: Text('Long-Term')),
                      DropdownMenuItem(value: 'short_term', child: Text('Short-Term')),
                      DropdownMenuItem(value: 'working', child: Text('Working')),
                      DropdownMenuItem(value: 'archival', child: Text('Archival')),
                    ],
                    onChanged: (v) {
                      if (v != null) setState(() => _selectedTier = v);
                    },
                  ),
                  DropdownButton<String>(
                    value: _selectedCategory,
                    dropdownColor: const Color(0xFF1E2438),
                    style: const TextStyle(color: Colors.white, fontSize: 13),
                    items: const [
                      DropdownMenuItem(value: 'preference', child: Text('Preference')),
                      DropdownMenuItem(value: 'fact', child: Text('Fact')),
                      DropdownMenuItem(value: 'procedural', child: Text('Procedural')),
                      DropdownMenuItem(value: 'reasoning', child: Text('Reasoning')),
                      DropdownMenuItem(value: 'episodic', child: Text('Episodic')),
                      DropdownMenuItem(value: 'note', child: Text('Note')),
                      DropdownMenuItem(value: 'context', child: Text('Context')),
                    ],
                    onChanged: (v) {
                      if (v != null) setState(() => _selectedCategory = v);
                    },
                  ),
                  ElevatedButton.icon(
                    onPressed: _isSaving ? null : _saveMemory,
                    style: ElevatedButton.styleFrom(
                      backgroundColor: const Color(0xFF8B5CF6),
                      foregroundColor: Colors.white,
                    ),
                    icon: _isSaving
                        ? const SizedBox(width: 14, height: 14, child: CircularProgressIndicator(strokeWidth: 2, color: Colors.white))
                        : const Icon(Icons.save_outlined, size: 16),
                    label: const Text('Save Memory'),
                  ),
                ],
              ),
            ],
          ),
        ),

        const SizedBox(height: 14),

        if (_activeTabFilter == 'events') ...[
          _SectionTitle(
            title: 'Autonomous AI Learning & Reasoning Log (${_events.length})',
            color: const Color(0xFFF472B6),
          ),
          if (_events.isEmpty)
            const _EmptyStateBox(message: 'No AI memory learning or consolidation events recorded yet.')
          else
            ..._events.map((ev) => Container(
                  margin: const EdgeInsets.only(bottom: 8),
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: const Color(0xFF171C2C),
                    borderRadius: BorderRadius.circular(12),
                    border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
                  ),
                  child: Row(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                        decoration: BoxDecoration(
                          color: const Color(0xFFF472B6).withValues(alpha: 0.16),
                          borderRadius: BorderRadius.circular(6),
                        ),
                        child: Text(
                          ev.eventType.toUpperCase(),
                          style: const TextStyle(color: Color(0xFFF472B6), fontSize: 10, fontWeight: FontWeight.bold),
                        ),
                      ),
                      const SizedBox(width: 10),
                      Expanded(
                        child: Text(ev.detail, style: const TextStyle(color: Colors.white, fontSize: 12.5)),
                      ),
                    ],
                  ),
                )),
        ] else ...[
          // Hybrid Recall Search Bar
          Row(
            children: [
              Expanded(
                child: TextField(
                  controller: _searchController,
                  style: const TextStyle(color: Colors.white, fontSize: 13.5),
                  decoration: InputDecoration(
                    hintText: 'Recall across Working, STM, LTM & Archival memory...',
                    hintStyle: TextStyle(color: Colors.grey.shade500, fontSize: 13),
                    prefixIcon: const Icon(Icons.search_rounded, color: Color(0xFFC084FC)),
                    suffixIcon: _searchController.text.isNotEmpty
                        ? IconButton(
                            icon: const Icon(Icons.clear, size: 18),
                            onPressed: () {
                              _searchController.clear();
                              setState(() => _searchResults = null);
                            },
                          )
                        : null,
                    filled: true,
                    fillColor: const Color(0xFF1A1F30),
                    border: OutlineInputBorder(borderRadius: BorderRadius.circular(14), borderSide: BorderSide.none),
                  ),
                  onSubmitted: (_) => _runSearch(),
                ),
              ),
              const SizedBox(width: 10),
              ElevatedButton(
                onPressed: _isSearching ? null : _runSearch,
                style: ElevatedButton.styleFrom(
                  backgroundColor: const Color(0xFF22D3EE),
                  foregroundColor: Colors.black,
                  padding: const EdgeInsets.symmetric(horizontal: 18, vertical: 14),
                ),
                child: Text(_isSearching ? '...' : 'Recall'),
              ),
            ],
          ),

          const SizedBox(height: 16),

          _SectionTitle(
            title: _searchResults != null
                ? 'Recalled Matches (${displayed.length})'
                : 'Stored Knowledge & Cognitive Memory (${displayed.length})',
            color: const Color(0xFFC084FC),
          ),

          if (displayed.isEmpty)
            const _EmptyStateBox(message: 'No memories stored in this tier yet. Chat naturally with Jarvis to auto-learn!')
          else
            ...displayed.map((m) {
              final tColor = _tierColor(m.tier, m.archived);
              final tLabel = _tierLabel(m.tier, m.archived);
              final isArchivedItem = m.archived || m.tier == 'archival';
              return Container(
                margin: const EdgeInsets.only(bottom: 10),
                padding: const EdgeInsets.all(14),
                decoration: BoxDecoration(
                  color: const Color(0xFF1A1F30),
                  borderRadius: BorderRadius.circular(14),
                  border: Border.all(color: tColor.withValues(alpha: 0.25)),
                ),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Row(
                      children: [
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                          decoration: BoxDecoration(
                            color: tColor.withValues(alpha: 0.18),
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Text(
                            tLabel,
                            style: TextStyle(color: tColor, fontSize: 10, fontWeight: FontWeight.bold),
                          ),
                        ),
                        const SizedBox(width: 6),
                        Container(
                          padding: const EdgeInsets.symmetric(horizontal: 7, vertical: 3),
                          decoration: BoxDecoration(
                            color: const Color(0xFF8B5CF6).withValues(alpha: 0.18),
                            borderRadius: BorderRadius.circular(6),
                          ),
                          child: Text(
                            m.category.toUpperCase(),
                            style: const TextStyle(color: Color(0xFFC084FC), fontSize: 10, fontWeight: FontWeight.bold),
                          ),
                        ),
                        const SizedBox(width: 6),
                        Text(
                          '• ${m.source.replaceAll('_', ' ')} • ${(m.importance * 100).round()}% imp',
                          style: TextStyle(color: Colors.grey.shade400, fontSize: 10.5),
                        ),
                        if (m.recallCount > 0) ...[
                          const SizedBox(width: 6),
                          Text(
                            '• Recalled ${m.recallCount}x',
                            style: const TextStyle(color: Color(0xFF67E8F9), fontSize: 10.5, fontWeight: FontWeight.w600),
                          ),
                        ],
                        const Spacer(),
                        if (m.similarity != null)
                          Text(
                            'Match ${(m.similarity! * 100).toStringAsFixed(0)}%',
                            style: const TextStyle(color: Color(0xFF34D399), fontSize: 11, fontWeight: FontWeight.bold),
                          ),
                      ],
                    ),
                    const SizedBox(height: 8),
                    Text(m.content, style: const TextStyle(color: Colors.white, fontSize: 13.5, height: 1.4)),
                    const SizedBox(height: 8),
                    Row(
                      children: [
                        if (m.tags.isNotEmpty)
                          Expanded(
                            child: Wrap(
                              spacing: 6,
                              children: m.tags
                                  .take(4)
                                  .map((t) => Text('#$t', style: TextStyle(color: Colors.grey.shade400, fontSize: 11)))
                                  .toList(),
                            ),
                          )
                        else
                          const Spacer(),
                        if (m.tier != 'long_term' || isArchivedItem)
                          TextButton.icon(
                            onPressed: () => _promoteToLongTerm(m),
                            style: TextButton.styleFrom(
                              foregroundColor: const Color(0xFF34D399),
                              visualDensity: VisualDensity.compact,
                            ),
                            icon: const Icon(Icons.upgrade_rounded, size: 15),
                            label: const Text('Promote LTM', style: TextStyle(fontSize: 11)),
                          ),
                        IconButton(
                          tooltip: isArchivedItem ? 'Restore to Short-Term' : 'Move to Archival',
                          icon: Icon(
                            isArchivedItem ? Icons.unarchive_outlined : Icons.archive_outlined,
                            size: 16,
                            color: Colors.grey.shade400,
                          ),
                          constraints: const BoxConstraints(minWidth: 30, minHeight: 30),
                          padding: EdgeInsets.zero,
                          onPressed: () => _toggleArchive(m),
                        ),
                        IconButton(
                          tooltip: 'Delete Memory',
                          icon: Icon(Icons.delete_outline_rounded, size: 16, color: Colors.redAccent.shade100),
                          constraints: const BoxConstraints(minWidth: 30, minHeight: 30),
                          padding: EdgeInsets.zero,
                          onPressed: () => _deleteMemory(m),
                        ),
                      ],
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

  const SettingsView({
    super.key,
    required this.isQuietMode,
    required this.isSleepMode,
    required this.onToggleQuiet,
    required this.onToggleSleep,
    required this.onRefreshAll,
  });

  @override
  State<SettingsView> createState() => _SettingsViewState();
}

class _SettingsViewState extends State<SettingsView> {
  late TextEditingController _gatewayController;
  String? _statusMsg;
  bool _testing = false;

  @override
  void initState() {
    super.initState();
    _gatewayController = TextEditingController(text: apiService.gatewayBaseUrl);
  }

  @override
  void dispose() {
    _gatewayController.dispose();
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
      ],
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
