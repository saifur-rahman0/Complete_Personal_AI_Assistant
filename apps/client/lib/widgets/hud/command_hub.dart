import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/models/visual.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/visual_view.dart';

class HubSuggestion {
  final String label;
  final IconData icon;
  final VoidCallback onTap;

  const HubSuggestion({required this.label, required this.onTap, this.icon = Icons.chat_bubble_outline_rounded});
}

enum _HubTab { commands, visual, agents, activity }

/// Centre panel under the assistant: things to ask for, diagrams, the agents and what they have just done.
class CommandHub extends StatefulWidget {
  final List<HubSuggestion> suggestions;
  final List<AgentWorkerItem> workers;
  final List<AgentTraceItem> traces;
  final bool isOnline;
  final bool animate;
  final VoidCallback onOpenTasks;

  /// Diagrams, newest first.
  final List<VisualDiagram> visuals;

  /// A diagram that was just drawn. When it changes, the hub shows that diagram.
  final String? freshVisualId;
  final List<HubSuggestion> visualSuggestions;
  final ValueChanged<VisualDiagram>? onDeleteVisual;

  const CommandHub({
    super.key,
    required this.suggestions,
    required this.workers,
    required this.traces,
    required this.isOnline,
    required this.animate,
    required this.onOpenTasks,
    this.visuals = const [],
    this.freshVisualId,
    this.visualSuggestions = const [],
    this.onDeleteVisual,
  });

  @override
  State<CommandHub> createState() => _CommandHubState();
}

class _CommandHubState extends State<CommandHub> {
  late _HubTab _tab = widget.freshVisualId == null ? _HubTab.commands : _HubTab.visual;
  late String? _visualId = widget.freshVisualId;

  @override
  void didUpdateWidget(covariant CommandHub oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (widget.freshVisualId != null && widget.freshVisualId != oldWidget.freshVisualId) {
      _tab = _HubTab.visual;
      _visualId = widget.freshVisualId;
    }
  }

  @override
  Widget build(BuildContext context) {
    final working = widget.workers.where((w) => w.isWorking).length;
    return HudPanel(
      child: Column(
        children: [
          Padding(
            padding: const EdgeInsets.fromLTRB(16, 7, 8, 7),
            child: Row(
              children: [
                HudTab(
                  label: 'Ideas',
                  selected: _tab == _HubTab.commands,
                  onTap: () => setState(() => _tab = _HubTab.commands),
                ),
                HudTab(
                  label: 'Drawings',
                  selected: _tab == _HubTab.visual,
                  onTap: () => setState(() => _tab = _HubTab.visual),
                ),
                HudTab(
                  label: 'Agents',
                  badge: working,
                  selected: _tab == _HubTab.agents,
                  onTap: () => setState(() => _tab = _HubTab.agents),
                ),
                HudTab(
                  label: 'Activity',
                  selected: _tab == _HubTab.activity,
                  onTap: () => setState(() => _tab = _HubTab.activity),
                ),
                const Spacer(),
                HudIconButton(icon: Icons.open_in_full_rounded, tooltip: 'Open tasks and agents', onTap: widget.onOpenTasks),
              ],
            ),
          ),
          const Divider(),
          Expanded(
            child: switch (_tab) {
              _HubTab.commands => _CommandsTab(suggestions: widget.suggestions),
              _HubTab.visual => _VisualTab(
                  visuals: widget.visuals,
                  selectedId: _visualId,
                  animate: widget.animate,
                  suggestions: widget.visualSuggestions,
                  onSelect: (id) => setState(() => _visualId = id),
                  onDelete: widget.onDeleteVisual,
                ),
              _HubTab.agents => _AgentsTab(workers: widget.workers),
              _HubTab.activity => _ActivityTab(traces: widget.traces, workers: widget.workers),
            },
          ),
        ],
      ),
    );
  }
}

class _CommandsTab extends StatelessWidget {
  final List<HubSuggestion> suggestions;

  const _CommandsTab({required this.suggestions});

  @override
  Widget build(BuildContext context) {
    return Center(
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(16),
        child: ConstrainedBox(
          constraints: const BoxConstraints(maxWidth: 720),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('What do you want to do?', style: HudText.page),
              const SizedBox(height: 2),
              const Text('Say it out loud, type it, or pick one.', style: HudText.dim),
              const SizedBox(height: 14),
              LayoutBuilder(
                builder: (context, box) {
                  final width = box.maxWidth > 460 ? (box.maxWidth - 10) / 2 : box.maxWidth;
                  return Wrap(
                    spacing: 10,
                    runSpacing: 10,
                    children: [
                      for (final suggestion in suggestions)
                        SizedBox(
                          width: width,
                          child: HudCard(
                            onTap: suggestion.onTap,
                            padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 12),
                            child: Row(
                              children: [
                                Icon(suggestion.icon, size: 20, color: HudColors.teal),
                                const SizedBox(width: 12),
                                Expanded(
                                  child: Text(
                                    suggestion.label,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: HudText.strong,
                                  ),
                                ),
                              ],
                            ),
                          ),
                        ),
                    ],
                  );
                },
              ),
            ],
          ),
        ),
      ),
    );
  }
}

class _VisualTab extends StatelessWidget {
  final List<VisualDiagram> visuals;
  final String? selectedId;
  final bool animate;
  final List<HubSuggestion> suggestions;
  final ValueChanged<String> onSelect;
  final ValueChanged<VisualDiagram>? onDelete;

  const _VisualTab({
    required this.visuals,
    required this.selectedId,
    required this.animate,
    required this.suggestions,
    required this.onSelect,
    required this.onDelete,
  });

