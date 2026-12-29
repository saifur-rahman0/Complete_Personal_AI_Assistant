import 'package:flutter/foundation.dart';
import 'package:personal_ai_assistant_apps/models/entertainment.dart';
import 'package:personal_ai_assistant_apps/services/planner_controller.dart';

/// State controller for the Entertainment Library & Watchlist module.
/// Reuses `apiService.plannerRequest` (gateway `/api/v1/entertainment/...`).
class EntertainmentController extends ChangeNotifier {
  final PlannerRequest _request;
  final String? coverBaseUrl;

  bool isLoading = false;
  String? error;
  String? notice;

  DashboardModel dashboard = const DashboardModel();
  AnalyticsModel analytics = const AnalyticsModel();
  List<MediaSummary> mediaItems = [];
  int mediaTotal = 0;
  int mediaPage = 1;
  int mediaTotalPages = 1;

  List<EntertainmentTaxonomy> taxonomies = [];
  List<WatchStatusModel> statuses = [];
  List<FranchiseModel> franchises = [];
  List<CollectionModel> collections = [];
  List<WatchHistoryModel> history = [];
  List<WatchSessionModel> sessions = [];
  List<EntertainmentReminderModel> reminders = [];

  MediaDetailModel? selectedMedia;
  FranchiseDetailModel? selectedFranchise;
  CollectionDetailModel? selectedCollection;
  MediaSummary? randomPick;
  int randomCandidateCount = 0;

  bool tmdbConfigured = false;
  List<TmdbSearchHit> tmdbResults = [];
  List<ImportPreviewRow> importPreview = [];
  bool gridView = true;

  // Active library filters
  String search = '';
  String? filterType;
  String? filterIndustry;
  String? filterLanguage;
  String? filterCountry;
  String? filterGenre;
  String? filterStatus;
  bool? filterFavorite;
  String sortBy = 'recent_added';

  bool _disposed = false;

  EntertainmentController(this._request, {this.coverBaseUrl});

  List<String> taxNames(String category) =>
      [for (final t in taxonomies) if (t.category == category) t.name];

  Map<String, String> get statusLabelsMap => statuses.isNotEmpty
      ? {for (final s in statuses) s.slug: s.label}
      : watchStatusLabels;

  Future<void> refreshAll() async {
    isLoading = true;
    error = null;
    _notify();
    try {
      final results = await Future.wait([
        _request('GET', 'entertainment/dashboard'),
        _request('GET', 'entertainment/taxonomies'),
        _request('GET', 'entertainment/franchises'),
        _request('GET', 'entertainment/collections'),
        _request('GET', 'entertainment/reminders'),
        _request('GET', 'entertainment/tmdb/status'),
        _request('GET', 'entertainment/statuses'),
      ]);
      if (_disposed) return;
      dashboard = DashboardModel.fromJson(results[0] as Map<String, dynamic>);
      taxonomies = [
        for (final x in results[1] as List<dynamic>)
          EntertainmentTaxonomy.fromJson(x as Map<String, dynamic>),
      ];
      franchises = [
        for (final x in results[2] as List<dynamic>)
          FranchiseModel.fromJson(x as Map<String, dynamic>),
      ];
      collections = [
        for (final x in results[3] as List<dynamic>)
          CollectionModel.fromJson(x as Map<String, dynamic>),
      ];
      reminders = [
        for (final x in results[4] as List<dynamic>)
          EntertainmentReminderModel.fromJson(x as Map<String, dynamic>),
      ];
      tmdbConfigured = (results[5] as Map<String, dynamic>)['configured'] as bool? ?? false;
      statuses = [
        for (final x in results[6] as List<dynamic>)
          WatchStatusModel.fromJson(x as Map<String, dynamic>),
      ];
      await fetchMedia();
    } catch (e) {
      error = 'Could not load entertainment library: $e';
    } finally {
      isLoading = false;
      _notify();
    }
  }

