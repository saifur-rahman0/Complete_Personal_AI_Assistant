import 'dart:async';
import 'package:flutter/foundation.dart';
import 'package:flutter/widgets.dart';

/// How often an animation repaints. Every pace is a multiple of the same beat, see [HudClock].
enum HudPace {
  /// 24 times a second, for the hologram while someone is talking.
  lively(1),

  /// 12 times a second, for the hologram at rest.
  calm(2),

  /// 6 times a second, for slow background decoration.
  slow(4);

  final int beats;

  const HudPace(this.beats);
}

/// Gives an animated painter the elapsed time without keeping the PC busy.
///
/// The assistant runs next to several services on ordinary laptops. All clocks share one timer, so their repaints
/// fall into the same frame, and the timer stops when nothing is animated.
class HudClock extends StatefulWidget {
  final bool active;
  final HudPace pace;
  final Widget Function(BuildContext context, ValueListenable<double> seconds) builder;

  const HudClock({super.key, required this.builder, this.active = true, this.pace = HudPace.slow});

  @override
  State<HudClock> createState() => _HudClockState();
}

class _Beat {
  static const perSecond = 24;
  static final Set<_HudClockState> _clocks = {};
  static Timer? _timer;
  static int _count = 0;

  static void add(_HudClockState clock) {
    _clocks.add(clock);
    _timer ??= Timer.periodic(const Duration(milliseconds: 1000 ~/ perSecond), (_) {
      _count++;
      for (final clock in _clocks) {
        clock._onBeat(_count);
      }
    });
  }

  static void remove(_HudClockState clock) {
    _clocks.remove(clock);
    if (_clocks.isEmpty) {
      _timer?.cancel();
      _timer = null;
    }
  }
}

class _HudClockState extends State<HudClock> {
  // Starts away from zero so that a paused animation still shows a natural pose.
  final ValueNotifier<double> _seconds = ValueNotifier<double>(4.0);

  void _onBeat(int count) {
    final beats = widget.pace.beats;
    if (count % beats == 0) _seconds.value += beats / _Beat.perSecond;
  }

  void _sync() {
    final run = widget.active && TickerMode.valuesOf(context).enabled && !MediaQuery.disableAnimationsOf(context);
    run ? _Beat.add(this) : _Beat.remove(this);
  }

  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _sync();
  }

  @override
  void didUpdateWidget(covariant HudClock oldWidget) {
    super.didUpdateWidget(oldWidget);
    _sync();
  }

  @override
  void dispose() {
    _Beat.remove(this);
    _seconds.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => RepaintBoundary(child: widget.builder(context, _seconds));
}
