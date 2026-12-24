import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

/// What Jarvis has learned to do. He and the user can both write, change and remove skills.
class SkillsPanel extends StatelessWidget {
  final PlannerRequest request;
  final List<Map<String, dynamic>> skills;
  final Future<void> Function() onChanged;

  const SkillsPanel({super.key, required this.request, required this.skills, required this.onChanged});

  static String _wordsOf(String name) {
    final words = name.replaceAll(RegExp('[_-]+'), ' ').trim();
    return words.isEmpty ? name : '${words[0].toUpperCase()}${words.substring(1)}';
  }

  static String? _changedBy(Map<String, dynamic> skill) => (skill['metadata'] as Map<String, dynamic>?)?['changed_by'] as String?;

  void _say(BuildContext context, String text, {VoidCallback? undo}) => ScaffoldMessenger.of(context)
    ..clearSnackBars()
    ..showSnackBar(SnackBar(
      behavior: SnackBarBehavior.floating,
      width: 420,
      persist: false,
      content: Text(text),
      action: undo == null ? null : SnackBarAction(label: 'Undo', onPressed: undo),
    ));

  Future<void> _undo(BuildContext context, String name) async {
    String text;
    try {
      await request('POST', 'skills/$name/undo');
      text = 'The earlier version is back';
    } catch (e) {
      text = serviceReason(e);
    }
    await onChanged();
    if (context.mounted) _say(context, text);
  }

  Future<void> _edit(BuildContext context, [Map<String, dynamic>? skill]) async {
    final name = skill?['name'] as String?;
    var instructions = '';
    if (name != null) {
      try {
        instructions = (await request('GET', 'skills/$name'))['instructions_markdown'] as String? ?? '';
      } catch (e) {
        if (context.mounted) _say(context, serviceReason(e));
        return;
      }
    }
    if (!context.mounted) return;
    final saved = await showDialog<bool>(
      context: context,
      builder: (_) => _SkillEditor(request: request, name: name, description: skill?['description'] as String? ?? '', instructions: instructions),
    );
    if (saved != true) return;
    await onChanged();
    if (context.mounted) _say(context, name == null ? 'Skill added' : 'Skill saved', undo: name == null ? null : () => _undo(context, name));
  }

  Future<void> _remove(BuildContext context, String name) async {
    try {
      await request('DELETE', 'skills/$name');
    } catch (e) {
      if (context.mounted) _say(context, serviceReason(e));
      return;
    }
    await onChanged();
    if (context.mounted) _say(context, 'Skill removed', undo: () => _undo(context, name));
  }

  @override
  Widget build(BuildContext context) => Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          Row(
            children: [
              const Expanded(
                child: Text(
                  'Jarvis follows these steps when a request fits. You can also tell him to add or change one.',
                  style: TextStyle(color: HudColors.textDim, fontSize: 12.5),
                ),
              ),
              const SizedBox(width: 12),
              FilledButton.icon(
                key: const Key('skill-new'),
                icon: const Icon(Icons.add_rounded, size: 16),
                label: const Text('New skill'),
                onPressed: () => _edit(context),
              ),
            ],
          ),
          const SizedBox(height: 12),
          Expanded(
            child: skills.isEmpty
                ? const Center(child: Text('No skills yet.', style: TextStyle(color: HudColors.textDim)))
                : GridView.builder(
                    gridDelegate: const SliverGridDelegateWithMaxCrossAxisExtent(maxCrossAxisExtent: 340, mainAxisExtent: 142, mainAxisSpacing: 10, crossAxisSpacing: 10),
                    itemCount: skills.length,
                    itemBuilder: (context, i) => _card(context, skills[i]),
                  ),
          ),
        ],
      );

  Widget _card(BuildContext context, Map<String, dynamic> skill) {
    final name = skill['name'] as String;
    final by = _changedBy(skill);
    return Material(
      color: HudColors.panel,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(8), side: const BorderSide(color: HudColors.lineSoft)),
      clipBehavior: Clip.antiAlias,
      child: InkWell(
        key: Key('skill-$name'),
        onTap: () => _edit(context, skill),
        child: Padding(
          padding: const EdgeInsets.fromLTRB(14, 8, 6, 10),
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                children: [
                  Expanded(
                    child: Text(
                      _wordsOf(name),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(color: HudColors.text, fontSize: 14, fontWeight: FontWeight.w600),
                    ),
                  ),
                  if (by != null) HudIconButton(icon: Icons.undo_rounded, tooltip: 'Back to the earlier version', onTap: () => _undo(context, name)),
                  HudIconButton(icon: Icons.delete_outline_rounded, tooltip: 'Remove this skill', onTap: () => _remove(context, name)),
                ],
              ),
              const SizedBox(height: 4),
              Expanded(
                child: Padding(
                  padding: const EdgeInsets.only(right: 8),
                  child: Text(
                    skill['description'] as String? ?? '',
                    maxLines: 3,
                    overflow: TextOverflow.ellipsis,
                    style: const TextStyle(color: HudColors.textDim, fontSize: 12.5, height: 1.35),
                  ),
                ),
              ),
              if (by != null)
                Text(by == 'jarvis' ? 'Changed by Jarvis' : 'Changed by you', style: const TextStyle(color: HudColors.tealSoft, fontSize: 11.5)),
            ],
          ),
        ),
      ),
    );
  }
}

