import 'package:flutter/services.dart';

/// Helpers for the simple Markdown that notes are written in.

/// Bold, code, struck out, italic or a link inside a line.
final inlineMarkup = RegExp(r'\*\*(.+?)\*\*|`([^`]+)`|~~(.+?)~~|(?<![\w*])\*([^*\s][^*]*)\*(?!\w)|(https?://[^\s<>()]+)');

enum LineKind { heading, step, bullet, number, quote }

/// What stands at the beginning of a line and makes it a heading, a box to tick, a list item or a quote.
class LineMark {
  static final _any = RegExp(r'^(\s*)(?:(#{1,6}) |[-*] \[([ xX])\] |([-*]) |(\d+)\. |(> ))');

  final LineKind kind;
  final int indent;

  /// How many characters the indent and the mark take.
  final int length;

  /// 1 for the biggest heading.
  final int level;
  final bool done;

  const LineMark(this.kind, this.indent, this.length, {this.level = 0, this.done = false});

  /// Numbers can be edited like text; the other marks are drawn as something else and act as one piece.
  bool get isOnePiece => kind != LineKind.number;

  static LineMark? of(String line) {
    final m = _any.firstMatch(line);
    if (m == null) return null;
    final kind = m[2] != null
        ? LineKind.heading
        : m[3] != null
            ? LineKind.step
            : m[4] != null
                ? LineKind.bullet
                : m[5] != null
                    ? LineKind.number
                    : LineKind.quote;
    return LineMark(kind, m[1]!.length, m.end, level: m[2]?.length ?? 0, done: m[3] != null && m[3] != ' ');
  }
}

int lineStartOf(String text, int at) => at <= 0 ? 0 : text.lastIndexOf('\n', at - 1) + 1;

String lineAt(String text, int start) {
  final end = text.indexOf('\n', start);
  return text.substring(start, end < 0 ? text.length : end);
}

/// Moves a cursor that would stand inside a drawn mark: behind it, or to the line above when the user went left.
TextEditingValue keepCursorOutsideMarks(TextEditingValue before, TextEditingValue after) {
  final selection = after.selection;
  final text = after.text;
  if (!selection.isValid || selection.end > text.length) return after;
  final sameText = before.text == text && before.selection.isValid;

  int place(int at, int from) {
    final start = lineStartOf(text, at);
    final mark = LineMark.of(lineAt(text, start));
    if (mark == null || !mark.isOnePiece) return at;
    final end = start + mark.length;
    if (at >= end) return at;
    if (selection.isCollapsed) return sameText && from == end && at > start && start > 0 ? start - 1 : end;
    return at == start || (sameText && from >= end) ? start : end;
  }

  final base = place(selection.baseOffset, before.selection.baseOffset);
  final extent = selection.isCollapsed ? base : place(selection.extentOffset, before.selection.extentOffset);
  if (base == selection.baseOffset && extent == selection.extentOffset) return after;
  return after.copyWith(selection: selection.copyWith(baseOffset: base, extentOffset: extent));
}

final _step = RegExp(r'^(\s*[-*] \[)([ xX])(\]\s?)(.*)$');
final _listStart = RegExp(r'^(\s*)([-*] \[[ xX]\] |[-*] |(\d+)\. |> )(.*)$');
final _prefix = RegExp(r'^(\s*)(#{1,6} |[-*] \[[ xX]\] |[-*] |\d+\. |> )?');

/// The text with the box in this line ticked, or opened again.
String toggleStep(String text, int lineIndex) {
  final lines = text.split('\n');
  if (lineIndex >= lines.length) return text;
  final match = _step.firstMatch(lines[lineIndex]);
  if (match == null) return text;
  lines[lineIndex] = '${match[1]}${match[2] == ' ' ? 'x' : ' '}${match[3]}${match[4]}';
  return lines.join('\n');
}

/// Starts every selected line with [mark], or takes it away when all of them have it.
TextEditingValue toggleLines(TextEditingValue value, String mark) {
  final text = value.text;
  final selection = value.selection.isValid ? value.selection : TextSelection.collapsed(offset: text.length);
  final start = selection.start == 0 ? 0 : text.lastIndexOf('\n', selection.start - 1) + 1;
  final nextBreak = text.indexOf('\n', selection.end);
  final end = nextBreak < 0 ? text.length : nextBreak;
  final lines = text.substring(start, end).split('\n');
  final remove = lines.every((l) => l.trimLeft().startsWith(mark));
  final changed = lines.map((l) => l.replaceFirstMapped(_prefix, (m) => '${m[1]}${remove ? '' : mark}')).join('\n');
  final shift = changed.length - (end - start);
  final cursor = (selection.end + shift).clamp(start, start + changed.length);
  return TextEditingValue(text: text.replaceRange(start, end, changed), selection: TextSelection.collapsed(offset: cursor));
}