  Future<void> fetchMedia({int page = 1}) async {
    final params = <String, String>{
      'sort_by': sortBy,
      'page': '$page',
      'page_size': '24',
      if (search.trim().isNotEmpty) 'q': search.trim(),
      'content_type': ?filterType,
      'industry': ?filterIndustry,
      'language': ?filterLanguage,
      'country': ?filterCountry,
      'genre': ?filterGenre,
      'watch_status': ?filterStatus,
      if (filterFavorite == true) 'favorite': 'true',
    };
    try {
      final path = Uri(path: 'entertainment/media', queryParameters: params).toString();
      final res = await _request('GET', path) as Map<String, dynamic>;
      if (_disposed) return;
      mediaItems = [
        for (final x in res['items'] as List<dynamic>? ?? [])
          MediaSummary.fromJson(x as Map<String, dynamic>),
      ];
      mediaTotal = (res['total'] as num?)?.toInt() ?? 0;
      mediaPage = (res['page'] as num?)?.toInt() ?? 1;
      mediaTotalPages = (res['total_pages'] as num?)?.toInt() ?? 1;
    } catch (e) {
      error = 'Could not load media list: $e';
    }
    _notify();
  }

  Future<void> refreshAnalytics() async {
    try {
      final res = await _request('GET', 'entertainment/analytics') as Map<String, dynamic>;
      if (_disposed) return;
      analytics = AnalyticsModel.fromJson(res);
      _notify();
    } catch (e) {
      error = 'Could not load analytics: $e';
      _notify();
    }
  }

  Future<void> refreshHistory() async {
    try {
      final res = await Future.wait([
        _request('GET', 'entertainment/history?limit=100'),
        _request('GET', 'entertainment/sessions?limit=100'),
        _request('GET', 'entertainment/reminders?include_completed=true'),
      ]);
      if (_disposed) return;
      history = [
        for (final x in res[0] as List<dynamic>) WatchHistoryModel.fromJson(x as Map<String, dynamic>),
      ];
      sessions = [
        for (final x in res[1] as List<dynamic>) WatchSessionModel.fromJson(x as Map<String, dynamic>),
      ];
      reminders = [
        for (final x in res[2] as List<dynamic>) EntertainmentReminderModel.fromJson(x as Map<String, dynamic>),
      ];
      _notify();
    } catch (e) {
      error = 'Could not load history: $e';
      _notify();
    }
  }

  Future<void> openMedia(String mediaId) async {
    try {
      final res = await _request('GET', 'entertainment/media/$mediaId') as Map<String, dynamic>;
      if (_disposed) return;
      selectedMedia = MediaDetailModel.fromJson(res);
      _notify();
    } catch (e) {
      error = 'Could not open details: $e';
      _notify();
    }
  }

  void closeMedia() {
    selectedMedia = null;
    _notify();
  }

  Future<MediaDetailModel?> createMedia(Map<String, dynamic> body) async {
    try {
      final res = await _request('POST', 'entertainment/media', body: body) as Map<String, dynamic>;
      final created = MediaDetailModel.fromJson(res);
      notice = 'Added "${created.summary.title}".';
      await refreshAll();
      return created;
    } catch (e) {
      error = 'Could not save media: $e';
      _notify();
      return null;
    }
  }

  Future<void> updateMedia(String mediaId, Map<String, dynamic> body) async {
    try {
      final res = await _request('PATCH', 'entertainment/media/$mediaId', body: body) as Map<String, dynamic>;
      selectedMedia = MediaDetailModel.fromJson(res);
      notice = 'Saved changes.';
      await refreshAll();
    } catch (e) {
      error = 'Could not update media: $e';
      _notify();
    }
  }

  Future<void> deleteMedia(String mediaId) async {
    try {
      await _request('DELETE', 'entertainment/media/$mediaId');
      if (selectedMedia?.summary.id == mediaId) selectedMedia = null;
      notice = 'Removed from library.';
      await refreshAll();
    } catch (e) {
      error = 'Could not delete media: $e';
      _notify();
    }
  }

