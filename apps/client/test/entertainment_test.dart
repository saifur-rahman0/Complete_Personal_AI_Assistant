import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/services/entertainment_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/views/entertainment_view.dart';

EntertainmentController _fakeController() {
  return EntertainmentController((method, path, {body}) async {
    if (path.startsWith('entertainment/dashboard')) {
      return {
        'total_movies': 1,
        'movies_watched': 1,
        'movies_pending': 0,
        'series_in_progress': 1,
        'series_completed': 0,
        'total_episodes_watched': 1,
        'watchlist_count': 2,
        'favorites_count': 1,
        'recently_added': [
          {
            'id': 'med_1',
            'title': 'Inception',
            'content_type': 'movie',
            'release_year': 2010,
            'genres': ['Sci-Fi'],
            'industries': ['Hollywood'],
            'watch_status': 'completed',
            'personal_rating': 10,
            'is_favorite': true,
          },
        ],
        'continue_watching': [],
        'want_to_watch': [],
        'recently_watched': [],
        'favorite_movies': [],
        'favorite_series': [],
        'upcoming_releases': [],
        'recent_franchises': [],
        'tmdb_configured': false,
      };
    }
    if (path.startsWith('entertainment/media/med_2')) {
      return {
        'id': 'med_2',
        'title': 'Attack on Titan',
        'content_type': 'anime',
        'genres': ['Action'],
        'industries': ['Japanese'],
        'external_ids': [],
        'manually_edited_fields': [],
        'seasons': [
          {
            'id': 'sea_1',
            'media_id': 'med_2',
            'season_number': 1,
            'name': 'Season 1',
            'watched_episodes': 1,
            'total_trackable_episodes': 2,
            'completion_pct': 50.0,
            'parts': [
              {
                'id': 'prt_1',
                'season_id': 'sea_1',
                'part_number': 1,
                'name': 'Part 1',
                'watched_episodes': 1,
                'total_trackable_episodes': 2,
                'completion_pct': 50.0,
                'episodes': [
                  {'id': 'ep_1', 'season_id': 'sea_1', 'part_id': 'prt_1', 'episode_number': 1, 'name': 'To You', 'watched': true},
                  {'id': 'ep_2', 'season_id': 'sea_1', 'part_id': 'prt_1', 'episode_number': 2, 'name': 'That Day', 'watched': false},
                ],
              },
            ],
            'episodes': [],
          },
        ],
        'series_progress': {
          'watched_episodes': 1,
          'unwatched_episodes': 1,
          'total_trackable_episodes': 2,
          'completion_pct': 50.0,
          'next_unwatched_episode': {'id': 'ep_2', 'season_id': 'sea_1', 'episode_number': 2, 'name': 'That Day', 'watched': false},
        },
        'franchises': [],
        'relationships': [],
        'collections': [],
        'notes': [],
        'recent_history': [],
      };
    }
    if (path.startsWith('entertainment/media')) {
      return {
        'items': [
          {
            'id': 'med_1',
            'title': 'Inception',
            'content_type': 'movie',
            'release_year': 2010,
            'genres': ['Sci-Fi'],
            'industries': ['Hollywood'],
            'watch_status': 'completed',
            'personal_rating': 10,
            'is_favorite': true,
          },
          {
            'id': 'med_2',
            'title': 'Attack on Titan',
            'content_type': 'anime',
            'release_year': 2013,
            'genres': ['Action'],
            'industries': ['Japanese'],
            'watch_status': 'watching',
            'watched_episodes': 1,
            'total_episodes': 2,
            'progress_pct': 50.0,
          },
        ],
        'total': 2,
        'page': 1,
        'page_size': 24,
        'total_pages': 1,
      };
    }
    if (path.startsWith('entertainment/taxonomies')) {
      return [
        {'id': 't1', 'category': 'industry', 'name': 'Hollywood', 'slug': 'hollywood'},
        {'id': 't2', 'category': 'genre', 'name': 'Sci-Fi', 'slug': 'sci-fi'},
      ];
    }
    if (path.startsWith('entertainment/tmdb/status')) return {'configured': false};
    if (path.startsWith('entertainment/random-pick')) {
      return {
        'candidate_count': 1,
        'item': {'id': 'med_2', 'title': 'Attack on Titan', 'content_type': 'anime', 'release_year': 2013},
      };
    }
    return [];
  });
}

void main() {
  testWidgets('EntertainmentView renders dashboard, library, series parts, and random picker', (tester) async {
    tester.view.physicalSize = const Size(1280, 800);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);

    final ctrl = _fakeController();
    addTearDown(ctrl.dispose);

    await tester.pumpWidget(MaterialApp(theme: buildHudTheme(), home: Scaffold(body: EntertainmentView(controller: ctrl))));
    await tester.pumpAndSettle();

    expect(find.text('Entertainment'), findsOneWidget);
    expect(find.text('Local Mode'), findsOneWidget);
    expect(find.text('Inception'), findsWidgets);

    await tester.tap(find.text('Library'));
    await tester.pumpAndSettle();
    expect(find.text('Attack on Titan'), findsOneWidget);

    await tester.tap(find.text('Attack on Titan'));
    await tester.pumpAndSettle();
    expect(find.text('Part 1 (1/2)'), findsOneWidget);
    expect(find.text('Watch E2'), findsOneWidget);
    expect(find.byTooltip('Edit season / year'), findsOneWidget);

    await tester.tap(find.byTooltip('Edit media'));
    await tester.pumpAndSettle();
    expect(find.text('Edit "Attack on Titan"'), findsOneWidget);
    expect(find.text('Save Changes'), findsOneWidget);
  });
}