/// Puts [mark] around the selection, for example `**` for bold. Without a selection the cursor goes between the marks.
TextEditingValue wrapSelection(TextEditingValue value, String mark) {
  final selection = value.selection.isValid ? value.selection : TextSelection.collapsed(offset: value.text.length);
  final inner = selection.textInside(value.text);
  return TextEditingValue(
    text: value.text.replaceRange(selection.start, selection.end, '$mark$inner$mark'),
    selection: TextSelection.collapsed(offset: selection.end + mark.length * (inner.isEmpty ? 1 : 2)),
  );
}

/// Moves the selected list items two spaces to the right, or back.
TextEditingValue indentLines(TextEditingValue value, {required bool deeper}) {
  final selection = value.selection;
  if (!selection.isValid) return value;
  final text = value.text;
  final start = lineStartOf(text, selection.start);
  final nextBreak = text.indexOf('\n', selection.end);
  final end = nextBreak < 0 ? text.length : nextBreak;
  final changed = [
    for (final line in text.substring(start, end).split('\n'))
      if (LineMark.of(line)?.kind case null || LineKind.heading || LineKind.quote)
        line
      else
        deeper ? '  $line' : line.replaceFirst(RegExp('^ {1,2}'), ''),
  ].join('\n');
  final cursor = (selection.end + changed.length - (end - start)).clamp(start, start + changed.length);
  return TextEditingValue(text: text.replaceRange(start, end, changed), selection: TextSelection.collapsed(offset: cursor));
}

/// What typing does in a note: Enter goes on with a list, Backspace takes a mark away as one piece, "[] " makes a box.
class NoteTyping extends TextInputFormatter {
  static final _shortBox = RegExp(r'^(\s*)(?:[-*] )?\[ ?\]$');

  @override
  TextEditingValue formatEditUpdate(TextEditingValue oldValue, TextEditingValue newValue) {
    final old = oldValue.text;
    final text = newValue.text;
    final at = oldValue.selection.start;
    if (!oldValue.selection.isCollapsed || at < 0 || at > old.length || !newValue.selection.isCollapsed) return newValue;
    final now = newValue.selection.start;
    final typed = text.length == old.length + 1 && now == at + 1 ? text[at] : null;
    if (typed == '\n') return _enter(old, newValue, at);
    if (typed == ' ') {
      final start = lineStartOf(old, at);
      final box = _shortBox.firstMatch(old.substring(start, at));
      return box == null ? newValue : _withCursor(text.replaceRange(start, now, '${box[1]}- [ ] '), start + box[1]!.length + 6);
    }
    if (text.length < old.length) return _delete(old, newValue, at, now);
    return newValue;
  }

  static TextEditingValue _withCursor(String text, int cursor) =>
      TextEditingValue(text: text, selection: TextSelection.collapsed(offset: cursor));

  static TextEditingValue _enter(String old, TextEditingValue newValue, int at) {
    final lineStart = lineStartOf(old, at);
    final match = _listStart.firstMatch(old.substring(lineStart, at));
    if (match == null) return newValue;
    final restOfLine = lineAt(old, at);
    if (match[4]!.trim().isEmpty && restOfLine.trim().isEmpty) {
      return _withCursor(old.replaceRange(lineStart, at + restOfLine.length, ''), lineStart);
    }
    final number = match[3];
    final mark = number != null ? '${int.parse(number) + 1}. ' : match[2]!.replaceFirst(RegExp('[xX]'), ' ');
    final next = '${match[1]}$mark';
    return _withCursor(newValue.text.replaceRange(at + 1, at + 1, next), at + 1 + next.length);
  }

  static TextEditingValue _delete(String old, TextEditingValue newValue, int at, int now) {
    // Backspace behind a mark removes all of it, not only its last character.
    final start = lineStartOf(old, at);
    final mark = LineMark.of(lineAt(old, start));
    if (mark != null && start + mark.length == at && now >= start && now < at && newValue.text == old.replaceRange(now, at, '')) {
      return _withCursor(old.replaceRange(start, at, ''), start);
    }
    // Delete at the end of a line joins it with the next one, whose mark would stand in the middle of the text.
    if (now == at && old[at] == '\n' && newValue.text == old.replaceRange(at, at + 1, '')) {
      final next = LineMark.of(lineAt(old, at + 1));
      if (next != null) return _withCursor(old.replaceRange(at, at + 1 + next.length, ''), at);
    }
    return newValue;
  }
}