  Future<void> setWatchStatus(String mediaId, String status, {String priority = 'medium'}) async {
    try {
      await _request('POST', 'entertainment/media/$mediaId/watchlist', body: {'status': status, 'priority': priority});
      if (selectedMedia?.summary.id == mediaId) await openMedia(mediaId);
      await refreshAll();
    } catch (e) {
      error = 'Could not update status: $e';
      _notify();
    }
  }

  Future<void> setRating(String mediaId, int score, String review) async {
    try {
      await _request('POST', 'entertainment/media/$mediaId/rating', body: {'score': score, 'review': review});
      if (selectedMedia?.summary.id == mediaId) await openMedia(mediaId);
      await refreshAll();
    } catch (e) {
      error = 'Could not save rating: $e';
      _notify();
    }
  }

  Future<void> toggleFavorite(String mediaId) async {
    try {
      await _request('POST', 'entertainment/media/$mediaId/favorite');
      if (selectedMedia?.summary.id == mediaId) await openMedia(mediaId);
      await refreshAll();
    } catch (e) {
      error = 'Could not toggle favorite: $e';
      _notify();
    }
  }

  Future<void> addNote(String entityType, String entityId, String content) async {
    try {
      await _request('POST', 'entertainment/notes', body: {'entity_type': entityType, 'entity_id': entityId, 'content': content});
      if (entityType == 'media' && selectedMedia?.summary.id == entityId) await openMedia(entityId);
    } catch (e) {
      error = 'Could not save note: $e';
      _notify();
    }
  }

  Future<void> logSession(String mediaId, int durationMinutes, String notes) async {
    try {
      await _request('POST', 'entertainment/sessions', body: {'media_id': mediaId, 'duration_minutes': durationMinutes, 'notes': notes});
      notice = 'Logged ${durationMinutes}m watch session.';
      await refreshHistory();
    } catch (e) {
      error = 'Could not log session: $e';
      _notify();
    }
  }

  // Seasons / Optional Parts / Episodes
  Future<String?> addSeason(
    String mediaId,
    int number,
    String name, {
    int? episodeCount,
    String? releaseDate,
    bool reload = true,
  }) async {
    try {
      final res = await _request('POST', 'entertainment/media/$mediaId/seasons', body: {
        'season_number': number,
        'name': name,
        'episode_count': ?episodeCount,
        'release_date': ?releaseDate,
      }) as Map<String, dynamic>;
      if (reload) await openMedia(mediaId);
      return res['id'] as String?;
    } catch (e) {
      error = 'Could not add season: $e';
      _notify();
      return null;
    }
  }

  Future<void> updateSeason(
    String mediaId,
    String seasonId, {
    String? name,
    String? releaseDate,
    String? status,
    int? episodeCount,
  }) async {
    try {
      await _request('PATCH', 'entertainment/seasons/$seasonId', body: {
        'name': ?name,
        'release_date': releaseDate,
        'status': ?status,
        'episode_count': episodeCount,
      });
      await openMedia(mediaId);
    } catch (e) {
      error = 'Could not update season: $e';
      _notify();
    }
  }

  Future<void> addPart(String mediaId, String seasonId, int partNumber, String name) async {
    try {
      await _request('POST', 'entertainment/seasons/$seasonId/parts', body: {'part_number': partNumber, 'name': name});
      await openMedia(mediaId);
    } catch (e) {
      error = 'Could not add part: $e';
      _notify();
    }
  }

