import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/notes/note_text.dart';

/// Shows Markdown formatted while it is written: boxes, bullets and headings in place of `- [ ]`, `-` and `#`.
///
/// The text itself stays Markdown. Every character of it is still drawn, as something else or too small to see,
/// so that the cursor and the selection fit.
class NoteTextController extends TextEditingController {
  static const _unseen = TextStyle(fontSize: 0.01, letterSpacing: 0, color: Colors.transparent);
  static const _dim = TextStyle(color: HudColors.textDim);
  static const _code = TextStyle(color: HudColors.tealSoft, fontFamily: HudText.fontFamily, fontFamilyFallback: HudText.fontFallback);
  static const _headingSizes = [21.0, 18.0, 16.0];
  static final _rule = RegExp(r'^\s*(?:-{3,}|\*{3,})\s*$');

  @override
  set value(TextEditingValue newValue) => super.value = keepCursorOutsideMarks(value, newValue);

  @override
  TextSpan buildTextSpan({required BuildContext context, TextStyle? style, required bool withComposing}) {
    final spans = <TextSpan>[];
    var start = 0;
    var inCode = false;
    for (final line in text.split('\n')) {
      final isFence = line.trimLeft().startsWith('```');
      if (isFence || inCode) {
        spans.add(TextSpan(text: line, style: isFence ? _dim : _code));
        if (isFence) inCode = !inCode;
      } else {
        _addLine(spans, line, start);
      }
      start += line.length + 1;
      if (start <= text.length) spans.add(const TextSpan(text: '\n'));
    }
    final composing = value.composing;
    final showsComposing = withComposing && value.isComposingRangeValid && !composing.isCollapsed;
    return TextSpan(style: style, children: showsComposing ? _underlined(spans, composing) : spans);
  }

  void _addLine(List<TextSpan> spans, String line, int start) {
    void add(String text, [TextStyle? style]) {
      if (text.isNotEmpty) spans.add(TextSpan(text: text, style: style));
    }

    if (_rule.hasMatch(line)) return add(line.replaceAll(RegExp('[-*]'), '\u2500'), const TextStyle(color: HudColors.line, letterSpacing: 0));
    final mark = LineMark.of(line);
    if (mark == null) return _addWords(spans, line, start, null);

    add(line.substring(0, mark.indent), const TextStyle(letterSpacing: 6));
    final sign = line.substring(mark.indent, mark.length);
    TextStyle? words;
    switch (mark.kind) {
      case LineKind.heading:
        add(sign, _unseen);
        words = TextStyle(fontSize: _headingSizes[(mark.level - 1).clamp(0, 2)], fontWeight: FontWeight.w700, height: 1.6);
      case LineKind.step:
        final box = mark.done ? Icons.check_box : Icons.check_box_outline_blank;
        add(
          String.fromCharCode(box.codePoint),
          TextStyle(fontFamily: box.fontFamily, fontSize: 16, height: 1, color: mark.done ? HudColors.teal : HudColors.steel),
        );
        add(' ', const TextStyle(letterSpacing: 4));
        add(sign.substring(2), _unseen);
        if (mark.done) {
          words = const TextStyle(color: HudColors.textDim, decoration: TextDecoration.lineThrough, decorationColor: HudColors.textDim);
        }
      case LineKind.bullet:
        add('\u2022', const TextStyle(color: HudColors.teal, fontWeight: FontWeight.w700, letterSpacing: 6));
        add(' ', const TextStyle(letterSpacing: 4));
      case LineKind.number:
        add(sign, const TextStyle(color: HudColors.teal));
      case LineKind.quote:
        add('\u258E', const TextStyle(color: HudColors.tealDeep));
        add(' ', const TextStyle(letterSpacing: 4));
        words = const TextStyle(color: HudColors.steel, fontStyle: FontStyle.italic);
    }
    _addWords(spans, line.substring(mark.length), start + mark.length, words);
  }

  void _addWords(List<TextSpan> spans, String words, int start, TextStyle? style) {
    TextStyle on(TextStyle more) => style?.merge(more) ?? more;
    var at = 0;
    for (final m in inlineMarkup.allMatches(words)) {
      if (m.start > at) spans.add(TextSpan(text: words.substring(at, m.start), style: style));
      if (m[5] != null) {
        spans.add(TextSpan(text: m[5], style: on(const TextStyle(color: HudColors.sky, decoration: TextDecoration.underline, decorationColor: HudColors.sky))));
      } else {
        final sign = m[1] != null || m[3] != null ? 2 : 1;
        // The signs come back while the cursor is at the words, so that they can be edited.
        final isTouched = selection.isValid && selection.start <= start + m.end && selection.end >= start + m.start;
        final signs = isTouched ? on(_dim) : _unseen;
        final look = m[1] != null
            ? const TextStyle(fontWeight: FontWeight.w700)
            : m[2] != null
                ? _code
                : m[3] != null
                    ? const TextStyle(decoration: TextDecoration.lineThrough)
                    : const TextStyle(fontStyle: FontStyle.italic);
        spans
          ..add(TextSpan(text: words.substring(m.start, m.start + sign), style: signs))
          ..add(TextSpan(text: words.substring(m.start + sign, m.end - sign), style: on(look)))
          ..add(TextSpan(text: words.substring(m.end - sign, m.end), style: signs));
      }
      at = m.end;
    }
    if (at < words.length) spans.add(TextSpan(text: words.substring(at), style: style));
  }

  /// Underlines the word an input method is still working on.
  static List<TextSpan> _underlined(List<TextSpan> spans, TextRange range) {
    const line = TextStyle(decoration: TextDecoration.underline);
    final result = <TextSpan>[];
    var start = 0;
    for (final span in spans) {
      final text = span.text!;
      final from = (range.start - start).clamp(0, text.length);
      final to = (range.end - start).clamp(0, text.length);
      if (from >= to) {
        result.add(span);
      } else {
        if (from > 0) result.add(TextSpan(text: text.substring(0, from), style: span.style));
        result.add(TextSpan(text: text.substring(from, to), style: span.style?.merge(line) ?? line));
        if (to < text.length) result.add(TextSpan(text: text.substring(to), style: span.style));
      }
      start += text.length;
    }
    return result;
  }
}
