/// Typed Flutter models for the Personal Entertainment Library & Watchlist Management System.
library;

const Map<String, String> contentTypeLabels = {
  'movie': 'Movie',
  'tv_series': 'TV Series',
  'web_series': 'Web Series',
  'anime': 'Anime',
  'documentary': 'Documentary',
  'short_film': 'Short Film',
  'reality_show': 'Reality Show',
  'tv_show': 'TV Show',
  'other': 'Other',
};

const Map<String, String> watchStatusLabels = {
  'want_to_watch': 'Want to Watch',
  'watching': 'Watching',
  'completed': 'Completed',
  'on_hold': 'On Hold',
  'dropped': 'Dropped',
  'rewatching': 'Rewatching',
};

const Map<String, String> priorityLabels = {
  'low': 'Low',
  'medium': 'Medium',
  'high': 'High',
  'urgent': 'Urgent',
};

const Map<String, String> relationshipLabels = {
  'sequel': 'Sequel',
  'prequel': 'Prequel',
  'spin_off': 'Spin-off',
  'reboot': 'Reboot',
  'remake': 'Remake',
  'shared_universe': 'Shared Universe',
  'crossover': 'Crossover',
  'related': 'Related',
  'adaptation': 'Adaptation',
  'part_of': 'Part Of',
};

class WatchStatusModel {
  final String id;
  final String slug;
  final String label;
  final String colorHex;
  final int sortOrder;
  final bool isDefault;

  const WatchStatusModel({
    required this.id,
    required this.slug,
    required this.label,
    this.colorHex = '#62B8F5',
    this.sortOrder = 0,
    this.isDefault = false,
  });

  factory WatchStatusModel.fromJson(Map<String, dynamic> j) => WatchStatusModel(
        id: j['id'] as String? ?? '',
        slug: j['slug'] as String? ?? '',
        label: j['label'] as String? ?? '',
        colorHex: j['color_hex'] as String? ?? '#62B8F5',
        sortOrder: (j['sort_order'] as num?)?.toInt() ?? 0,
        isDefault: j['is_default'] as bool? ?? false,
      );
}

class EntertainmentTaxonomy {
  final String id;
  final String category;
  final String name;
  final String slug;
  final bool isCustom;

  const EntertainmentTaxonomy({
    required this.id,
    required this.category,
    required this.name,
    required this.slug,
    this.isCustom = false,
  });

  factory EntertainmentTaxonomy.fromJson(Map<String, dynamic> j) => EntertainmentTaxonomy(
        id: j['id'] as String? ?? '',
        category: j['category'] as String? ?? '',
        name: j['name'] as String? ?? '',
        slug: j['slug'] as String? ?? '',
        isCustom: j['is_custom'] as bool? ?? false,
      );
}

class MediaSummary {
  final String id;
  final String title;
  final String? originalTitle;
  final String contentType;
  final String overview;
  final String? posterUrl;
  final String? backdropUrl;
  final String? releaseDate;
  final int? releaseYear;
  final int? runtimeMinutes;
  final String? originalLanguage;
  final List<String> genres;
  final List<String> industries;
  final List<String> languages;
  final List<String> countries;
  final String? watchStatus;
  final String? priority;
  final int? personalRating;
  final double? externalRating;
  final bool isFavorite;
  final int rewatchCount;
  final double? progressPct;
  final int watchedEpisodes;
  final int totalEpisodes;
  final List<String> franchiseNames;
  final String metadataProvider;

  const MediaSummary({
    required this.id,
    required this.title,
    this.originalTitle,
    required this.contentType,
    this.overview = '',
    this.posterUrl,
    this.backdropUrl,
    this.releaseDate,
    this.releaseYear,
    this.runtimeMinutes,
    this.originalLanguage,
    this.genres = const [],
    this.industries = const [],
    this.languages = const [],
    this.countries = const [],
    this.watchStatus,
    this.priority,
    this.personalRating,
    this.externalRating,
    this.isFavorite = false,
    this.rewatchCount = 0,
    this.progressPct,
    this.watchedEpisodes = 0,
    this.totalEpisodes = 0,
    this.franchiseNames = const [],
    this.metadataProvider = 'manual',
  });