  Future<void> addEpisode(
    String mediaId,
    String seasonId,
    int epNumber,
    String name, {
    String? partId,
    int? runtime,
    bool reload = true,
  }) async {
    try {
      await _request('POST', 'entertainment/seasons/$seasonId/episodes', body: {
        'episode_number': epNumber,
        'name': name,
        'part_id': ?partId,
        'runtime_minutes': ?runtime,
      });
      if (reload) await openMedia(mediaId);
    } catch (e) {
      error = 'Could not add episode: $e';
      _notify();
    }
  }

  Future<void> setEpisodeWatched(String mediaId, String episodeId, bool watched) async {
    try {
      await _request('PATCH', 'entertainment/episodes/$episodeId', body: {'watched': watched});
      await openMedia(mediaId);
      await refreshAll();
    } catch (e) {
      error = 'Could not update episode: $e';
      _notify();
    }
  }

  Future<void> markSeasonWatched(String mediaId, String seasonId, bool watched) async {
    try {
      await _request('POST', 'entertainment/seasons/$seasonId/mark-watched?watched=$watched');
      await openMedia(mediaId);
      await refreshAll();
    } catch (e) {
      error = 'Could not update season: $e';
      _notify();
    }
  }

  // Franchises & Orders
  Future<FranchiseModel?> createFranchise(String name, String description) async {
    try {
      final res = await _request('POST', 'entertainment/franchises', body: {'name': name, 'description': description}) as Map<String, dynamic>;
      final created = FranchiseModel.fromJson(res);
      await refreshAll();
      return created;
    } catch (e) {
      error = 'Could not create franchise: $e';
      _notify();
      return null;
    }
  }

  Future<void> updateFranchise(String franchiseId, String name, String description, String notes) async {
    try {
      await _request('PATCH', 'entertainment/franchises/$franchiseId', body: {'name': name, 'description': description, 'notes': notes});
      notice = 'Updated franchise.';
      await openFranchise(franchiseId);
      await refreshAll();
    } catch (e) {
      error = 'Could not update franchise: $e';
      _notify();
    }
  }

  Future<void> deleteFranchise(String franchiseId) async {
    try {
      await _request('DELETE', 'entertainment/franchises/$franchiseId');
      selectedFranchise = null;
      notice = 'Deleted franchise.';
      await refreshAll();
    } catch (e) {
      error = 'Could not delete franchise: $e';
      _notify();
    }
  }

  Future<void> removeFranchiseMember(String franchiseId, String mediaId) async {
    try {
      final res = await _request('DELETE', 'entertainment/franchises/$franchiseId/members/$mediaId') as Map<String, dynamic>;
      selectedFranchise = FranchiseDetailModel.fromJson(res);
      await refreshAll();
    } catch (e) {
      error = 'Could not remove from franchise: $e';
      _notify();
    }
  }

  Future<void> openFranchise(String franchiseId, {String? orderMode}) async {
    try {
      final q = orderMode != null ? '?order_mode=$orderMode' : '';
      final res = await _request('GET', 'entertainment/franchises/$franchiseId$q') as Map<String, dynamic>;
      selectedFranchise = FranchiseDetailModel.fromJson(res);
      _notify();
    } catch (e) {
      error = 'Could not open franchise: $e';
      _notify();
    }
  }

  Future<void> addFranchiseMember(String franchiseId, String mediaId, {String roleLabel = ''}) async {
    try {
      final res = await _request('POST', 'entertainment/franchises/$franchiseId/members', body: {'media_id': mediaId, 'role_label': roleLabel}) as Map<String, dynamic>;
      selectedFranchise = FranchiseDetailModel.fromJson(res);
      await refreshAll();
    } catch (e) {
      error = 'Could not add to franchise: $e';
      _notify();
    }
  }

  Future<void> saveFranchiseOrder(String franchiseId, String mode, List<String> mediaIds) async {
    try {
      final items = [for (var i = 0; i < mediaIds.length; i++) {'media_id': mediaIds[i], 'order_index': i}];
      final res = await _request('POST', 'entertainment/franchises/$franchiseId/order', body: {'order_mode': mode, 'items': items}) as Map<String, dynamic>;
      selectedFranchise = FranchiseDetailModel.fromJson(res);
      _notify();
    } catch (e) {
      error = 'Could not update watch order: $e';
      _notify();
    }
  }

