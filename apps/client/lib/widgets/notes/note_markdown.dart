import 'package:flutter/gestures.dart';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_text.dart';

/// Shows a note formatted: headings, lists, boxes to tick, quotes, code and links.
class NoteMarkdown extends StatefulWidget {
  final String text;

  /// Called with the line of the box that was clicked. Null when nothing can be changed.
  final ValueChanged<int>? onToggleStep;
  final ValueChanged<String>? onOpenLink;

  const NoteMarkdown(this.text, {super.key, this.onToggleStep, this.onOpenLink});

  @override
  State<NoteMarkdown> createState() => _NoteMarkdownState();
}

class _NoteMarkdownState extends State<NoteMarkdown> {
  static const _body = TextStyle(color: HudColors.text, fontSize: 14, height: 1.5);
  static final _step = RegExp(r'^(\s*)[-*] \[([ xX])\]\s?(.*)$');
  static final _bullet = RegExp(r'^(\s*)[-*] (.*)$');
  static final _number = RegExp(r'^(\s*)(\d+)\. (.*)$');
  static final _heading = RegExp(r'^(#{1,6}) (.*)$');

  final List<TapGestureRecognizer> _links = [];

  void _forgetLinks() {
    for (final link in _links) {
      link.dispose();
    }
    _links.clear();
  }

  @override
  void dispose() {
    _forgetLinks();
    super.dispose();
  }

  TextSpan _spans(String text, TextStyle style) {
    final spans = <InlineSpan>[];
    var at = 0;
    for (final m in inlineMarkup.allMatches(text)) {
      if (m.start > at) spans.add(TextSpan(text: text.substring(at, m.start)));
      if (m[1] != null) {
        spans.add(TextSpan(text: m[1], style: const TextStyle(fontWeight: FontWeight.w700)));
      } else if (m[2] != null) {
        spans.add(TextSpan(text: m[2], style: const TextStyle(color: HudColors.tealSoft, fontFamily: HudText.fontFamily, fontFamilyFallback: HudText.fontFallback)));
      } else if (m[3] != null) {
        spans.add(TextSpan(text: m[3], style: const TextStyle(decoration: TextDecoration.lineThrough)));
      } else if (m[4] != null) {
        spans.add(TextSpan(text: m[4], style: const TextStyle(fontStyle: FontStyle.italic)));
      } else {
        final url = m[5]!;
        final tap = TapGestureRecognizer()..onTap = () => widget.onOpenLink?.call(url);
        _links.add(tap);
        spans.add(TextSpan(
          text: url,
          recognizer: tap,
          style: const TextStyle(color: HudColors.sky, decoration: TextDecoration.underline, decorationColor: HudColors.sky),
        ));
      }
      at = m.end;
    }
    if (at < text.length) spans.add(TextSpan(text: text.substring(at)));
    return TextSpan(style: style, children: spans);
  }

  Widget _item(String indent, Widget mark, String text, {TextStyle style = _body}) => Padding(
        padding: EdgeInsets.only(left: 4 + indent.length * 8.0, top: 2, bottom: 2),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [mark, const SizedBox(width: 8), Expanded(child: Text.rich(_spans(text, style)))],
        ),
      );

  Widget _stepRow(RegExpMatch m, int line) {
    final done = m[2] != ' ';
    final onTap = widget.onToggleStep == null ? null : () => widget.onToggleStep!(line);
    return MergeSemantics(
      child: Semantics(
        checked: done,
        child: InkWell(
          key: Key('note-step-$line'),
          onTap: onTap,
          borderRadius: BorderRadius.circular(4),
          child: _item(
            m[1]!,
            Padding(
              padding: const EdgeInsets.only(top: 2),
              child: Icon(done ? Icons.check_box_rounded : Icons.check_box_outline_blank_rounded, size: 18, color: done ? HudColors.teal : HudColors.textDim),
            ),
            m[3]!,
            style: done ? _body.copyWith(color: HudColors.textDim, decoration: TextDecoration.lineThrough) : _body,
          ),
        ),
      ),
    );
  }

  Widget _line(String line, int index) {
    if (line.trim().isEmpty) return const SizedBox(height: 10);
    if (RegExp(r'^\s*(?:-{3,}|\*{3,})\s*$').hasMatch(line)) return const Divider(color: HudColors.line, height: 22);
    if (_step.firstMatch(line) case final m?) return _stepRow(m, index);
    if (_heading.firstMatch(line) case final m?) {
      final size = const [21.0, 18.0, 16.0][(m[1]!.length - 1).clamp(0, 2)];
      return Padding(
        padding: const EdgeInsets.only(top: 10, bottom: 4),
        child: Text.rich(_spans(m[2]!, _body.copyWith(fontSize: size, fontWeight: FontWeight.w700, height: 1.3))),
      );
    }
    if (_bullet.firstMatch(line) case final m?) {
      return _item(m[1]!, const Padding(padding: EdgeInsets.only(top: 8), child: Icon(Icons.circle, size: 5, color: HudColors.teal)), m[2]!);
    }
    if (_number.firstMatch(line) case final m?) return _item(m[1]!, Text('${m[2]}.', style: _body.copyWith(color: HudColors.teal)), m[3]!);
    if (line.startsWith('>')) {
      return Container(
        padding: const EdgeInsets.fromLTRB(12, 3, 0, 3),
        decoration: const BoxDecoration(border: Border(left: BorderSide(color: HudColors.tealDeep, width: 3))),
        child: Text.rich(_spans(line.substring(1).trim(), _body.copyWith(color: HudColors.steel))),
      );
    }
    return Padding(padding: const EdgeInsets.symmetric(vertical: 1), child: Text.rich(_spans(line, _body)));
  }

  @override
  Widget build(BuildContext context) {
    _forgetLinks();
    final rows = <Widget>[];
    List<String>? code;
    final lines = widget.text.split('\n');
    void endCode() {
      if (code == null) return;
      rows.add(Container(
        width: double.infinity,
        margin: const EdgeInsets.symmetric(vertical: 6),
        padding: const EdgeInsets.all(10),
        decoration: BoxDecoration(color: HudColors.field, borderRadius: BorderRadius.circular(5)),
        child: Text(code!.join('\n'), style: _body.copyWith(fontFamily: HudText.fontFamily, fontFamilyFallback: HudText.fontFallback, fontSize: 12.5)),
      ));
      code = null;
    }

    for (final (i, line) in lines.indexed) {
      if (line.trimLeft().startsWith('```')) {
        code == null ? code = [] : endCode();
      } else if (code != null) {
        code!.add(line);
      } else {
        rows.add(_line(line, i));
      }
    }
    endCode();
    return SelectionArea(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: rows));
  }
}