  String get typeLabel => contentTypeLabels[contentType] ?? contentType;
  String get statusLabel => watchStatus == null ? 'Library' : (watchStatusLabels[watchStatus!] ?? watchStatus!);

  factory MediaSummary.fromJson(Map<String, dynamic> j) => MediaSummary(
        id: j['id'] as String? ?? '',
        title: j['title'] as String? ?? '',
        originalTitle: j['original_title'] as String?,
        contentType: j['content_type'] as String? ?? 'movie',
        overview: j['overview'] as String? ?? '',
        posterUrl: j['poster_url'] as String?,
        backdropUrl: j['backdrop_url'] as String?,
        releaseDate: j['release_date'] as String?,
        releaseYear: (j['release_year'] as num?)?.toInt(),
        runtimeMinutes: (j['runtime_minutes'] as num?)?.toInt(),
        originalLanguage: j['original_language'] as String?,
        genres: _strList(j['genres']),
        industries: _strList(j['industries']),
        languages: _strList(j['languages']),
        countries: _strList(j['countries']),
        watchStatus: j['watch_status'] as String?,
        priority: j['priority'] as String?,
        personalRating: (j['personal_rating'] as num?)?.toInt(),
        externalRating: (j['external_rating'] as num?)?.toDouble(),
        isFavorite: j['is_favorite'] as bool? ?? false,
        rewatchCount: (j['rewatch_count'] as num?)?.toInt() ?? 0,
        progressPct: (j['progress_pct'] as num?)?.toDouble(),
        watchedEpisodes: (j['watched_episodes'] as num?)?.toInt() ?? 0,
        totalEpisodes: (j['total_episodes'] as num?)?.toInt() ?? 0,
        franchiseNames: _strList(j['franchise_names']),
        metadataProvider: j['metadata_provider'] as String? ?? 'manual',
      );
}

class EpisodeModel {
  final String id;
  final String seasonId;
  final String? partId;
  final int episodeNumber;
  final String name;
  final String overview;
  final String? airDate;
  final int? runtimeMinutes;
  final bool watched;
  final String? watchedAt;
  final int rewatchCount;
  final String notes;

  const EpisodeModel({
    required this.id,
    required this.seasonId,
    this.partId,
    required this.episodeNumber,
    required this.name,
    this.overview = '',
    this.airDate,
    this.runtimeMinutes,
    this.watched = false,
    this.watchedAt,
    this.rewatchCount = 0,
    this.notes = '',
  });

  factory EpisodeModel.fromJson(Map<String, dynamic> j) => EpisodeModel(
        id: j['id'] as String? ?? '',
        seasonId: j['season_id'] as String? ?? '',
        partId: j['part_id'] as String?,
        episodeNumber: (j['episode_number'] as num?)?.toInt() ?? 0,
        name: j['name'] as String? ?? '',
        overview: j['overview'] as String? ?? '',
        airDate: j['air_date'] as String?,
        runtimeMinutes: (j['runtime_minutes'] as num?)?.toInt(),
        watched: j['watched'] as bool? ?? false,
        watchedAt: j['watched_at'] as String?,
        rewatchCount: (j['rewatch_count'] as num?)?.toInt() ?? 0,
        notes: j['notes'] as String? ?? '',
      );
}

class SeasonPartModel {
  final String id;
  final String seasonId;
  final int partNumber;
  final String name;
  final List<EpisodeModel> episodes;
  final int watchedEpisodes;
  final int totalTrackableEpisodes;
  final double? completionPct;

  const SeasonPartModel({
    required this.id,
    required this.seasonId,
    required this.partNumber,
    required this.name,
    this.episodes = const [],
    this.watchedEpisodes = 0,
    this.totalTrackableEpisodes = 0,
    this.completionPct,
  });