  // Collections
  Future<CollectionModel?> createCollection(String name, String description) async {
    try {
      final res = await _request('POST', 'entertainment/collections', body: {'name': name, 'description': description}) as Map<String, dynamic>;
      final created = CollectionModel.fromJson(res);
      await refreshAll();
      return created;
    } catch (e) {
      error = 'Could not create collection: $e';
      _notify();
      return null;
    }
  }

  Future<void> updateCollection(String collectionId, String name, String description, String notes) async {
    try {
      await _request('PATCH', 'entertainment/collections/$collectionId', body: {'name': name, 'description': description, 'notes': notes});
      notice = 'Updated collection.';
      await openCollection(collectionId);
      await refreshAll();
    } catch (e) {
      error = 'Could not update collection: $e';
      _notify();
    }
  }

  Future<void> deleteCollection(String collectionId) async {
    try {
      await _request('DELETE', 'entertainment/collections/$collectionId');
      selectedCollection = null;
      notice = 'Deleted collection.';
      await refreshAll();
    } catch (e) {
      error = 'Could not delete collection: $e';
      _notify();
    }
  }

  Future<void> removeCollectionItem(String collectionId, String mediaId) async {
    try {
      final res = await _request('DELETE', 'entertainment/collections/$collectionId/items/$mediaId') as Map<String, dynamic>;
      selectedCollection = CollectionDetailModel.fromJson(res);
      await refreshAll();
    } catch (e) {
      error = 'Could not remove from collection: $e';
      _notify();
    }
  }

  Future<void> autoOrganizeCollections() async {
    isLoading = true;
    error = null;
    _notify();
    try {
      final res = await _request('POST', 'entertainment/collections/auto-organize') as Map<String, dynamic>;
      notice = res['message'] as String? ?? 'Collections updated.';
      await refreshAll();
    } catch (e) {
      error = 'Could not auto-organize collections: $e';
      _notify();
    } finally {
      isLoading = false;
      _notify();
    }
  }

  // Customizable Watch Statuses
  Future<void> createWatchStatus(String label, {String colorHex = '#62B8F5'}) async {
    try {
      await _request('POST', 'entertainment/statuses', body: {'label': label, 'color_hex': colorHex});
      notice = 'Added status "$label".';
      await refreshAll();
    } catch (e) {
      error = 'Could not add status: $e';
      _notify();
    }
  }

  Future<void> updateWatchStatusDef(String statusId, String label, String colorHex) async {
    try {
      await _request('PATCH', 'entertainment/statuses/$statusId', body: {'label': label, 'color_hex': colorHex});
      notice = 'Updated status "$label".';
      await refreshAll();
    } catch (e) {
      error = 'Could not update status: $e';
      _notify();
    }
  }

  Future<void> deleteWatchStatusDef(String statusId) async {
    try {
      await _request('DELETE', 'entertainment/statuses/$statusId');
      notice = 'Deleted status.';
      await refreshAll();
    } catch (e) {
      error = 'Could not delete status: $e';
      _notify();
    }
  }

  Future<void> openCollection(String collectionId) async {
    try {
      final res = await _request('GET', 'entertainment/collections/$collectionId') as Map<String, dynamic>;
      selectedCollection = CollectionDetailModel.fromJson(res);
      _notify();
    } catch (e) {
      error = 'Could not open collection: $e';
      _notify();
    }
  }

  Future<void> addCollectionItem(String collectionId, String mediaId) async {
    try {
      final res = await _request('POST', 'entertainment/collections/$collectionId/items', body: {'media_id': mediaId}) as Map<String, dynamic>;
      selectedCollection = CollectionDetailModel.fromJson(res);
      await refreshAll();
    } catch (e) {
      error = 'Could not add item to collection: $e';
      _notify();
    }
  }

