import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/services/timeline_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/views/timeline_view.dart';

void main() {
  testWidgets('TimelineView renders Unified Calendar, Kanban, Gantt, and Funnel tabs', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1440, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final now = DateTime.now();
    final todayIso = now.toUtc().toIso8601String();
    final laterIso = now.add(const Duration(days: 4)).toUtc().toIso8601String();

    Future<dynamic> fakeRequest(String method, String path, {Map<String, dynamic>? body}) async {
      if (path == 'timeline/templates') {
        return [
          {'id': 'pt_1', 'kind': 'job_application', 'slug': 'applied', 'label': 'Applied', 'color_hex': '#2DD4BF', 'sort_order': 0, 'is_terminal': false, 'is_default': true},
          {'id': 'pt_2', 'kind': 'job_application', 'slug': 'tech_interview', 'label': 'Tech Interview', 'color_hex': '#A78BFA', 'sort_order': 1, 'is_terminal': false, 'is_default': true},
          {'id': 'pt_3', 'kind': 'job_application', 'slug': 'offer', 'label': 'Offer', 'color_hex': '#52CC7E', 'sort_order': 2, 'is_terminal': true, 'is_default': true},
        ];
      }
      if (path.startsWith('timeline/items')) {
        return [
          {
            'id': 'ti_1',
            'kind': 'job_application',
            'title': 'ML Engineer',
            'organization': 'Pathao',
            'overall_status': 'active',
            'current_phase_type': 'tech_interview',
            'current_phase_label': 'Tech Interview',
            'current_phase_color': '#A78BFA',
            'days_remaining': 4,
            'phase_count': 2,
            'metadata': {'salary': '120k BDT'},
            'phases': [
              {
                'id': 'ph_1',
                'item_id': 'ti_1',
                'phase_type': 'applied',
                'phase_label': 'Applied',
                'color_hex': '#2DD4BF',
                'start_at': todayIso,
                'end_at': todayIso,
                'all_day': true,
                'status': 'done',
              },
              {
                'id': 'ph_2',
                'item_id': 'ti_1',
                'phase_type': 'tech_interview',
                'phase_label': 'Tech Interview',
                'color_hex': '#A78BFA',
                'title': 'System Design',
                'start_at': todayIso,
                'end_at': laterIso,
                'all_day': true,
                'status': 'active',
              },
            ],
          }
        ];
      }
      if (path.startsWith('timeline/metrics')) {
        return {
          'kind': 'job_application',
          'total_items': 1,
          'total_active': 1,
          'waiting_response': 0,
          'offers': 0,
          'interviews_this_week': 1,
          'deadlines_next_7d': 1,
          'overdue_count': 0,
          'response_rate_pct': 100.0,
          'funnel_steps': [
            {'slug': 'applied', 'label': 'Applied', 'color_hex': '#2DD4BF', 'reached_count': 1, 'current_count': 0, 'conversion_pct': 100.0},
            {'slug': 'tech_interview', 'label': 'Tech Interview', 'color_hex': '#A78BFA', 'reached_count': 1, 'current_count': 1, 'conversion_pct': 100.0},
          ],
          'upcoming_deadlines': [],
        };
      }
      if (path.startsWith('timeline/calendar')) {
        return {
          'start': todayIso,
          'end': laterIso,
          'counts_by_source': {'job_phase': 1, 'movie_release': 1, 'reminder': 1},
          'warnings': [],
          'items': [
            {
              'id': 'job_phase:ph_2',
              'source': 'job_phase',
              'source_id': 'ph_2',
              'title': 'Pathao — ML Engineer',
              'subtitle': 'System Design',
              'start_at': todayIso,
              'end_at': laterIso,
              'all_day': true,
              'color_hex': '#A78BFA',
              'status': 'active',
              'is_range': true,
              'is_overdue': false,
              'deep_link_tab': 'timeline',
              'deep_link_id': 'ti_1',
            },
            {
              'id': 'movie_release:m1',
              'source': 'movie_release',
              'source_id': 'm1',
              'title': 'Dune Part Three',
              'subtitle': 'Release • Movie',
              'start_at': todayIso,
              'all_day': true,
              'color_hex': '#A78BFA',
              'status': 'want_to_watch',
              'is_range': false,
              'is_overdue': false,
              'deep_link_tab': 'entertainment',
              'deep_link_id': 'm1',
            },
            {
              'id': 'reminder:r1',
              'source': 'reminder',
              'source_id': 'r1',
              'title': 'Call recruiter',
              'subtitle': 'Reminder',
              'start_at': todayIso,
              'all_day': false,
              'color_hex': '#F2B84B',
              'status': 'pending',
              'is_range': false,
              'is_overdue': false,
              'deep_link_tab': 'planner',
              'deep_link_id': 'r1',
            },
          ],
        };
      }
      return {};
    }

    final controller = TimelineController(fakeRequest);
    await tester.pumpWidget(MaterialApp(
      theme: buildHudTheme(),
      home: Scaffold(body: TimelineView(controller: controller)),
    ));
    await tester.pumpAndSettle();

    // 1. Unified Calendar tab (default)
    expect(find.text('Calendar & Pipeline'), findsOneWidget);
    expect(find.text('Jobs & Ranges (1)'), findsOneWidget);
    expect(find.text('Movies (1)'), findsOneWidget);
    expect(find.text('Pathao — ML Engineer'), findsWidgets);
    expect(find.text('Dune Part Three'), findsWidgets);

    // 2. Kanban tab
    await tester.tap(find.text('Kanban'));
    await tester.pumpAndSettle();
    expect(find.text('Applied'), findsOneWidget);
    expect(find.text('Tech Interview'), findsOneWidget);
    expect(find.text('ML Engineer'), findsOneWidget);
    expect(find.text('120k BDT'), findsOneWidget);
    // Grid toggle shows all columns simultaneously
    await tester.tap(find.byTooltip('Show all columns in grid'));
    await tester.pumpAndSettle();
    expect(find.text('Offer'), findsOneWidget);

    // 3. Gantt tab
    await tester.tap(find.text('Gantt'));
    await tester.pumpAndSettle();
    expect(find.text('Start → End Timeline'), findsOneWidget);
    expect(find.text('Today'), findsNWidgets(2));
    expect(find.text('Quarter'), findsOneWidget);
    expect(find.text('All Phases'), findsOneWidget);

    // 4. Funnel tab
    await tester.tap(find.text('Funnel'));
    await tester.pumpAndSettle();
    expect(find.text('Phase Funnel'), findsOneWidget);
    expect(find.text('100%'), findsOneWidget);

    controller.dispose();
  });

  testWidgets('Category-specific forms, optional phases, and editable phase manager work', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1440, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final createdBodies = <Map<String, dynamic>>[];

    Future<dynamic> fakeRequest(String method, String path, {Map<String, dynamic>? body}) async {
      if (path == 'timeline/templates') {
        return [
          {'id': 'pt_j1', 'kind': 'job_application', 'slug': 'applied', 'label': 'Applied', 'color_hex': '#2DD4BF', 'sort_order': 0, 'is_terminal': false, 'is_default': true},
          {'id': 'pt_s1', 'kind': 'subscription', 'slug': 'active', 'label': 'Active', 'color_hex': '#2DD4BF', 'sort_order': 0, 'is_terminal': false, 'is_default': true},
          {'id': 'pt_s2', 'kind': 'subscription', 'slug': 'renewal_due', 'label': 'Renewal Due', 'color_hex': '#F2B84B', 'sort_order': 1, 'is_terminal': false, 'is_default': true},
          {'id': 'pt_e1', 'kind': 'exam', 'slug': 'prep', 'label': 'Prep', 'color_hex': '#62B8F5', 'sort_order': 0, 'is_terminal': false, 'is_default': true},
        ];
      }
      if (method == 'POST' && path == 'timeline/items') {
        createdBodies.add(Map<String, dynamic>.from(body ?? const {}));
        return {
          'id': 'ti_new',
          'kind': body?['kind'] ?? 'subscription',
          'title': body?['title'] ?? 'Netflix',
          'overall_status': 'active',
          'phases': [],
        };
      }
      if (path.startsWith('timeline/items')) return [];
      if (path.startsWith('timeline/metrics')) {
        return {
          'total_items': 0,
          'total_active': 0,
          'waiting_response': 0,
          'offers': 0,
          'interviews_this_week': 0,
          'deadlines_next_7d': 0,
          'overdue_count': 0,
          'funnel_steps': [],
          'upcoming_deadlines': [],
        };
      }
      if (path.startsWith('timeline/calendar')) {
        return {'counts_by_source': {}, 'warnings': [], 'items': []};
      }
      return {};
    }

    final controller = TimelineController(fakeRequest);
    await tester.pumpWidget(MaterialApp(
      theme: buildHudTheme(),
      home: Scaffold(body: TimelineView(controller: controller)),
    ));
    await tester.pumpAndSettle();

    // Open Phases manager and verify Edit button exists even on default template
    await tester.tap(find.text('Phases'));
    await tester.pumpAndSettle();
    expect(find.byTooltip('Edit phase'), findsWidgets);
    await tester.tap(find.text('Close'));
    await tester.pumpAndSettle();

    // Switch to Subscriptions -> singular "New Subscription" button & dialog
    await tester.tap(find.text('Jobs'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Subscriptions').last);
    await tester.pumpAndSettle();
    expect(find.text('New Subscription'), findsOneWidget);

    await tester.tap(find.text('New Subscription'));
    await tester.pumpAndSettle();
    expect(find.text('Billing Cycle'), findsOneWidget);
    expect(find.text('Price / Amount'), findsOneWidget);
    expect(find.text('Auto-Renew'), findsOneWidget);
    expect(find.text('Optional Phases'), findsOneWidget);

    // Save with 0 phases (optional!) -> initial_phase_type must NOT be sent
    await tester.enterText(find.widgetWithText(TextField, 'Service Name *'), 'Spotify');
    await tester.enterText(find.widgetWithText(TextField, 'Price / Amount'), '120 BDT');
    await tester.tap(find.text('Create'));
    await tester.pumpAndSettle();

    expect(createdBodies.length, 1);
    expect(createdBodies.first['kind'], 'subscription');
    expect(createdBodies.first['title'], 'Spotify');
    expect(createdBodies.first.containsKey('initial_phase_type'), isFalse);
    expect((createdBodies.first['metadata'] as Map)['price'], '120 BDT');

    // Re-open dialog, switch category to Exams -> dynamic fields change
    await tester.tap(find.text('New Subscription'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('Subscriptions').last);
    await tester.pumpAndSettle();
    await tester.tap(find.text('Exams').last);
    await tester.pumpAndSettle();
    expect(find.text('Exam Name *'), findsOneWidget);
    expect(find.text('Test Center'), findsOneWidget);
    expect(find.text('Target Score'), findsOneWidget);

    await tester.tap(find.text('Cancel'));
    await tester.pumpAndSettle();
    controller.dispose();
  });

  testWidgets('Inline Calendar editing works for cross-category items, phases, and reminders', (WidgetTester tester) async {
    tester.view.physicalSize = const Size(1440, 900);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.resetPhysicalSize);
    addTearDown(tester.view.resetDevicePixelRatio);

    final now = DateTime.now();
    final todayIso = now.toUtc().toIso8601String();
    final patchedReminders = <Map<String, dynamic>>[];

    Future<dynamic> fakeRequest(String method, String path, {Map<String, dynamic>? body}) async {
      if (path == 'timeline/templates') {
        return [
          {'id': 'pt_e1', 'kind': 'exam', 'slug': 'prep', 'label': 'Prep', 'color_hex': '#62B8F5', 'sort_order': 0, 'is_terminal': false, 'is_default': true},
        ];
      }
      if (method == 'GET' && path == 'timeline/items/ti_exam_1') {
        return {
          'id': 'ti_exam_1',
          'kind': 'exam',
          'title': 'IELTS Academic',
          'organization': 'British Council',
          'overall_status': 'active',
          'current_phase_type': 'prep',
          'current_phase_label': 'Prep',
          'current_phase_color': '#62B8F5',
          'phase_count': 1,
          'phases': [
            {
              'id': 'ph_e1',
              'item_id': 'ti_exam_1',
              'phase_type': 'prep',
              'phase_label': 'Prep',
              'color_hex': '#62B8F5',
              'start_at': todayIso,
              'all_day': true,
              'status': 'active',
            },
          ],
        };
      }
      if (path.startsWith('timeline/items')) return [];
      if (path.startsWith('timeline/metrics')) {
        return {
          'total_items': 0,
          'total_active': 0,
          'waiting_response': 0,
          'offers': 0,
          'interviews_this_week': 0,
          'deadlines_next_7d': 0,
          'overdue_count': 0,
          'funnel_steps': [],
          'upcoming_deadlines': [],
        };
      }
      if (path.startsWith('timeline/calendar')) {
        return {
          'counts_by_source': {'job_phase': 1, 'reminder': 1},
          'warnings': [],
          'items': [
            {
              'id': 'job_phase:ph_e1',
              'source': 'job_phase',
              'source_id': 'ph_e1',
              'title': 'British Council — IELTS Academic',
              'subtitle': 'Prep',
              'start_at': todayIso,
              'all_day': true,
              'color_hex': '#62B8F5',
              'status': 'active',
              'is_range': false,
              'is_overdue': false,
              'deep_link_tab': 'timeline',
              'deep_link_id': 'ti_exam_1',
            },
            {
              'id': 'reminder:r_1',
              'source': 'reminder',
              'source_id': 'r_1',
              'title': 'Call recruiter',
              'subtitle': 'Reminder',
              'start_at': todayIso,
              'all_day': false,
              'color_hex': '#F2B84B',
              'status': 'pending',
              'is_range': false,
              'is_overdue': false,
              'deep_link_tab': 'planner',
              'deep_link_id': 'r_1',
            },
          ],
        };
      }
      if (method == 'GET' && path == 'reminders/r_1') {
        return {
          'id': 'r_1',
          'title': 'Call recruiter',
          'description': 'Confirm interview slot',
          'trigger_at': todayIso,
        };
      }
      if (method == 'PATCH' && path == 'reminders/r_1') {
        patchedReminders.add(Map<String, dynamic>.from(body ?? const {}));
        return {'id': 'r_1', ...?body};
      }
      return {};
    }

    final controller = TimelineController(fakeRequest);
    await tester.pumpWidget(MaterialApp(
      theme: buildHudTheme(),
      home: Scaffold(body: TimelineView(controller: controller)),
    ));
    await tester.pumpAndSettle();

    // 1. Tap cross-category exam event in day panel -> fetches via GET timeline/items/ti_exam_1
    await tester.tap(find.text('British Council — IELTS Academic').last);
    await tester.pumpAndSettle();
    expect(find.text('Phases Timeline'), findsOneWidget);
    expect(find.text('Add Phase'), findsOneWidget);
    expect(find.byTooltip('Edit phase'), findsOneWidget);
    await tester.tap(find.text('Close'));
    await tester.pumpAndSettle();

    // 2. Tap reminder event in day panel -> opens Edit Reminder inline & PATCHes
    await tester.tap(find.text('Call recruiter').last);
    await tester.pumpAndSettle();
    expect(find.text('Edit Reminder'), findsOneWidget);
    await tester.enterText(find.widgetWithText(TextField, 'Title *'), 'Call HR lead');
    await tester.tap(find.text('Save'));
    await tester.pumpAndSettle();
    expect(patchedReminders.length, 1);
    expect(patchedReminders.first['title'], 'Call HR lead');

    controller.dispose();
  });
}