  factory SeasonPartModel.fromJson(Map<String, dynamic> j) => SeasonPartModel(
        id: j['id'] as String? ?? '',
        seasonId: j['season_id'] as String? ?? '',
        partNumber: (j['part_number'] as num?)?.toInt() ?? 1,
        name: j['name'] as String? ?? '',
        episodes: _objList(j['episodes'], EpisodeModel.fromJson),
        watchedEpisodes: (j['watched_episodes'] as num?)?.toInt() ?? 0,
        totalTrackableEpisodes: (j['total_trackable_episodes'] as num?)?.toInt() ?? 0,
        completionPct: (j['completion_pct'] as num?)?.toDouble(),
      );
}

class SeasonModel {
  final String id;
  final String mediaId;
  final int seasonNumber;
  final String name;
  final String overview;
  final String? releaseDate;
  final int? episodeCount;
  final String status;
  final List<SeasonPartModel> parts;
  final List<EpisodeModel> episodes;
  final int watchedEpisodes;
  final int totalTrackableEpisodes;
  final double? completionPct;

  const SeasonModel({
    required this.id,
    required this.mediaId,
    required this.seasonNumber,
    required this.name,
    this.overview = '',
    this.releaseDate,
    this.episodeCount,
    this.status = 'unknown',
    this.parts = const [],
    this.episodes = const [],
    this.watchedEpisodes = 0,
    this.totalTrackableEpisodes = 0,
    this.completionPct,
  });

  factory SeasonModel.fromJson(Map<String, dynamic> j) => SeasonModel(
        id: j['id'] as String? ?? '',
        mediaId: j['media_id'] as String? ?? '',
        seasonNumber: (j['season_number'] as num?)?.toInt() ?? 0,
        name: j['name'] as String? ?? '',
        overview: j['overview'] as String? ?? '',
        releaseDate: j['release_date'] as String?,
        episodeCount: (j['episode_count'] as num?)?.toInt(),
        status: j['status'] as String? ?? 'unknown',
        parts: _objList(j['parts'], SeasonPartModel.fromJson),
        episodes: _objList(j['episodes'], EpisodeModel.fromJson),
        watchedEpisodes: (j['watched_episodes'] as num?)?.toInt() ?? 0,
        totalTrackableEpisodes: (j['total_trackable_episodes'] as num?)?.toInt() ?? 0,
        completionPct: (j['completion_pct'] as num?)?.toDouble(),
      );
}

class SeriesProgressModel {
  final int watchedEpisodes;
  final int unwatchedEpisodes;
  final int totalTrackableEpisodes;
  final double? completionPct;
  final EpisodeModel? nextUnwatchedEpisode;

  const SeriesProgressModel({
    this.watchedEpisodes = 0,
    this.unwatchedEpisodes = 0,
    this.totalTrackableEpisodes = 0,
    this.completionPct,
    this.nextUnwatchedEpisode,
  });

  factory SeriesProgressModel.fromJson(Map<String, dynamic> j) => SeriesProgressModel(
        watchedEpisodes: (j['watched_episodes'] as num?)?.toInt() ?? 0,
        unwatchedEpisodes: (j['unwatched_episodes'] as num?)?.toInt() ?? 0,
        totalTrackableEpisodes: (j['total_trackable_episodes'] as num?)?.toInt() ?? 0,
        completionPct: (j['completion_pct'] as num?)?.toDouble(),
        nextUnwatchedEpisode: j['next_unwatched_episode'] is Map<String, dynamic>
            ? EpisodeModel.fromJson(j['next_unwatched_episode'] as Map<String, dynamic>)
            : null,
      );
}

class MediaRelationshipModel {
  final String id;
  final String sourceMediaId;
  final String sourceTitle;
  final String targetMediaId;
  final String targetTitle;
  final String relationshipType;
  final String notes;

  const MediaRelationshipModel({
    required this.id,
    required this.sourceMediaId,
    required this.sourceTitle,
    required this.targetMediaId,
    required this.targetTitle,
    required this.relationshipType,
    this.notes = '',
  });

