import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/skills/skills_panel.dart';

class SkillsPluginsView extends StatefulWidget {
  final VoidCallback? onRefreshAll;

  const SkillsPluginsView({super.key, this.onRefreshAll});

  @override
  State<SkillsPluginsView> createState() => _SkillsPluginsViewState();
}

class _SkillsPluginsViewState extends State<SkillsPluginsView> {
  int _section = 0; // 0 skills, 1 plugins, 2 undo, 3 routines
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

  Future<void> _loadSkills() async {
    final skills = await apiService.listSkills();
    if (mounted) setState(() => _skills = skills);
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
              ? 'The last change is being undone.'
              : 'Undo did not start. Are the services running?',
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
          title: const Text('New routine'),
          content: SizedBox(
            width: 380,
            child: Column(
              mainAxisSize: MainAxisSize.min,
              children: [
                TextField(
                  controller: nameCtrl,
                  style: const TextStyle(color: HudColors.text),
                  decoration: const InputDecoration(labelText: 'Name'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: exprCtrl,
                  style: const TextStyle(color: HudColors.text),
                  decoration: const InputDecoration(
                    labelText: 'When (cron, in UTC)',
                    helperText: '0 9 * * * is every day at 9:00 UTC',
                  ),
                ),
                const SizedBox(height: 12),
                DropdownButtonFormField<String>(
                  initialValue: actionType,
                  dropdownColor: HudColors.panel,
                  items: const [
                    DropdownMenuItem(value: 'proactive_note', child: Text('Tell me something')),
                    DropdownMenuItem(value: 'daily_digest', child: Text('Sum up the day')),
                    DropdownMenuItem(value: 'memory_consolidate', child: Text('Tidy up the memory')),
                  ],
                  onChanged: (v) => setDlg(() => actionType = v ?? 'proactive_note'),
                  decoration: const InputDecoration(labelText: 'What to do'),
                ),
                const SizedBox(height: 12),
                TextField(
                  controller: msgCtrl,
                  style: const TextStyle(color: HudColors.text),
                  decoration: const InputDecoration(labelText: 'Message (optional)'),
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
      padding: const EdgeInsets.fromLTRB(20, 16, 20, 12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Expanded(
                child: Wrap(
                  spacing: 4,
                  runSpacing: 4,
                  children: [
                    for (final (i, label) in const ['Skills', 'Plugins', 'Undo', 'Routines'].indexed)
                      HudTab(label: label, selected: _section == i, onTap: () => setState(() => _section = i)),
                  ],
                ),
              ),
              HudIconButton(icon: Icons.refresh_rounded, tooltip: 'Refresh', onTap: _loading ? null : _loadAll),
            ],
          ),
          const SizedBox(height: 14),
          Expanded(
            child: _loading
                ? const Center(child: CircularProgressIndicator())
                : switch (_section) {
                    0 => SkillsPanel(request: apiService.plannerRequest, skills: _skills, onChanged: _loadSkills),
                    1 => _buildPlugins(),
                    2 => _buildUndo(),
                    _ => _buildRoutines(),
                  },
          ),
        ],
      ),
    );
  }

  Widget _buildPlugins() {
    if (_plugins.isEmpty) {
      return const HudEmpty(
        icon: Icons.extension_outlined,
        message: 'No plugins yet. Put one into agents/windows-agent/plugins and refresh.',
      );
    }
    return ListView(
      children: [
        for (final plugin in _plugins)
          HudCard(
            margin: const EdgeInsets.only(bottom: 8),
            child: Row(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                const Icon(Icons.extension_outlined, color: HudColors.teal, size: 20),
                const SizedBox(width: 12),
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text('${plugin['name']}', style: HudText.strong),
                      if ('${plugin['description'] ?? ''}'.isNotEmpty) Text('${plugin['description']}', style: HudText.body),
                      const SizedBox(height: 2),
                      Text(
                        [
                          'Version ${plugin['version'] ?? '0.1.0'}',
                          'stops after ${plugin['timeout_s'] ?? 5} s',
                          if ((plugin['permissions'] as List<dynamic>?)?.isNotEmpty ?? false)
                            'may use: ${(plugin['permissions'] as List<dynamic>).join(', ')}',
                        ].join(', '),
                        style: HudText.dim,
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

  Widget _buildUndo() {
    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        HudHeading(
          title: 'Changes to your files',
          detail: 'Moving, renaming, new folders and tidying up can be undone, the newest first',
          actions: [
            FilledButton.icon(
              onPressed: _undoing ? null : _handleUndoLast,
              icon: const Icon(Icons.undo_rounded, size: 18),
              label: Text(_undoing ? 'Undoing...' : 'Undo last'),
            ),
          ],
        ),
        const SizedBox(height: 12),
        Expanded(
          child: _undoHistory.isEmpty
              ? const HudEmpty(icon: Icons.undo_rounded, message: 'No changes to show.')
              : ListView(
                  children: [
                    for (final item in _undoHistory)
                      HudCard(
                        margin: const EdgeInsets.only(bottom: 8),
                        child: Row(
                          children: [
                            Icon(
                              item['action'] == 'undo_last' ? Icons.undo_rounded : Icons.drive_file_move_outlined,
                              color: HudColors.steel,
                              size: 20,
                            ),
                            const SizedBox(width: 12),
                            Expanded(
                              child: Column(
                                crossAxisAlignment: CrossAxisAlignment.start,
                                children: [
                                  Text('${item['title'] ?? item['action'] ?? 'Change'}', style: HudText.strong),
                                  if ('${item['result_summary'] ?? ''}'.isNotEmpty)
                                    Text(
                                      '${item['result_summary']}',
                                      style: HudText.dim,
                                      maxLines: 2,
                                      overflow: TextOverflow.ellipsis,
                                    ),
                                ],
                              ),
                            ),
                            const SizedBox(width: 8),
                            if ('${item['status'] ?? ''}'.isNotEmpty) HudBadge(_words('${item['status']}')),
                          ],
                        ),
                      ),
                  ],
                ),
        ),
      ],
    );
  }

  Widget _buildRoutines() {
    final engines = (_engines?['engines'] as List<dynamic>?) ?? [];
    final alerts = (_monitor?['alerts'] as List<dynamic>?) ?? [];
    final summary = '${_monitor?['rolling_summary'] ?? ''}';

    return ListView(
      children: [
        HudHeading(
          title: 'Routines',
          detail: 'Things that happen by themselves at a set time',
          actions: [
            FilledButton.icon(
              onPressed: _openAddCronDialog,
              icon: const Icon(Icons.add_rounded, size: 18),
              label: const Text('Add routine'),
            ),
          ],
        ),
        const SizedBox(height: 10),
        if (_cronJobs.isEmpty)
          const HudEmpty(icon: Icons.schedule_rounded, message: 'No routines yet.')
        else
          for (final job in _cronJobs)
            HudCard(
              margin: const EdgeInsets.only(bottom: 8),
              child: Row(
                children: [
                  const Icon(Icons.schedule_rounded, color: HudColors.teal, size: 20),
                  const SizedBox(width: 12),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text('${job['name'] ?? 'Routine'}', style: HudText.strong),
                        Text('${_words('${job['action_type'] ?? ''}')}, ${job['cron_expression']} (UTC)', style: HudText.dim),
                      ],
                    ),
                  ),
                  HudIconButton(
                    icon: Icons.delete_outline_rounded,
                    tooltip: 'Delete this routine',
                    onTap: () async {
                      await apiService.deleteCronJob((job['id'] ?? '').toString());
                      await _loadAll();
                    },
                  ),
                ],
              ),
            ),
        const SizedBox(height: 24),
        const HudHeading(title: 'AI services', detail: 'How fast they answer, and how often it works'),
        const SizedBox(height: 10),
        if (engines.isEmpty)
          const Text('No AI service was used yet.', style: HudText.dim)
        else
          HudGrid(
            minWidth: 230,
            children: [
              for (final engine in engines.cast<Map<String, dynamic>>())
                HudCard(
                  child: Row(
                    children: [
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text('${engine['name']}', maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong),
                            Text(
                              '${engine['avg_latency_ms'] ?? 0} ms, ${(((engine['success_rate'] as num?) ?? 1) * 100).round()}% worked',
                              style: HudText.dim,
                            ),
                          ],
                        ),
                      ),
                      if (engine['in_cooldown'] == true)
                        const HudBadge('Resting', color: HudColors.amber)
                      else if (engine['healthy'] == true)
                        const HudBadge('OK', color: HudColors.green)
                      else
                        const HudBadge('Problem', color: HudColors.red),
                    ],
                  ),
                ),
            ],
          ),
        const SizedBox(height: 24),
        const HudHeading(title: 'Health check'),
        const SizedBox(height: 10),
        HudCard(
          child: SizedBox(
            width: double.infinity,
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                for (final alert in alerts) Text('$alert', style: HudText.body.copyWith(color: HudColors.amber)),
                if (summary.isNotEmpty) Text(summary, style: HudText.body),
                if (alerts.isEmpty && summary.isEmpty) const Text('No warnings.', style: HudText.dim),
              ],
            ),
          ),
        ),
      ],
    );
  }

  /// `proactive_note` reads as `Proactive note`.
  static String _words(String code) {
    final words = code.replaceAll('_', ' ').trim();
    return words.isEmpty ? '' : words[0].toUpperCase() + words.substring(1).toLowerCase();
  }
}