  // Reminders
  Future<void> createReminder(String title, String remindAt, {String? mediaId, String notes = ''}) async {
    try {
      await _request('POST', 'entertainment/reminders', body: {'title': title, 'remind_at': remindAt, 'media_id': ?mediaId, 'notes': notes});
      await refreshAll();
    } catch (e) {
      error = 'Could not create reminder: $e';
      _notify();
    }
  }

  Future<void> completeReminder(String id, bool completed) async {
    try {
      await _request('PATCH', 'entertainment/reminders/$id', body: {'completed': completed});
      await refreshAll();
    } catch (e) {
      error = 'Could not update reminder: $e';
      _notify();
    }
  }

  // Random Watch Picker
  Future<void> pickRandom({
    List<String> contentTypes = const [],
    String? genre,
    String? industry,
    String? language,
    bool favoritesOnly = false,
    bool wantToWatchOnly = false,
    int? maxRuntime,
    List<String> excludeIds = const [],
  }) async {
    try {
      final res = await _request('POST', 'entertainment/random-pick', body: {
        'content_types': contentTypes,
        'genre': ?genre,
        'industry': ?industry,
        'language': ?language,
        'favorites_only': favoritesOnly,
        'want_to_watch_only': wantToWatchOnly,
        'exclude_watched': true,
        'exclude_dropped': true,
        'max_runtime_minutes': ?maxRuntime,
        'exclude_ids': excludeIds,
      }) as Map<String, dynamic>;
      randomCandidateCount = (res['candidate_count'] as num?)?.toInt() ?? 0;
      randomPick = res['item'] is Map<String, dynamic> ? MediaSummary.fromJson(res['item'] as Map<String, dynamic>) : null;
      _notify();
    } catch (e) {
      error = 'Random picker failed: $e';
      _notify();
    }
  }

  // TMDb
  Future<void> searchTmdb(String query) async {
    try {
      final res = await _request('GET', Uri(path: 'entertainment/tmdb/search', queryParameters: {'q': query}).toString());
      tmdbResults = [
        for (final x in res as List<dynamic>) TmdbSearchHit.fromJson(x as Map<String, dynamic>),
      ];
      _notify();
    } catch (e) {
      error = 'TMDb search unavailable: $e';
      _notify();
    }
  }

  Future<List<TmdbSearchHit>> searchTmdbForPicker(String query, {String mediaType = 'multi'}) async {
    final res = await _request(
      'GET',
      Uri(path: 'entertainment/tmdb/search', queryParameters: {'q': query, 'media_type': mediaType}).toString(),
    );
    return [for (final x in res as List<dynamic>) TmdbSearchHit.fromJson(x as Map<String, dynamic>)];
  }

  Future<bool> linkMediaToTmdb(String mediaId, String tmdbId, String mediaType) async {
    isLoading = true;
    error = null;
    _notify();
    try {
      final res = await _request('POST', 'entertainment/media/$mediaId/link-tmdb', body: {
        'tmdb_id': tmdbId,
        'media_type': mediaType,
        'overwrite_manual': true,
      }) as Map<String, dynamic>;
      selectedMedia = MediaDetailModel.fromJson(res);
      notice = 'Linked to TMDb and saved cover image locally.';
      await refreshAll();
      return true;
    } catch (e) {
      error = 'Could not link TMDb match: $e';
      _notify();
      return false;
    } finally {
      isLoading = false;
      _notify();
    }
  }

  Future<void> importTmdb(TmdbSearchHit hit) async {
    try {
      final res = await _request('POST', 'entertainment/tmdb/import', body: {
        'tmdb_id': hit.tmdbId,
        'media_type': hit.mediaType,
        'add_to_watchlist': true,
      }) as Map<String, dynamic>;
      final med = MediaDetailModel.fromJson(res);
      notice = 'Imported "${med.summary.title}" from TMDb.';
      await refreshAll();
    } catch (e) {
      error = 'TMDb import failed: $e';
      _notify();
    }
  }