  factory MediaRelationshipModel.fromJson(Map<String, dynamic> j) => MediaRelationshipModel(
        id: j['id'] as String? ?? '',
        sourceMediaId: j['source_media_id'] as String? ?? '',
        sourceTitle: j['source_title'] as String? ?? '',
        targetMediaId: j['target_media_id'] as String? ?? '',
        targetTitle: j['target_title'] as String? ?? '',
        relationshipType: j['relationship_type'] as String? ?? 'related',
        notes: j['notes'] as String? ?? '',
      );
}

class EntertainmentNoteModel {
  final String id;
  final String content;
  final String createdAt;

  const EntertainmentNoteModel({required this.id, required this.content, this.createdAt = ''});

  factory EntertainmentNoteModel.fromJson(Map<String, dynamic> j) => EntertainmentNoteModel(
        id: j['id'] as String? ?? '',
        content: j['content'] as String? ?? '',
        createdAt: j['created_at'] as String? ?? '',
      );
}

class WatchHistoryModel {
  final String id;
  final String mediaId;
  final String mediaTitle;
  final String? mediaType;
  final String? episodeLabel;
  final String watchedAt;
  final String completionStatus;
  final int rewatchNumber;

  const WatchHistoryModel({
    required this.id,
    required this.mediaId,
    required this.mediaTitle,
    this.mediaType,
    this.episodeLabel,
    required this.watchedAt,
    this.completionStatus = 'completed',
    this.rewatchNumber = 0,
  });

  factory WatchHistoryModel.fromJson(Map<String, dynamic> j) => WatchHistoryModel(
        id: j['id'] as String? ?? '',
        mediaId: j['media_id'] as String? ?? '',
        mediaTitle: j['media_title'] as String? ?? '',
        mediaType: j['media_type'] as String?,
        episodeLabel: j['episode_label'] as String?,
        watchedAt: j['watched_at'] as String? ?? '',
        completionStatus: j['completion_status'] as String? ?? 'completed',
        rewatchNumber: (j['rewatch_number'] as num?)?.toInt() ?? 0,
      );
}

class WatchSessionModel {
  final String id;
  final String mediaId;
  final String mediaTitle;
  final String sessionDate;
  final int? durationMinutes;
  final String notes;

  const WatchSessionModel({
    required this.id,
    required this.mediaId,
    required this.mediaTitle,
    required this.sessionDate,
    this.durationMinutes,
    this.notes = '',
  });

  factory WatchSessionModel.fromJson(Map<String, dynamic> j) => WatchSessionModel(
        id: j['id'] as String? ?? '',
        mediaId: j['media_id'] as String? ?? '',
        mediaTitle: j['media_title'] as String? ?? '',
        sessionDate: j['session_date'] as String? ?? '',
        durationMinutes: (j['duration_minutes'] as num?)?.toInt(),
        notes: j['notes'] as String? ?? '',
      );
}

class MediaDetailModel {
  final MediaSummary summary;
  final String? director;
  final String? review;
  final List<String> manuallyEditedFields;
  final List<SeasonModel> seasons;
  final SeriesProgressModel? seriesProgress;
  final List<FranchiseModel> franchises;
  final List<MediaRelationshipModel> relationships;
  final List<String> collections;
  final List<EntertainmentNoteModel> notes;
  final List<WatchHistoryModel> recentHistory;
  final bool hasTmdbId;

  const MediaDetailModel({
    required this.summary,
    this.director,
    this.review,
    this.manuallyEditedFields = const [],
    this.seasons = const [],
    this.seriesProgress,
    this.franchises = const [],
    this.relationships = const [],
    this.collections = const [],
    this.notes = const [],
    this.recentHistory = const [],
    this.hasTmdbId = false,
  });

