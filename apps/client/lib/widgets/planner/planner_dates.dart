/// Short date texts for the planner. All of them use the local clock.
const _months = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const _weekdays = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];

DateTime dayOf(DateTime time) {
  final local = time.toLocal();
  return DateTime(local.year, local.month, local.day);
}

/// Whole days between today and the given time; negative for the past.
int daysFromToday(DateTime time, DateTime now) {
  final a = dayOf(time), b = dayOf(now);
  return DateTime.utc(a.year, a.month, a.day).difference(DateTime.utc(b.year, b.month, b.day)).inDays;
}

String dayLabel(DateTime time, DateTime now) {
  final local = time.toLocal();
  switch (daysFromToday(time, now)) {
    case 0:
      return 'Today';
    case 1:
      return 'Tomorrow';
    case -1:
      return 'Yesterday';
  }
  final year = local.year == now.year ? '' : ' ${local.year}';
  return '${_weekdays[local.weekday - 1]}, ${local.day} ${_months[local.month - 1]}$year';
}

String clockLabel(DateTime time) {
  final local = time.toLocal();
  final hour = local.hour % 12 == 0 ? 12 : local.hour % 12;
  return '$hour:${local.minute.toString().padLeft(2, '0')} ${local.hour >= 12 ? 'PM' : 'AM'}';
}

String whenLabel(DateTime time, DateTime now, {bool allDay = false}) =>
    allDay ? dayLabel(time, now) : '${dayLabel(time, now)}, ${clockLabel(time)}';
