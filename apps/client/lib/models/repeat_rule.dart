/// How often a reminder or task comes back. The names match the service.
enum RepeatFrequency {
  hourly('hour', 'Every hour'),
  daily('day', 'Every day'),
  weekdays('workday', 'Every workday (Sun–Thu)'),
  weekly('week', 'Every week'),
  monthly('month', 'Every month'),
  yearly('year', 'Every year');

  final String unit;
  final String label;

  const RepeatFrequency(this.unit, this.label);
}

class RepeatRule {
  final RepeatFrequency frequency;
  final int interval;

  /// Only for weekly rules: 0 is Monday, 6 is Sunday.
  final List<int> weekdays;
  final String? until;

  const RepeatRule({required this.frequency, this.interval = 1, this.weekdays = const [], this.until});

  static RepeatRule? tryParse(Object? json) {
    if (json is! Map<String, dynamic>) return null;
    final frequency = RepeatFrequency.values.asNameMap()[json['frequency']];
    if (frequency == null) return null;
    return RepeatRule(
      frequency: frequency,
      interval: (json['interval'] as num?)?.toInt() ?? 1,
      weekdays: ((json['weekdays'] as List<dynamic>?) ?? []).cast<int>(),
      until: json['until'] as String?,
    );
  }

  Map<String, dynamic> toJson() => {
        'frequency': frequency.name,
        'interval': interval,
        'weekdays': weekdays,
        'until': until,
      };

  String get label {
    const names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
    final days = frequency == RepeatFrequency.weekly && weekdays.isNotEmpty
        ? ' on ${weekdays.map((d) => names[d]).join(', ')}'
        : '';
    if (interval == 1 || frequency == RepeatFrequency.weekdays) return '${frequency.label}$days';
    return 'Every $interval ${frequency.unit}s$days';
  }
}