  factory MediaDetailModel.fromJson(Map<String, dynamic> j) {
    final extIds = (j['external_ids'] as List<dynamic>? ?? []);
    final hasTmdb = extIds.any((e) => e is Map<String, dynamic> && (e['provider'] ?? '') == 'tmdb');
    final rt = j['rating'] is Map<String, dynamic> ? j['rating'] as Map<String, dynamic> : null;
    return MediaDetailModel(
      summary: MediaSummary.fromJson(j),
      director: j['director'] as String?,
      review: rt?['review'] as String?,
      manuallyEditedFields: _strList(j['manually_edited_fields']),
      seasons: _objList(j['seasons'], SeasonModel.fromJson),
      seriesProgress: j['series_progress'] is Map<String, dynamic>
          ? SeriesProgressModel.fromJson(j['series_progress'] as Map<String, dynamic>)
          : null,
      franchises: _objList(j['franchises'], FranchiseModel.fromJson),
      relationships: _objList(j['relationships'], MediaRelationshipModel.fromJson),
      collections: _strList(j['collections']),
      notes: _objList(j['notes'], EntertainmentNoteModel.fromJson),
      recentHistory: _objList(j['recent_history'], WatchHistoryModel.fromJson),
      hasTmdbId: hasTmdb,
    );
  }
}

class FranchiseModel {
  final String id;
  final String? universeId;
  final String? universeName;
  final String name;
  final String description;
  final String notes;
  final String defaultOrderMode;
  final int totalItems;
  final int watchedCount;
  final int pendingCount;
  final double? completionPct;

  const FranchiseModel({
    required this.id,
    this.universeId,
    this.universeName,
    required this.name,
    this.description = '',
    this.notes = '',
    this.defaultOrderMode = 'release',
    this.totalItems = 0,
    this.watchedCount = 0,
    this.pendingCount = 0,
    this.completionPct,
  });

  factory FranchiseModel.fromJson(Map<String, dynamic> j) => FranchiseModel(
        id: j['id'] as String? ?? '',
        universeId: j['universe_id'] as String?,
        universeName: j['universe_name'] as String?,
        name: j['name'] as String? ?? '',
        description: j['description'] as String? ?? '',
        notes: j['notes'] as String? ?? '',
        defaultOrderMode: j['default_order_mode'] as String? ?? 'release',
        totalItems: (j['total_items'] as num?)?.toInt() ?? 0,
        watchedCount: (j['watched_count'] as num?)?.toInt() ?? 0,
        pendingCount: (j['pending_count'] as num?)?.toInt() ?? 0,
        completionPct: (j['completion_pct'] as num?)?.toDouble(),
      );
}

class FranchiseMemberModel {
  final MediaSummary media;
  final String roleLabel;
  final int releasePosition;
  final int manualOrder;
  final int? chronologicalOrder;

  const FranchiseMemberModel({
    required this.media,
    this.roleLabel = '',
    this.releasePosition = 0,
    this.manualOrder = 0,
    this.chronologicalOrder,
  });

  factory FranchiseMemberModel.fromJson(Map<String, dynamic> j) => FranchiseMemberModel(
        media: MediaSummary.fromJson(j['media'] as Map<String, dynamic>),
        roleLabel: j['role_label'] as String? ?? '',
        releasePosition: (j['release_position'] as num?)?.toInt() ?? 0,
        manualOrder: (j['manual_order'] as num?)?.toInt() ?? 0,
        chronologicalOrder: (j['chronological_order'] as num?)?.toInt(),
      );
}

class FranchiseDetailModel {
  final FranchiseModel franchise;
  final String orderMode;
  final List<FranchiseMemberModel> members;
  final List<MediaRelationshipModel> relationships;

  const FranchiseDetailModel({
    required this.franchise,
    this.orderMode = 'release',
    this.members = const [],
    this.relationships = const [],
  });

  factory FranchiseDetailModel.fromJson(Map<String, dynamic> j) => FranchiseDetailModel(
        franchise: FranchiseModel.fromJson(j),
        orderMode: j['order_mode'] as String? ?? 'release',
        members: _objList(j['members'], FranchiseMemberModel.fromJson),
        relationships: _objList(j['relationships'], MediaRelationshipModel.fromJson),
      );
}