  Future<void> syncMediaTmdb(String mediaId) async {
    isLoading = true;
    _notify();
    try {
      final res = await _request('POST', 'entertainment/media/$mediaId/auto-sync-tmdb') as Map<String, dynamic>;
      notice = res['message'] as String? ?? 'Metadata synced.';
      await openMedia(mediaId);
      await refreshAll();
    } catch (e) {
      error = 'TMDb sync failed: $e';
      _notify();
    } finally {
      isLoading = false;
      _notify();
    }
  }

  Future<void> bulkSyncTmdb({int limit = 25}) async {
    isLoading = true;
    error = null;
    _notify();
    try {
      final res = await _request('POST', 'entertainment/tmdb/bulk-sync', body: {'limit': limit, 'only_unlinked': true}) as Map<String, dynamic>;
      notice = 'TMDb synced ${res['synced'] ?? 0} title(s) (${res['unmatched'] ?? 0} unmatched, ${res['remaining'] ?? 0} remaining).';
      await refreshAll();
    } catch (e) {
      error = 'Bulk TMDb sync failed: $e';
      _notify();
    } finally {
      isLoading = false;
      _notify();
    }
  }

  Future<void> saveCoverFromUrl(String mediaId, String url, {String kind = 'poster'}) async {
    try {
      final res = await _request('POST', 'entertainment/media/$mediaId/cover', body: {'kind': kind, 'url': url}) as Map<String, dynamic>;
      selectedMedia = MediaDetailModel.fromJson(res);
      notice = 'Cover image saved locally.';
      await refreshAll();
    } catch (e) {
      error = 'Could not save cover image: $e';
      _notify();
    }
  }

  Future<void> backfillCovers() async {
    try {
      final res = await _request('POST', 'entertainment/covers/backfill') as Map<String, dynamic>;
      notice = 'Saved ${res['downloaded'] ?? 0} cover(s) locally (${res['already_local'] ?? 0} already cached).';
      await refreshAll();
    } catch (e) {
      error = 'Could not cache cover images: $e';
      _notify();
    }
  }

  // Microsoft To Do Importer
  Future<void> previewImport(String format, String content, String listName) async {
    try {
      final res = await _request('POST', 'entertainment/import/preview', body: {
        'source_format': format,
        'content': content,
        'default_list_name': listName,
      }) as Map<String, dynamic>;
      importPreview = [
        for (final x in res['items'] as List<dynamic>? ?? [])
          ImportPreviewRow.fromJson(x as Map<String, dynamic>),
      ];
      _notify();
    } catch (e) {
      error = 'Import preview failed: $e';
      _notify();
    }
  }

  Future<String?> confirmImport() async {
    isLoading = true;
    error = null;
    _notify();
    try {
      final items = [
        for (final r in importPreview)
          {
            'title': r.cleanedTitle,
            'content_type': r.inferredType,
            'list_name': r.listName,
            'mapped_status': r.mappedStatus,
            'action': r.action,
            'duplicate_media_id': r.duplicateMediaId,
            'notes': r.notes,
            'add_to_collection': true,
            'add_to_watchlist': true,
          },
      ];
      final res = await _request('POST', 'entertainment/import/confirm', body: {'items': items}) as Map<String, dynamic>;
      importPreview = [];
      await refreshAll();
      return 'Imported ${res['imported']}, merged ${res['merged']}, skipped ${res['skipped']}.';
    } catch (e) {
      error = 'Import failed: $e';
      _notify();
      return null;
    } finally {
      isLoading = false;
      _notify();
    }
  }

  void _notify() {
    if (!_disposed) notifyListeners();
  }

  @override
  void dispose() {
    _disposed = true;
    super.dispose();
  }
}
