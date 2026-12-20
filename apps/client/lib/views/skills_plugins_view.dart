import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';

class SkillsPluginsView extends StatefulWidget {
  final VoidCallback? onRefreshAll;

  const SkillsPluginsView({super.key, this.onRefreshAll});

  @override
  State<SkillsPluginsView> createState() => _SkillsPluginsViewState();
}

class _SkillsPluginsViewState extends State<SkillsPluginsView> {
  int _section = 0; // 0=Skills, 1=Plugins, 2=Undo, 3=Engines & Cron
  bool _loading = false;
  bool _undoing = false;
  List<Map<String, dynamic>> _skills = [];
  List<Map<String, dynamic>> _plugins = [];
  List<Map<String, dynamic>> _undoHistory = [];
  List<Map<String, dynamic>> _cronJobs = [];
  Map<String, dynamic>? _engines;
  Map<String, dynamic>? _monitor;

  @override
  void initState() {
    super.initState();
    _loadAll();
  }

  Future<void> _loadAll() async {
    setState(() => _loading = true);
    final results = await Future.wait<dynamic>([
      apiService.listSkills(),
      apiService.listPlugins(),
      apiService.getUndoHistory(),
      apiService.getEnginesStatus(),
      apiService.getMonitorStatus(),
      apiService.listCronJobs(),
    ]);
    if (!mounted) return;
    setState(() {
      _skills = results[0] as List<Map<String, dynamic>>;
      _plugins = results[1] as List<Map<String, dynamic>>;
      _undoHistory = results[2] as List<Map<String, dynamic>>;
      _engines = results[3] as Map<String, dynamic>?;
      _monitor = results[4] as Map<String, dynamic>?;
      _cronJobs = results[5] as List<Map<String, dynamic>>;
      _loading = false;
    });
  }