class CollectionModel {
  final String id;
  final String name;
  final String description;
  final String notes;
  final int totalItems;
  final int watchedCount;
  final double? completionPct;

  const CollectionModel({
    required this.id,
    required this.name,
    this.description = '',
    this.notes = '',
    this.totalItems = 0,
    this.watchedCount = 0,
    this.completionPct,
  });

  factory CollectionModel.fromJson(Map<String, dynamic> j) => CollectionModel(
        id: j['id'] as String? ?? '',
        name: j['name'] as String? ?? '',
        description: j['description'] as String? ?? '',
        notes: j['notes'] as String? ?? '',
        totalItems: (j['total_items'] as num?)?.toInt() ?? 0,
        watchedCount: (j['watched_count'] as num?)?.toInt() ?? 0,
        completionPct: (j['completion_pct'] as num?)?.toDouble(),
      );
}

class CollectionDetailModel {
  final CollectionModel collection;
  final List<MediaSummary> items;

  const CollectionDetailModel({required this.collection, this.items = const []});

  factory CollectionDetailModel.fromJson(Map<String, dynamic> j) => CollectionDetailModel(
        collection: CollectionModel.fromJson(j),
        items: _objList(j['items'], MediaSummary.fromJson),
      );
}

class EntertainmentReminderModel {
  final String id;
  final String? mediaId;
  final String? mediaTitle;
  final String title;
  final String remindAt;
  final String? releaseDate;
  final String notes;
  final bool completed;

  const EntertainmentReminderModel({
    required this.id,
    this.mediaId,
    this.mediaTitle,
    required this.title,
    required this.remindAt,
    this.releaseDate,
    this.notes = '',
    this.completed = false,
  });

  factory EntertainmentReminderModel.fromJson(Map<String, dynamic> j) => EntertainmentReminderModel(
        id: j['id'] as String? ?? '',
        mediaId: j['media_id'] as String?,
        mediaTitle: j['media_title'] as String?,
        title: j['title'] as String? ?? '',
        remindAt: j['remind_at'] as String? ?? '',
        releaseDate: j['release_date'] as String?,
        notes: j['notes'] as String? ?? '',
        completed: j['completed'] as bool? ?? false,
      );
}

class DashboardModel {
  final int totalMovies;
  final int moviesWatched;
  final int moviesPending;
  final int seriesInProgress;
  final int seriesCompleted;
  final int totalEpisodesWatched;
  final int watchlistCount;
  final int favoritesCount;
  final List<MediaSummary> continueWatching;
  final List<MediaSummary> recentlyAdded;
  final List<MediaSummary> wantToWatch;
  final List<WatchHistoryModel> recentlyWatched;
  final List<MediaSummary> favoriteMovies;
  final List<MediaSummary> favoriteSeries;
  final List<MediaSummary> upcomingReleases;
  final List<FranchiseModel> recentFranchises;
  final MediaSummary? randomSuggestion;
  final bool tmdbConfigured;

  const DashboardModel({
    this.totalMovies = 0,
    this.moviesWatched = 0,
    this.moviesPending = 0,
    this.seriesInProgress = 0,
    this.seriesCompleted = 0,
    this.totalEpisodesWatched = 0,
    this.watchlistCount = 0,
    this.favoritesCount = 0,
    this.continueWatching = const [],
    this.recentlyAdded = const [],
    this.wantToWatch = const [],
    this.recentlyWatched = const [],
    this.favoriteMovies = const [],
    this.favoriteSeries = const [],
    this.upcomingReleases = const [],
    this.recentFranchises = const [],
    this.randomSuggestion,
    this.tmdbConfigured = false,
  });

