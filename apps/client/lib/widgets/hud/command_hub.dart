import 'dart:math' as math;
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/companion.dart';
import 'package:personal_ai_assistant_apps/models/visual.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_clock.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/visual_view.dart';

class HubSuggestion {
  final String label;
  final VoidCallback onTap;

  const HubSuggestion({required this.label, required this.onTap});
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
                Expanded(
                  child: HudHeading(
                    title: 'COMMAND HUB',
                    status: widget.isOnline ? 'Ready' : 'Offline',
                    color: widget.isOnline ? HudColors.teal : HudColors.red,
                  ),
                ),
                HudTab(
                  label: 'HUB',
                  selected: _tab == _HubTab.commands,
                  onTap: () => setState(() => _tab = _HubTab.commands),
                ),
                HudTab(
                  label: 'VISUAL',
                  selected: _tab == _HubTab.visual,
                  onTap: () => setState(() => _tab = _HubTab.visual),
                ),
                HudTab(
                  label: 'AGENTS',
                  badge: working,
                  selected: _tab == _HubTab.agents,
                  onTap: () => setState(() => _tab = _HubTab.agents),
                ),
                HudTab(
                  label: 'ACTIVITY',
                  selected: _tab == _HubTab.activity,
                  onTap: () => setState(() => _tab = _HubTab.activity),
                ),
                HudIconButton(icon: Icons.open_in_full_rounded, tooltip: 'Open tasks and agents', onTap: widget.onOpenTasks),
              ],
            ),
          ),
          Container(height: 1, color: HudColors.lineSoft),
          Expanded(
            child: switch (_tab) {
              _HubTab.commands => _CommandsTab(suggestions: widget.suggestions, animate: widget.animate),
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
  final bool animate;

  const _CommandsTab({required this.suggestions, required this.animate});

  @override
  Widget build(BuildContext context) {
    return LayoutBuilder(
      builder: (context, box) {
        final showArt = box.maxWidth > 430 && box.maxHeight > 130;
        return Row(
          children: [
            if (showArt)
              Expanded(
                flex: 4,
                child: Padding(
                  padding: const EdgeInsets.all(10),
                  child: HudClock(
                    active: animate,
                    builder: (context, seconds) => CustomPaint(size: Size.infinite, painter: _LayersPainter(seconds)),
                  ),
                ),
              ),
            Expanded(
              flex: 5,
              child: Center(
                child: SingleChildScrollView(
                  padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const Text(
                        'What do you want to do?',
                        style: TextStyle(color: HudColors.text, fontSize: 17, fontWeight: FontWeight.w700),
                      ),
                      const SizedBox(height: 2),
                      const Text(
                        'Say it out loud, type it, or pick one.',
                        style: TextStyle(color: HudColors.textDim, fontSize: 12),
                      ),
                      const SizedBox(height: 8),
                      for (final (i, suggestion) in suggestions.indexed)
                        InkWell(
                          onTap: suggestion.onTap,
                          child: Container(
                            padding: const EdgeInsets.symmetric(vertical: 7),
                            decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: HudColors.lineSoft))),
                            child: Row(
                              children: [
                                Text('0${i + 1}', style: HudText.label(color: HudColors.teal, size: 10.5, spacing: 0)),
                                const SizedBox(width: 12),
                                Expanded(
                                  child: Text(
                                    suggestion.label,
                                    maxLines: 1,
                                    overflow: TextOverflow.ellipsis,
                                    style: const TextStyle(color: HudColors.text, fontSize: 12.5),
                                  ),
                                ),
                                const Icon(Icons.north_east_rounded, size: 12, color: HudColors.textDim),
                              ],
                            ),
                          ),
                        ),
                    ],
                  ),
                ),
              ),
            ),
          ],
        );
      },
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
                style: TextStyle(color: HudColors.text, fontSize: 17, fontWeight: FontWeight.w700),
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
                      backgroundColor: HudColors.raised,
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
                  style: const TextStyle(color: HudColors.text, fontSize: 14, fontWeight: FontWeight.w700),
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
                  style: HudText.label(color: HudColors.textDim, size: 10.5, spacing: 0),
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
    if (workers.isEmpty) return const _HubEmpty('The agents appear here when the services are running.');
    return GridView.builder(
      padding: const EdgeInsets.all(12),
      gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(
        maxCrossAxisExtent: 270,
        mainAxisExtent: 74,
        mainAxisSpacing: 8,
        crossAxisSpacing: 8,
      ),
      itemCount: workers.length,
      itemBuilder: (context, i) {
        final worker = workers[i];
        final color = worker.isWorking
            ? HudColors.green
            : (worker.isWaitingApproval ? HudColors.amber : HudColors.textDim);
        final state = worker.isWorking ? 'WORKING' : (worker.isWaitingApproval ? 'NEEDS OK' : 'IDLE');
        return Container(
          padding: const EdgeInsets.all(10),
          decoration: BoxDecoration(
            color: HudColors.raised.withValues(alpha: 0.6),
            border: Border.all(color: worker.isWorking ? color.withValues(alpha: 0.6) : HudColors.lineSoft),
          ),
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
                      style: const TextStyle(color: HudColors.text, fontSize: 12.5, fontWeight: FontWeight.w600),
                    ),
                  ),
                  const SizedBox(width: 6),
                  Text(state, style: HudText.label(color: color, size: 9.5, spacing: 0.8)),
                ],
              ),
              const SizedBox(height: 5),
              Text(
                worker.currentTaskTitle ?? worker.lastSummary ?? '${worker.completedCount} done',
                maxLines: 2,
                overflow: TextOverflow.ellipsis,
                style: const TextStyle(color: HudColors.textDim, fontSize: 11, height: 1.3),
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
    if (traces.isEmpty) return const _HubEmpty('What the agents do is listed here, newest first.');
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
              Text(clock, style: HudText.label(color: HudColors.teal, size: 10.5, spacing: 0)),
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

class _HubEmpty extends StatelessWidget {
  final String message;

  const _HubEmpty(this.message);

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Padding(
        padding: const EdgeInsets.all(20),
        child: Text(message, textAlign: TextAlign.center, style: const TextStyle(color: HudColors.textDim, fontSize: 12.5)),
      ),
    );
  }
}