  @override
  Widget build(BuildContext context) {
    if (visuals.isEmpty) {
      return Center(
        child: SingleChildScrollView(
          padding: const EdgeInsets.all(16),
          child: Column(
            children: [
              const Text(
                'Ask for a drawing',
                style: TextStyle(color: HudColors.text, fontSize: 16, fontWeight: FontWeight.w600),
              ),
              const SizedBox(height: 4),
              const Text(
                'Pictures, steps, cycles, timelines, comparisons, mind maps and charts appear here.',
                textAlign: TextAlign.center,
                style: TextStyle(color: HudColors.textDim, fontSize: 12),
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                alignment: WrapAlignment.center,
                children: [
                  for (final suggestion in suggestions)
                    ActionChip(
                      label: Text(suggestion.label, style: const TextStyle(color: HudColors.text, fontSize: 12)),
                      onPressed: suggestion.onTap,
                    ),
                ],
              ),
            ],
          ),
        ),
      );
    }

    final index = math.max(0, visuals.indexWhere((v) => v.id == selectedId));
    final visual = visuals[index];
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 4, 8, 0),
          child: Row(
            children: [
              Expanded(
                child: Text(
                  visual.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: HudColors.text, fontSize: 14, fontWeight: FontWeight.w600),
                ),
              ),
              if (visuals.length > 1) ...[
                HudIconButton(
                  icon: Icons.chevron_left_rounded,
                  tooltip: 'Older',
                  onTap: index + 1 < visuals.length ? () => onSelect(visuals[index + 1].id) : null,
                ),
                Text(
                  '${visuals.length - index}/${visuals.length}',
                  style: HudText.number(color: HudColors.textDim),
                ),
                HudIconButton(
                  icon: Icons.chevron_right_rounded,
                  tooltip: 'Newer',
                  onTap: index > 0 ? () => onSelect(visuals[index - 1].id) : null,
                ),
              ],
              HudIconButton(
                icon: Icons.zoom_out_map_rounded,
                tooltip: 'Show large',
                onTap: () => showVisualDialog(context, visual),
              ),
              if (onDelete != null)
                HudIconButton(
                  icon: Icons.delete_outline_rounded,
                  tooltip: 'Delete this drawing',
                  onTap: () => onDelete!(visual),
                ),
            ],
          ),
        ),
        Expanded(
          child: GestureDetector(
            onDoubleTap: () => showVisualDialog(context, visual),
            child: Padding(
              padding: const EdgeInsets.fromLTRB(12, 2, 12, 10),
              child: VisualView(visual: visual, animate: animate),
            ),
          ),
        ),
      ],
    );
  }
}

class _AgentsTab extends StatelessWidget {
  final List<AgentWorkerItem> workers;

  const _AgentsTab({required this.workers});

  @override
  Widget build(BuildContext context) {
    if (workers.isEmpty) return const HudEmpty(icon: Icons.groups_2_outlined, message: 'The agents appear here when the services are running.');
    return GridView.builder(
      padding: const EdgeInsets.all(12),
      gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
        maxCrossAxisExtent: 270,
        mainAxisExtent: 82,
        mainAxisSpacing: 8,
        crossAxisSpacing: 8,
      ),
      itemCount: workers.length,
      itemBuilder: (context, i) {
        final worker = workers[i];
        final color = worker.isWorking
            ? HudColors.green
            : (worker.isWaitingApproval ? HudColors.amber : HudColors.textDim);
        final state = worker.isWorking ? 'Working' : (worker.isWaitingApproval ? 'Needs your OK' : 'Free');
        return HudCard(
          padding: const EdgeInsets.all(10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      worker.label,
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: HudColors.text, fontSize: 13, fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Text(state, style: HudText.number(color: color)),
                ],
              ),
              const SizedBox(height: 5),
              Text(
                worker.currentTaskTitle ?? worker.lastSummary ?? '${worker.completedCount} done',
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(color: HudColors.textDim, fontSize: 12, height: 1.3),
              ),
            ],
          ),
        );
      },
    );
  }
}

class _ActivityTab extends StatelessWidget {
  final List<AgentTraceItem> traces;
  final List<AgentWorkerItem> workers;

  const _ActivityTab({required this.traces, required this.workers});

  String _agentName(String role) {
    for (final worker in workers) {
      if (worker.role == role) return worker.label;
    }
    return role.replaceAll('_', ' ');
  }

  @override
  Widget build(BuildContext context) {
    if (traces.isEmpty) return const HudEmpty(icon: Icons.history_rounded, message: 'What the agents do is listed here, newest first.');
    final newest = [...traces]..sort((a, b) => b.ts.compareTo(a.ts));
    return ListView.builder(
      padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
      itemCount: math.min(newest.length, 40),
      itemBuilder: (context, i) {
        final trace = newest[i];
        final time = trace.ts.toLocal();
        final clock = '${time.hour.toString().padLeft(2, '0')}:${time.minute.toString().padLeft(2, '0')}';
        return Padding(
          padding: const EdgeInsets.symmetric(vertical: 4),
          child: Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Text(clock, style: HudText.number(color: HudColors.teal)),
              const SizedBox(width: 12),
              Expanded(
                child: Text.rich(
                  TextSpan(
                    children: [
                      TextSpan(text: '${_agentName(trace.agentRole)}  ', style: const TextStyle(color: HudColors.tealSoft)),
                      TextSpan(text: trace.detail.isEmpty ? trace.title : '${trace.title} — ${trace.detail}'),
                    ],
                  ),
                  maxLines: 2,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(color: HudColors.text, fontSize: 12, height: 1.3),
                ),
              ),
            ],
          ),
        );
      },
    );
  }
}