  factory DashboardModel.fromJson(Map<String, dynamic> j) => DashboardModel(
        totalMovies: (j['total_movies'] as num?)?.toInt() ?? 0,
        moviesWatched: (j['movies_watched'] as num?)?.toInt() ?? 0,
        moviesPending: (j['movies_pending'] as num?)?.toInt() ?? 0,
        seriesInProgress: (j['series_in_progress'] as num?)?.toInt() ?? 0,
        seriesCompleted: (j['series_completed'] as num?)?.toInt() ?? 0,
        totalEpisodesWatched: (j['total_episodes_watched'] as num?)?.toInt() ?? 0,
        watchlistCount: (j['watchlist_count'] as num?)?.toInt() ?? 0,
        favoritesCount: (j['favorites_count'] as num?)?.toInt() ?? 0,
        continueWatching: _objList(j['continue_watching'], MediaSummary.fromJson),
        recentlyAdded: _objList(j['recently_added'], MediaSummary.fromJson),
        wantToWatch: _objList(j['want_to_watch'], MediaSummary.fromJson),
        recentlyWatched: _objList(j['recently_watched'], WatchHistoryModel.fromJson),
        favoriteMovies: _objList(j['favorite_movies'], MediaSummary.fromJson),
        favoriteSeries: _objList(j['favorite_series'], MediaSummary.fromJson),
        upcomingReleases: _objList(j['upcoming_releases'], MediaSummary.fromJson),
        recentFranchises: _objList(j['recent_franchises'], FranchiseModel.fromJson),
        randomSuggestion: j['random_suggestion'] is Map<String, dynamic>
            ? MediaSummary.fromJson(j['random_suggestion'] as Map<String, dynamic>)
            : null,
        tmdbConfigured: j['tmdb_configured'] as bool? ?? false,
      );
}

class DistributionBucketModel {
  final String label;
  final int count;

  const DistributionBucketModel({required this.label, required this.count});

  factory DistributionBucketModel.fromJson(Map<String, dynamic> j) => DistributionBucketModel(
        label: j['label'] as String? ?? '',
        count: (j['count'] as num?)?.toInt() ?? 0,
      );
}

class ActivityPointModel {
  final String period;
  final int moviesWatched;
  final int episodesWatched;
  final int total;

  const ActivityPointModel({required this.period, this.moviesWatched = 0, this.episodesWatched = 0, this.total = 0});

  factory ActivityPointModel.fromJson(Map<String, dynamic> j) => ActivityPointModel(
        period: j['period'] as String? ?? '',
        moviesWatched: (j['movies_watched'] as num?)?.toInt() ?? 0,
        episodesWatched: (j['episodes_watched'] as num?)?.toInt() ?? 0,
        total: (j['total'] as num?)?.toInt() ?? 0,
      );
}

class AnalyticsModel {
  final int totalMedia;
  final int moviesWatched;
  final int seriesCompleted;
  final int episodesWatched;
  final int pendingItems;
  final int currentlyWatching;
  final List<ActivityPointModel> monthlyActivity;
  final List<DistributionBucketModel> byIndustry;
  final List<DistributionBucketModel> byGenre;
  final List<DistributionBucketModel> byCountry;
  final List<DistributionBucketModel> byLanguage;
  final List<DistributionBucketModel> ratingDistribution;
  final List<FranchiseModel> franchiseStats;
  final int estimatedMinutes;
  final int actualSessionMinutes;
  final int sessionCount;

  const AnalyticsModel({
    this.totalMedia = 0,
    this.moviesWatched = 0,
    this.seriesCompleted = 0,
    this.episodesWatched = 0,
    this.pendingItems = 0,
    this.currentlyWatching = 0,
    this.monthlyActivity = const [],
    this.byIndustry = const [],
    this.byGenre = const [],
    this.byCountry = const [],
    this.byLanguage = const [],
    this.ratingDistribution = const [],
    this.franchiseStats = const [],
    this.estimatedMinutes = 0,
    this.actualSessionMinutes = 0,
    this.sessionCount = 0,
  });