  Future<void> _inspectSkill(String name) async {
    final detail = await apiService.getSkillDetail(name);
    if (!mounted || detail == null) return;
    showDialog<void>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: const Color(0xFF141826),
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
        title: Text(
          'Skill: ${detail['name'] ?? name}',
          style: const TextStyle(color: Colors.white, fontSize: 16, fontWeight: FontWeight.bold),
        ),
        content: SizedBox(
          width: 620,
          height: 380,
          child: SingleChildScrollView(
            child: SelectableText(
              (detail['instructions_markdown'] ?? detail['instructions'] ?? detail['description'] ?? '').toString(),
              style: TextStyle(color: Colors.grey.shade200, fontSize: 12.5, height: 1.45),
            ),
          ),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.of(ctx).pop(), child: const Text('Close')),
        ],
      ),
    );
  }

  Future<void> _handleUndoLast() async {
    setState(() => _undoing = true);
    final res = await apiService.triggerUndoLast();
    if (!mounted) return;
    setState(() => _undoing = false);
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(
          res != null
              ? 'Dispatched undo_last task to Windows Agent.'
              : 'Failed to dispatch undo_last task.',
        ),
      ),
    );
    await _loadAll();
    widget.onRefreshAll?.call();
  }

  Future<void> _openAddCronDialog() async {
    final nameCtrl = TextEditingController();
    final exprCtrl = TextEditingController(text: '0 9 * * *');
    final msgCtrl = TextEditingController();
    String actionType = 'proactive_note';

    await showDialog<void>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setDlg) => AlertDialog(
          backgroundColor: const Color(0xFF141826),
          title: const Text('New Persistent Cron Routine', style: TextStyle(color: Colors.white, fontSize: 16)),
          content: SizedBox(
            width: 380,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: nameCtrl,
                  style: const TextStyle(color: Colors.white),
                  decoration: const InputDecoration(labelText: 'Routine Name'),
                ),
                TextField(
                  controller: exprCtrl,
                  style: const TextStyle(color: Colors.white),
                  decoration: const InputDecoration(labelText: 'Cron (UTC: min hr dom mon dow)'),
                ),
                const SizedBox(height: 8),
                DropdownButtonFormField<String>(
                  initialValue: actionType,
                  dropdownColor: const Color(0xFF1A1F30),
                  items: const [
                    DropdownMenuItem(value: 'proactive_note', child: Text('Proactive Note')),
                    DropdownMenuItem(value: 'daily_digest', child: Text('Daily Digest')),
                    DropdownMenuItem(value: 'memory_consolidate', child: Text('Memory Consolidate')),
                  ],
                  onChanged: (v) => setDlg(() => actionType = v ?? 'proactive_note'),
                  decoration: const InputDecoration(labelText: 'Action Type'),
                ),
                TextField(
                  controller: msgCtrl,
                  style: const TextStyle(color: Colors.white),
                  decoration: const InputDecoration(labelText: 'Message / Prompt (optional)'),
                ),
              ],
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.of(ctx).pop(), child: const Text('Cancel')),
            FilledButton(
              onPressed: () async {
                final name = nameCtrl.text.trim();
                final expr = exprCtrl.text.trim();
                if (name.isEmpty || expr.isEmpty) return;
                await apiService.createCronJob({
                  'name': name,
                  'cron_expression': expr,
                  'action_type': actionType,
                  'payload': {'message': msgCtrl.text.trim()},
                  'enabled': true,
                });
                if (ctx.mounted) Navigator.of(ctx).pop();
                await _loadAll();
              },
              child: const Text('Save'),
            ),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.all(18),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Wrap(
                  spacing: 8,
                  runSpacing: 6,
                  children: [
                    _tabChip(0, 'Skills (${_skills.length})', Icons.auto_awesome_outlined),
                    _tabChip(1, 'Plugins (${_plugins.length})', Icons.extension_outlined),
                    _tabChip(2, 'Undo Stack (${_undoHistory.length})', Icons.undo_rounded),
                    _tabChip(3, 'Engines & Cron', Icons.speed_rounded),
                  ],
                ),
              ),
              OutlinedButton.icon(
                onPressed: _loading ? null : _loadAll,
                icon: const Icon(Icons.refresh_rounded, size: 15),
                label: const Text('Refresh', style: TextStyle(fontSize: 12)),
              ),
            ],
          ),
          const SizedBox(height: 14),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : _buildSectionBody(),
          ),
        ],
      ),
    );
  }

  Widget _tabChip(int idx, String label, IconData icon) {
    final active = _section == idx;
    return ChoiceChip(
      avatar: Icon(icon, size: 15, color: active ? const Color(0xFF22D3EE) : Colors.grey.shade400),
      label: Text(label, style: const TextStyle(fontSize: 12)),
      selected: active,
      selectedColor: const Color(0xFF8B5CF6).withValues(alpha: 0.28),
      onSelected: (_) => setState(() => _section = idx),
    );
  }

  Widget _buildSectionBody() {
    switch (_section) {
      case 0:
        return _buildSkillsList();
      case 1:
        return _buildPluginsList();
      case 2:
        return _buildUndoSection();
      default:
        return _buildEnginesAndCron();
    }
  }

  Widget _buildSkillsList() {
    if (_skills.isEmpty) {
      return Center(
        child: Text(
          'No agentskills.io skills discovered yet. Place SKILL.md folders under skills/.',
          style: TextStyle(color: Colors.grey.shade400, fontSize: 13),
        ),
      );
    }
    return GridView.builder(
      gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
        maxCrossAxisExtent: 320,
        mainAxisSpacing: 10,
        crossAxisSpacing: 10,
        childAspectRatio: 1.55,
      ),
      itemCount: _skills.length,
      itemBuilder: (context, idx) {
        final s = _skills[idx];
        final name = (s['name'] ?? 'skill').toString();
        final desc = (s['description'] ?? '').toString();
        return InkWell(
          borderRadius: BorderRadius.circular(14),
          onTap: () => _inspectSkill(name),
          child: Container(
            padding: const EdgeInsets.all(14),
            decoration: BoxDecoration(
              color: const Color(0xFF1A1F30),
              borderRadius: BorderRadius.circular(14),
              border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
            ),
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Row(
                  children: [
                    const Icon(Icons.auto_awesome_rounded, color: Color(0xFFC084FC), size: 18),
                    const SizedBox(width: 8),
                    Expanded(
                      child: Text(
                        name,
                        style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 13.5),
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                  ],
                ),
                const SizedBox(height: 8),
                Expanded(
                  child: Text(
                    desc,
                    style: TextStyle(color: Colors.grey.shade300, fontSize: 12, height: 1.35),
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
                Text(
                  'Tap to inspect SKILL.md →',
                  style: TextStyle(color: const Color(0xFF22D3EE).withValues(alpha: 0.9), fontSize: 11),
                ),
              ],
            ),
          ),
        );
      },
    );
  }

  Widget _buildPluginsList() {
    if (_plugins.isEmpty) {
      return Center(
        child: Text(
          'No sandboxed plugins installed under agents/windows-agent/plugins/.',
          style: TextStyle(color: Colors.grey.shade400, fontSize: 13),
        ),
      );
    }
    return ListView.separated(
      itemCount: _plugins.length,
      separatorBuilder: (_, _) => const SizedBox(height: 8),
      itemBuilder: (context, idx) {
        final p = _plugins[idx];
        final perms = (p['permissions'] as List<dynamic>?)?.join(', ') ?? '';
        return Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: const Color(0xFF1A1F30),
            borderRadius: BorderRadius.circular(12),
            border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
          ),
          child: Row(
            children: [
              const Icon(Icons.extension_rounded, color: Color(0xFF34D399), size: 22),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      '${p['name']} v${p['version'] ?? '0.1.0'}',
                      style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 13.5),
                    ),
                    const SizedBox(height: 2),
                    Text(
                      (p['description'] ?? 'Sandboxed plugin').toString(),
                      style: TextStyle(color: Colors.grey.shade400, fontSize: 12),
                    ),
                    if (perms.isNotEmpty)
                      Padding(
                        padding: const EdgeInsets.only(top: 4),
                        child: Text('Permissions: $perms', style: const TextStyle(color: Colors.amberAccent, fontSize: 10.5)),
                      ),
                  ],
                ),
              ),
              Text('timeout ${p['timeout_s'] ?? 5}s', style: TextStyle(color: Colors.grey.shade500, fontSize: 11)),
            ],
          ),
        );
      },
    );
  }

  Widget _buildUndoSection() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: const Color(0xFF1A1F30),
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: Colors.amberAccent.withValues(alpha: 0.3)),
          ),
          child: Row(
            children: [
              const Icon(Icons.history_rounded, color: Colors.amberAccent, size: 22),
              const SizedBox(width: 12),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    const Text(
                      'Persistent SQLite WAL Undo Stack',
                      style: TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 13.5),
                    ),
                    Text(
                      'Reverts the latest reversible file move, rename, folder create, or organize action safely.',
                      style: TextStyle(color: Colors.grey.shade400, fontSize: 11.5),
                    ),
                  ],
                ),
              ),
              const SizedBox(width: 10),
              FilledButton.icon(
                onPressed: _undoing ? null : _handleUndoLast,
                icon: const Icon(Icons.undo_rounded, size: 16),
                label: Text(_undoing ? 'Dispatching...' : 'Undo Last Action'),
                style: FilledButton.styleFrom(backgroundColor: const Color(0xFFD97706)),
              ),
            ],
          ),
        ),
        const SizedBox(height: 12),
        Expanded(
          child: _undoHistory.isEmpty
              ? Center(
                  child: Text('No reversible file actions recorded yet.', style: TextStyle(color: Colors.grey.shade500)),
                )
              : ListView.separated(
                  itemCount: _undoHistory.length,
                  separatorBuilder: (_, _) => const SizedBox(height: 6),
                  itemBuilder: (context, idx) {
                    final item = _undoHistory[idx];
                    return Container(
                      padding: const EdgeInsets.all(12),
                      decoration: BoxDecoration(
                        color: const Color(0xFF171B2A),
                        borderRadius: BorderRadius.circular(10),
                        border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
                      ),
                      child: Row(
                        children: [
                          Icon(
                            item['action'] == 'undo_last' ? Icons.undo_rounded : Icons.swap_horiz_rounded,
                            color: item['action'] == 'undo_last' ? Colors.amberAccent : const Color(0xFF22D3EE),
                            size: 18,
                          ),
                          const SizedBox(width: 10),
                          Expanded(
                            child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Text(
                                  (item['title'] ?? item['action'] ?? 'Action').toString(),
                                  style: const TextStyle(color: Colors.white, fontSize: 12.5, fontWeight: FontWeight.w500),
                                ),
                                if ((item['result_summary'] ?? '').toString().isNotEmpty)
                                  Text(
                                    item['result_summary'].toString(),
                                    style: TextStyle(color: Colors.grey.shade400, fontSize: 11),
                                    maxLines: 2,
                                    overflow: TextOverflow.ellipsis,
                                  ),
                              ],
                            ),
                          ),
                          Text(
                            (item['status'] ?? '').toString().toUpperCase(),
                            style: TextStyle(color: Colors.grey.shade300, fontSize: 10.5, fontWeight: FontWeight.w600),
                          ),
                        ],
                      ),
                    );
                  },
                ),
        ),
      ],
    );
  }

  Widget _buildEnginesAndCron() {
    final providers = (_engines?['engines'] as List<dynamic>?) ?? [];
    final alerts = (_monitor?['alerts'] as List<dynamic>?) ?? [];
    final rolling = (_monitor?['rolling_summary'] ?? '').toString();

    return ListView(
      children: [
        // Hybrid Model Router
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: const Color(0xFF1A1F30),
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text(
                'Hybrid Model Router Telemetry',
                style: TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 14),
              ),
              const SizedBox(height: 8),
              if (providers.isEmpty)
                Text('No engine telemetry recorded yet.', style: TextStyle(color: Colors.grey.shade400, fontSize: 12))
              else
                Wrap(
                  spacing: 8,
                  runSpacing: 8,
                  children: providers.map((p) {
                    final m = p as Map<String, dynamic>;
                    final ok = m['healthy'] == true && m['in_cooldown'] != true;
                    return Container(
                      padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 6),
                      decoration: BoxDecoration(
                        color: (ok ? const Color(0xFF34D399) : Colors.redAccent).withValues(alpha: 0.14),
                        borderRadius: BorderRadius.circular(10),
                      ),
                      child: Text(
                        '${m['name']} • ${m['avg_latency_ms'] ?? 0}ms • ${((m['success_rate'] ?? 1.0) * 100).round()}%',
                        style: TextStyle(color: ok ? const Color(0xFF34D399) : Colors.redAccent, fontSize: 11.5),
                      ),
                    );
                  }).toList(),
                ),
            ],
          ),
        ),
        const SizedBox(height: 12),

        // Monitor Operative
        Container(
          padding: const EdgeInsets.all(14),
          decoration: BoxDecoration(
            color: const Color(0xFF1A1F30),
            borderRadius: BorderRadius.circular(14),
            border: Border.all(color: Colors.white.withValues(alpha: 0.08)),
          ),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(
                'Monitor Operative (${_monitor?['total_ticks'] ?? 0} ticks)',
                style: const TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 14),
              ),
              const SizedBox(height: 6),
              if (alerts.isNotEmpty)
                ...alerts.map((a) => Text('• $a', style: const TextStyle(color: Colors.amberAccent, fontSize: 12))),
              if (rolling.isNotEmpty)
                Padding(
                  padding: const EdgeInsets.only(top: 6),
                  child: Text(rolling, style: TextStyle(color: Colors.grey.shade300, fontSize: 11.5)),
                )
              else if (alerts.isEmpty)
                Text('System nominal — no active alerts.', style: TextStyle(color: Colors.grey.shade400, fontSize: 12)),
            ],
          ),
        ),
        const SizedBox(height: 12),

        // Persistent Cron Routines
        Row(
          children: [
            const Expanded(
              child: Text(
                'Persistent Cron Routines (SQLite WAL)',
                style: TextStyle(color: Colors.white, fontWeight: FontWeight.w600, fontSize: 14),
              ),
            ),
            FilledButton.icon(
              onPressed: _openAddCronDialog,
              icon: const Icon(Icons.add, size: 15),
              label: const Text('Add Routine', style: TextStyle(fontSize: 12)),
              style: FilledButton.styleFrom(backgroundColor: const Color(0xFF8B5CF6)),
            ),
          ],
        ),
        const SizedBox(height: 8),
        if (_cronJobs.isEmpty)
          Text('No scheduled cron routines configured.', style: TextStyle(color: Colors.grey.shade400, fontSize: 12))
        else
          ..._cronJobs.map((j) => Container(
                margin: const EdgeInsets.only(bottom: 8),
                padding: const EdgeInsets.all(12),
                decoration: BoxDecoration(
                  color: const Color(0xFF171B2A),
                  borderRadius: BorderRadius.circular(10),
                  border: Border.all(color: Colors.white.withValues(alpha: 0.06)),
                ),
                child: Row(
                  children: [
                    const Icon(Icons.schedule_rounded, color: Color(0xFF22D3EE), size: 18),
                    const SizedBox(width: 10),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            (j['name'] ?? 'Routine').toString(),
                            style: const TextStyle(color: Colors.white, fontSize: 13, fontWeight: FontWeight.w500),
                          ),
                          Text(
                            '${j['cron_expression']} • ${j['action_type']}',
                            style: TextStyle(color: Colors.grey.shade400, fontSize: 11),
                          ),
                        ],
                      ),
                    ),
                    IconButton(
                      onPressed: () async {
                        await apiService.deleteCronJob((j['id'] ?? '').toString());
                        await _loadAll();
                      },
                      icon: const Icon(Icons.delete_outline_rounded, color: Colors.redAccent, size: 18),
                    ),
                  ],
                ),
              )),
      ],
    );
  }
}