/// Decoration: three floating plates seen at an angle, with blocks standing on the top one.
class _LayersPainter extends CustomPainter {
  final ValueListenable<double> seconds;

  _LayersPainter(this.seconds) : super(repaint: seconds);

  @override
  void paint(Canvas canvas, Size size) {
    final t = seconds.value;
    final half = math.min(size.width * 0.46, size.height * 0.52);
    final gap = math.min(size.height * 0.15, half * 0.42);
    final center = Offset(size.width / 2, size.height * 0.56);
    Offset iso(double x, double y, double z) => center + Offset((x - y) * half * 0.5, (x + y) * half * 0.27 - z);
    Path quad(List<Offset> p) => Path()..addPolygon(p, true);
    final line = Paint()
      ..style = PaintingStyle.stroke
      ..strokeWidth = 1.1
      ..color = HudColors.teal.withValues(alpha: 0.75);

    for (var layer = -1; layer <= 1; layer++) {
      final z = layer * gap + 3 * math.sin(t * 1.1 + layer);
      final plate = quad([iso(-1, -1, z), iso(1, -1, z), iso(1, 1, z), iso(-1, 1, z)]);
      canvas
        ..drawPath(plate, Paint()..color = const Color(0xFF0A2A33).withValues(alpha: 0.8))
        ..drawPath(plate, line);
      final faint = Paint()
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1
        ..color = HudColors.teal.withValues(alpha: 0.28);
      if (layer == -1) {
        for (var i = 1; i < 6; i++) {
          final u = -1 + i / 3;
          canvas
            ..drawLine(iso(u, -1, z), iso(u, 1, z), faint)
            ..drawLine(iso(-1, u, z), iso(1, u, z), faint);
        }
      } else if (layer == 0) {
        for (var row = 0; row < 4; row++) {
          final wave = Path();
          for (var s = 0; s <= 24; s++) {
            final x = -0.85 + 1.7 * s / 24;
            final p = iso(x, -0.6 + row * 0.4, z + 4 * math.sin(s * 0.55 + t * 1.4 + row * 1.3));
            s == 0 ? wave.moveTo(p.dx, p.dy) : wave.lineTo(p.dx, p.dy);
          }
          canvas.drawPath(wave, faint..color = HudColors.teal.withValues(alpha: 0.6));
        }
      } else {
        // Back to front, so that nearer blocks cover the ones behind them.
        const blocks = [(-0.55, -0.55, 0.6), (-0.6, 0.15, 0.9), (0.2, -0.6, 1.3), (0.05, 0.05, 1.0), (0.6, 0.1, 0.7), (0.1, 0.65, 0.5)];
        for (final (i, (x, y, tall)) in blocks.indexed) {
          const w = 0.19;
          final h = gap * 0.75 * tall * (1 + 0.12 * math.sin(t * 0.9 + i * 1.7));
          canvas
            ..drawPath(
              quad([iso(x - w, y + w, z), iso(x + w, y + w, z), iso(x + w, y + w, z + h), iso(x - w, y + w, z + h)]),
              Paint()..color = const Color(0xFF17897F),
            )
            ..drawPath(
              quad([iso(x + w, y - w, z), iso(x + w, y + w, z), iso(x + w, y + w, z + h), iso(x + w, y - w, z + h)]),
              Paint()..color = const Color(0xFF0E5F5B),
            );
          final lid = quad([iso(x - w, y - w, z + h), iso(x + w, y - w, z + h), iso(x + w, y + w, z + h), iso(x - w, y + w, z + h)]);
          canvas
            ..drawPath(lid, Paint()..color = const Color(0xFF42D8C8))
            ..drawPath(lid, line);
        }
      }
    }
  }

  @override
  bool shouldRepaint(covariant _LayersPainter old) => old.seconds != seconds;
}