  factory AnalyticsModel.fromJson(Map<String, dynamic> j) {
    final vt = j['viewing_time'] as Map<String, dynamic>? ?? const {};
    return AnalyticsModel(
      totalMedia: (j['total_media'] as num?)?.toInt() ?? 0,
      moviesWatched: (j['movies_watched'] as num?)?.toInt() ?? 0,
      seriesCompleted: (j['series_completed'] as num?)?.toInt() ?? 0,
      episodesWatched: (j['episodes_watched'] as num?)?.toInt() ?? 0,
      pendingItems: (j['pending_items'] as num?)?.toInt() ?? 0,
      currentlyWatching: (j['currently_watching'] as num?)?.toInt() ?? 0,
      monthlyActivity: _objList(j['monthly_activity'], ActivityPointModel.fromJson),
      byIndustry: _objList(j['by_industry'], DistributionBucketModel.fromJson),
      byGenre: _objList(j['by_genre'], DistributionBucketModel.fromJson),
      byCountry: _objList(j['by_country'], DistributionBucketModel.fromJson),
      byLanguage: _objList(j['by_language'], DistributionBucketModel.fromJson),
      ratingDistribution: _objList(j['rating_distribution'], DistributionBucketModel.fromJson),
      franchiseStats: _objList(j['franchise_stats'], FranchiseModel.fromJson),
      estimatedMinutes: (vt['estimated_completed_minutes'] as num?)?.toInt() ?? 0,
      actualSessionMinutes: (vt['actual_session_minutes'] as num?)?.toInt() ?? 0,
      sessionCount: (vt['session_count'] as num?)?.toInt() ?? 0,
    );
  }
}

class TmdbSearchHit {
  final String tmdbId;
  final String mediaType;
  final String title;
  final String overview;
  final String? releaseDate;
  final int? releaseYear;
  final String? posterUrl;
  final double? externalRating;

  const TmdbSearchHit({
    required this.tmdbId,
    required this.mediaType,
    required this.title,
    this.overview = '',
    this.releaseDate,
    this.releaseYear,
    this.posterUrl,
    this.externalRating,
  });

  factory TmdbSearchHit.fromJson(Map<String, dynamic> j) => TmdbSearchHit(
        tmdbId: j['tmdb_id'] as String? ?? '',
        mediaType: j['media_type'] as String? ?? 'movie',
        title: j['title'] as String? ?? '',
        overview: j['overview'] as String? ?? '',
        releaseDate: j['release_date'] as String?,
        releaseYear: (j['release_year'] as num?)?.toInt(),
        posterUrl: j['poster_url'] as String?,
        externalRating: (j['external_rating'] as num?)?.toDouble(),
      );
}

class ImportPreviewRow {
  final int rowIndex;
  final String cleanedTitle;
  final String listName;
  final String inferredType;
  final String sourceStatus;
  String? mappedStatus;
  final bool statusAmbiguous;
  final String? duplicateMediaId;
  String action;
  final String notes;

  ImportPreviewRow({
    required this.rowIndex,
    required this.cleanedTitle,
    required this.listName,
    required this.inferredType,
    this.sourceStatus = '',
    this.mappedStatus,
    this.statusAmbiguous = false,
    this.duplicateMediaId,
    this.action = 'import',
    this.notes = '',
  });

  factory ImportPreviewRow.fromJson(Map<String, dynamic> j) => ImportPreviewRow(
        rowIndex: (j['row_index'] as num?)?.toInt() ?? 0,
        cleanedTitle: j['cleaned_title'] as String? ?? '',
        listName: j['list_name'] as String? ?? '',
        inferredType: j['inferred_type'] as String? ?? 'movie',
        sourceStatus: j['source_status'] as String? ?? '',
        mappedStatus: j['mapped_status'] as String?,
        statusAmbiguous: j['status_ambiguous'] as bool? ?? false,
        duplicateMediaId: j['duplicate_media_id'] as String?,
        action: j['suggested_action'] as String? ?? 'import',
        notes: j['notes'] as String? ?? '',
      );
}

List<String> _strList(dynamic raw) =>
    raw is List ? [for (final x in raw) if (x != null) x.toString()] : const [];

List<T> _objList<T>(dynamic raw, T Function(Map<String, dynamic>) fn) => raw is List
    ? [for (final x in raw) if (x is Map<String, dynamic>) fn(x)]
    : const [];
