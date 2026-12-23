import 'dart:ui' as ui;
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/visual.dart';

/// The area drawings are made in; the server scales every drawing to it.
const visualDrawingSize = Size(320, 200);

final _pathToken = RegExp(r'([MLCZ])|(-?\d+(?:\.\d+)?)');
const _numbersFor = {'M': 2, 'L': 2, 'C': 6, 'Z': 0};

/// Reads an outline of absolute moves, lines, curves and closes. Stops at the first thing that does not fit.
Path parseVisualPath(String data) {
  final path = Path();
  final tokens = _pathToken.allMatches(data).toList();
  var i = 0;
  while (i < tokens.length) {
    final command = tokens[i++].group(1);
    if (command == null) break;
    final values = <double>[];
    while (values.length < _numbersFor[command]! && i < tokens.length && tokens[i].group(2) != null) {
      values.add(double.parse(tokens[i++].group(2)!));
    }
    if (values.length < _numbersFor[command]!) break;
    switch (command) {
      case 'M':
        path.moveTo(values[0], values[1]);
      case 'L':
        path.lineTo(values[0], values[1]);
      case 'C':
        path.cubicTo(values[0], values[1], values[2], values[3], values[4], values[5]);
      case 'Z':
        path.close();
    }
  }
  return path;
}

/// A picture of a thing or scene, painted shape by shape from back to front.
class VisualDrawing extends StatefulWidget {
  final VisualDiagram visual;
  final Animation<double> reveal;

  const VisualDrawing({super.key, required this.visual, required this.reveal});

  @override
  State<VisualDrawing> createState() => _VisualDrawingState();
}

class _VisualDrawingState extends State<VisualDrawing> {
  late List<Path> _paths = _read();

  List<Path> _read() => [for (final shape in widget.visual.shapes) parseVisualPath(shape.path)];

  @override
  void didUpdateWidget(covariant VisualDrawing oldWidget) {
    super.didUpdateWidget(oldWidget);
    if (!identical(oldWidget.visual, widget.visual)) _paths = _read();
  }

  @override
  Widget build(BuildContext context) {
    return Center(
      child: Semantics(
        image: true,
        label: widget.visual.title,
        child: AspectRatio(
          aspectRatio: visualDrawingSize.aspectRatio,
          child: ClipRect(
            child: CustomPaint(
              painter: _DrawingPainter(widget.visual.shapes, _paths, widget.reveal, DefaultTextStyle.of(context).style),
              size: Size.infinite,
            ),
          ),
        ),
      ),
    );
  }
}

class _DrawingPainter extends CustomPainter {
  final List<VisualShape> shapes;
  final List<Path> paths;
  final Animation<double> reveal;
  final TextStyle textStyle;

  _DrawingPainter(this.shapes, this.paths, this.reveal, this.textStyle) : super(repaint: reveal);

  @override
  void paint(Canvas canvas, Size size) {
    if (size.isEmpty) return;
    canvas.scale(size.width / visualDrawingSize.width, size.height / visualDrawingSize.height);
    for (final (i, shape) in shapes.indexed) {
      final start = 0.8 * i / shapes.length;
      final shown = ((reveal.value - start) / 0.2).clamp(0.0, 1.0);
      if (shown == 0) break;
      if (shape.text.isNotEmpty) {
        _paintText(canvas, shape, shown);
        continue;
      }
      if (shape.fill case final fill?) {
        canvas.drawPath(paths[i], Paint()..color = fill.withValues(alpha: shape.fillOpacity * shown));
      }
      if (shape.stroke case final stroke? when shape.strokeWidth > 0) {
        canvas.drawPath(
          paths[i],
          Paint()
            ..style = PaintingStyle.stroke
            ..strokeWidth = shape.strokeWidth
            ..strokeCap = StrokeCap.round
            ..strokeJoin = StrokeJoin.round
            ..color = stroke.withValues(alpha: shape.strokeOpacity * shown),
        );
      }
    }
  }

  void _paintText(Canvas canvas, VisualShape shape, double shown) {
    final painter = TextPainter(
      text: TextSpan(
        text: shape.text,
        style: textStyle.copyWith(
          color: (shape.fill ?? Colors.white).withValues(alpha: shape.fillOpacity * shown),
          fontSize: shape.size,
          fontWeight: shape.bold ? FontWeight.w700 : FontWeight.w400,
          letterSpacing: 0,
          height: 1,
        ),
      ),
      textDirection: TextDirection.ltr,
      maxLines: 1,
    )..layout();
    final left = switch (shape.anchor) {
      'middle' => shape.x - painter.width / 2,
      'end' => shape.x - painter.width,
      _ => shape.x,
    };
    painter
      ..paint(canvas, Offset(left, shape.y - painter.computeDistanceToActualBaseline(ui.TextBaseline.alphabetic)))
      ..dispose();
  }

  @override
  bool shouldRepaint(covariant _DrawingPainter old) => old.shapes != shapes || old.textStyle != textStyle;
}