class _SkillEditor extends StatefulWidget {
  final PlannerRequest request;

  /// Null for a new skill.
  final String? name;
  final String description;
  final String instructions;

  const _SkillEditor({required this.request, required this.name, required this.description, required this.instructions});

  @override
  State<_SkillEditor> createState() => _SkillEditorState();
}

class _SkillEditorState extends State<_SkillEditor> {
  final _name = TextEditingController();
  late final _description = TextEditingController(text: widget.description);
  late final _instructions = TextEditingController(text: widget.instructions);
  bool _saving = false;
  String? _problem;

  @override
  void dispose() {
    for (final c in [_name, _description, _instructions]) {
      c.dispose();
    }
    super.dispose();
  }

  Future<void> _save() async {
    setState(() {
      _saving = true;
      _problem = null;
    });
    final name = widget.name;
    final body = {'name': ?(name == null ? _name.text.trim() : null), 'description': _description.text.trim(), 'instructions_markdown': _instructions.text.trim()};
    try {
      await (name == null ? widget.request('POST', 'skills', body: body) : widget.request('PATCH', 'skills/$name', body: body));
      if (mounted) Navigator.pop(context, true);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _saving = false;
        _problem = serviceReason(e);
      });
    }
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
        title: Text(widget.name == null ? 'New skill' : SkillsPanel._wordsOf(widget.name!), style: const TextStyle(color: HudColors.text, fontSize: 18)),
        content: SizedBox(
          width: 620,
          child: SingleChildScrollView(
            child: Column(
              mainAxisSize: MainAxisSize.min,
              crossAxisAlignment: CrossAxisAlignment.stretch,
              children: [
                if (widget.name == null) ...[
                  TextField(key: const Key('skill-name'), controller: _name, autofocus: true, maxLength: 60, decoration: const InputDecoration(labelText: 'Name, in English letters', counterText: '')),
                  const SizedBox(height: 12),
                ],
                TextField(key: const Key('skill-description'), controller: _description, minLines: 1, maxLines: 3, decoration: const InputDecoration(labelText: 'When should Jarvis use it?')),
                const SizedBox(height: 12),
                TextField(
                  key: const Key('skill-instructions'),
                  controller: _instructions,
                  minLines: 8,
                  maxLines: 16,
                  style: const TextStyle(color: HudColors.text, fontSize: 13, height: 1.5),
                  decoration: const InputDecoration(labelText: 'Steps', alignLabelWithHint: true, border: OutlineInputBorder()),
                ),
                if (_problem != null)
                  Padding(padding: const EdgeInsets.only(top: 12), child: Text(_problem!, style: const TextStyle(color: HudColors.red, fontSize: 13))),
              ],
            ),
          ),
        ),
        actions: [
          TextButton(onPressed: _saving ? null : () => Navigator.pop(context), child: const Text('Cancel')),
          FilledButton(onPressed: _saving ? null : _save, child: Text(widget.name == null ? 'Add skill' : 'Save')),
        ],
      );
}
