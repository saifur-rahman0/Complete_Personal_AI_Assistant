import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/entertainment.dart';
import 'package:personal_ai_assistant_apps/services/entertainment_controller.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/entertainment/analytics_charts.dart';
import 'package:personal_ai_assistant_apps/widgets/entertainment/media_card.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

class EntertainmentView extends StatefulWidget {
  final EntertainmentController controller;

  const EntertainmentView({super.key, required this.controller});

  @override
  State<EntertainmentView> createState() => _EntertainmentViewState();
}

class _EntertainmentViewState extends State<EntertainmentView> {
  static const _tabs = [
    'Dashboard',
    'Library',
    'Watchlist',
    'Franchises',
    'Collections',
    'History',
    'Analytics',
    'Add',
    'Import',
  ];

  int _subTab = 0;
  final _searchCtrl = TextEditingController();
  final _franchiseSearchCtrl = TextEditingController();
  final _tmdbSearchCtrl = TextEditingController();
  final _importCtrl = TextEditingController();
  final _importListCtrl = TextEditingController(text: 'Imported Watchlist');
  String _importFormat = 'csv';
  String _watchlistStatusTab = 'watching';
  String _franchiseSearch = '';

  EntertainmentController get c => widget.controller;

  @override
  void initState() {
    super.initState();
    c.refreshAll();
  }

  @override
  void dispose() {
    _searchCtrl.dispose();
    _franchiseSearchCtrl.dispose();
    _tmdbSearchCtrl.dispose();
    _importCtrl.dispose();
    _importListCtrl.dispose();
    super.dispose();
  }

  void _selectSubTab(int idx) {
    setState(() => _subTab = idx);
    c.closeMedia();
    if (idx == 5) c.refreshHistory();
    if (idx == 6) c.refreshAnalytics();
  }

  @override
  Widget build(BuildContext context) {
    return ListenableBuilder(
      listenable: c,
      builder: (context, _) {
        if (c.selectedMedia != null) {
          return _MediaDetailView(controller: c, detail: c.selectedMedia!);
        }
        return Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            _buildHeader(),
            if (c.error != null) _banner(c.error!, HudColors.red, () => c.error = null),
            if (c.notice != null) _banner(c.notice!, HudColors.teal, () => c.notice = null),
            const Divider(),
            Expanded(
              child: c.isLoading && c.mediaItems.isEmpty
                  ? const Center(child: CircularProgressIndicator())
                  : switch (_subTab) {
                      0 => _buildDashboard(),
                      1 => _buildLibrary(),
                      2 => _buildWatchlist(),
                      3 => _buildFranchises(),
                      4 => _buildCollections(),
                      5 => _buildHistory(),
                      6 => _buildAnalytics(),
                      7 => _buildAdd(),
                      _ => _buildImport(),
                    },
            ),
          ],
        );
      },
    );
  }

  Widget _banner(String text, Color color, VoidCallback clear) => Container(
        margin: const EdgeInsets.fromLTRB(16, 8, 16, 0),
        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
        decoration: BoxDecoration(
          color: color.withValues(alpha: 0.12),
          borderRadius: HudRadius.medium,
          border: Border.all(color: color.withValues(alpha: 0.35)),
        ),
        child: Row(
          children: [
            Expanded(child: Text(text, style: HudText.body.copyWith(color: color))),
            HudIconButton(icon: Icons.close_rounded, tooltip: 'Dismiss', color: color, onTap: () => setState(clear)),
          ],
        ),
      );

  Widget _buildHeader() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(16, 12, 16, 10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Wrap(
            alignment: WrapAlignment.spaceBetween,
            crossAxisAlignment: WrapCrossAlignment.center,
            spacing: 12,
            runSpacing: 8,
            children: [
              Row(
                mainAxisSize: MainAxisSize.min,
                children: [
                  const Icon(Icons.movie_outlined, color: HudColors.teal, size: 22),
                  const SizedBox(width: 8),
                  const Text('Entertainment', style: HudText.page),
                  const SizedBox(width: 10),
                  HudBadge(
                    c.tmdbConfigured ? 'TMDb Connected' : 'Local Mode',
                    color: c.tmdbConfigured ? HudColors.green : HudColors.amber,
                  ),
                ],
              ),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: [
                  OutlinedButton.icon(
                    onPressed: _openRandomPicker,
                    icon: const Icon(Icons.casino_outlined, size: 17),
                    label: const Text('What to Watch?'),
                  ),
                  FilledButton.icon(
                    onPressed: () => _selectSubTab(7),
                    icon: const Icon(Icons.add_rounded, size: 18),
                    label: const Text('Add Media'),
                  ),
                  if (c.tmdbConfigured)
                    HudIconButton(
                      icon: Icons.cloud_sync_outlined,
                      tooltip: 'Sync next 25 titles with TMDb',
                      onTap: c.isLoading ? null : () => c.bulkSyncTmdb(limit: 25),
                    ),
                  HudIconButton(
                    icon: Icons.download_for_offline_outlined,
                    tooltip: 'Save all remote covers locally',
                    onTap: c.backfillCovers,
                  ),
                  HudIconButton(
                    icon: Icons.refresh_rounded,
                    tooltip: 'Refresh library',
                    onTap: c.refreshAll,
                  ),
                ],
              ),
            ],
          ),
          const SizedBox(height: 10),
          SingleChildScrollView(
            scrollDirection: Axis.horizontal,
            child: Row(
              children: [
                for (var i = 0; i < _tabs.length; i++) ...[
                  HudTab(
                    label: _tabs[i],
                    selected: _subTab == i,
                    onTap: () => _selectSubTab(i),
                  ),
                  const SizedBox(width: 4),
                ],
              ],
            ),
          ),
        ],
      ),
    );
  }

  // ------------------------------------------------------------------
  // 0. Dashboard
  // ------------------------------------------------------------------

  Widget _buildDashboard() {
    final d = c.dashboard;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        HudCard(
          child: HudStats([
            ('Movies', '${d.totalMovies}'),
            ('Movies Watched', '${d.moviesWatched}'),
            ('Series Active', '${d.seriesInProgress}'),
            ('Series Done', '${d.seriesCompleted}'),
            ('Episodes Watched', '${d.totalEpisodesWatched}'),
            ('Watchlist', '${d.watchlistCount}'),
            ('Favorites', '${d.favoritesCount}'),
          ]),
        ),
        const SizedBox(height: 16),
        if (d.randomSuggestion != null) ...[
          HudHeading(
            title: 'Tonight\'s Suggestion',
            actions: [
              TextButton.icon(
                onPressed: _openRandomPicker,
                icon: const Icon(Icons.shuffle_rounded, size: 16),
                label: const Text('Pick Another'),
              ),
            ],
          ),
          const SizedBox(height: 8),
          EntertainmentMediaCard(
            media: d.randomSuggestion!,
            compactList: true,
            coverBaseUrl: c.coverBaseUrl,
            onTap: () => c.openMedia(d.randomSuggestion!.id),
            onToggleFavorite: () => c.toggleFavorite(d.randomSuggestion!.id),
          ),
          const SizedBox(height: 16),
        ],
        if (d.continueWatching.isNotEmpty) ...[
          const HudHeading(title: 'Continue Watching'),
          const SizedBox(height: 8),
          HudGrid(
            minWidth: 230,
            children: [
              for (final m in d.continueWatching)
                EntertainmentMediaCard(
                  media: m,
                  coverBaseUrl: c.coverBaseUrl,
                  onTap: () => c.openMedia(m.id),
                  onToggleFavorite: () => c.toggleFavorite(m.id),
                ),
            ],
          ),
          const SizedBox(height: 16),
        ],
        if (d.recentlyAdded.isNotEmpty) ...[
          HudHeading(
            title: 'Recently Added',
            actions: [
              TextButton(onPressed: () => _selectSubTab(1), child: const Text('View All')),
            ],
          ),
          const SizedBox(height: 8),
          HudGrid(
            minWidth: 230,
            children: [
              for (final m in d.recentlyAdded.take(6))
                EntertainmentMediaCard(
                  media: m,
                  coverBaseUrl: c.coverBaseUrl,
                  onTap: () => c.openMedia(m.id),
                  onToggleFavorite: () => c.toggleFavorite(m.id),
                ),
            ],
          ),
          const SizedBox(height: 16),
        ],
        if (d.recentFranchises.isNotEmpty) ...[
          const HudHeading(title: 'Franchise Progress'),
          const SizedBox(height: 8),
          HudGrid(
            minWidth: 240,
            children: [
              for (final f in d.recentFranchises)
                HudCard(
                  onTap: () {
                    c.openFranchise(f.id);
                    _selectSubTab(3);
                  },
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(f.name, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong),
                      const SizedBox(height: 4),
                      Text('${f.watchedCount}/${f.totalItems} watched', style: HudText.dim),
                      const SizedBox(height: 8),
                      LinearProgressIndicator(value: ((f.completionPct ?? 0) / 100.0).clamp(0.0, 1.0)),
                    ],
                  ),
                ),
            ],
          ),
          const SizedBox(height: 16),
        ],
        if (d.recentlyAdded.isEmpty)
          const HudEmpty(
            icon: Icons.movie_creation_outlined,
            message: 'Your entertainment library is empty. Add a movie, series, or anime manually, search TMDb, or import your Microsoft To Do watchlist.',
          ),
      ],
    );
  }

  // ------------------------------------------------------------------
  // 1. Library & Multi-Dimension Filters
  // ------------------------------------------------------------------

  Widget _buildLibrary() {
    return Column(
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
          child: Column(
            children: [
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _searchCtrl,
                      decoration: InputDecoration(
                        hintText: 'Search titles, genres, franchises...',
                        prefixIcon: const Icon(Icons.search_rounded, size: 18),
                        suffixIcon: _searchCtrl.text.isEmpty
                            ? null
                            : IconButton(
                                icon: const Icon(Icons.clear_rounded, size: 16),
                                onPressed: () {
                                  _searchCtrl.clear();
                                  c.search = '';
                                  c.fetchMedia();
                                },
                              ),
                      ),
                      onSubmitted: (v) {
                        c.search = v;
                        c.fetchMedia();
                      },
                    ),
                  ),
                  const SizedBox(width: 8),
                  HudIconButton(
                    icon: c.gridView ? Icons.view_list_rounded : Icons.grid_view_rounded,
                    tooltip: c.gridView ? 'Switch to list' : 'Switch to grid',
                    onTap: () => setState(() => c.gridView = !c.gridView),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              SingleChildScrollView(
                scrollDirection: Axis.horizontal,
                child: Row(
                  children: [
                    _dropFilter('Type', c.filterType, contentTypeLabels, (v) {
                      c.filterType = v;
                      c.fetchMedia();
                    }),
                    const SizedBox(width: 8),
                    _dropListFilter('Industry', c.filterIndustry, c.taxNames('industry'), (v) {
                      c.filterIndustry = v;
                      c.fetchMedia();
                    }),
                    const SizedBox(width: 8),
                    _dropListFilter('Language', c.filterLanguage, c.taxNames('language'), (v) {
                      c.filterLanguage = v;
                      c.fetchMedia();
                    }),
                    const SizedBox(width: 8),
                    _dropListFilter('Genre', c.filterGenre, c.taxNames('genre'), (v) {
                      c.filterGenre = v;
                      c.fetchMedia();
                    }),
                    const SizedBox(width: 8),
                    _dropFilter('Status', c.filterStatus, c.statusLabelsMap, (v) {
                      c.filterStatus = v;
                      c.fetchMedia();
                    }),
                    const SizedBox(width: 8),
                    FilterChip(
                      label: const Text('Favorites'),
                      selected: c.filterFavorite == true,
                      onSelected: (sel) {
                        c.filterFavorite = sel ? true : null;
                        c.fetchMedia();
                      },
                    ),
                    const SizedBox(width: 8),
                    _dropFilter(
                      'Sort',
                      c.sortBy,
                      const {
                        'recent_added': 'Recent',
                        'recent_watched': 'Last Watched',
                        'title': 'Title A–Z',
                        'year_desc': 'Year ↓',
                        'year_asc': 'Year ↑',
                        'rating_desc': 'Rating ↓',
                        'runtime_asc': 'Shortest',
                      },
                      (v) {
                        c.sortBy = v ?? 'recent_added';
                        c.fetchMedia();
                      },
                    ),
                  ],
                ),
              ),
            ],
          ),
        ),
        Expanded(
          child: c.mediaItems.isEmpty
              ? const HudEmpty(
                  icon: Icons.filter_list_off_rounded,
                  message: 'No titles match the current search or filters.',
                )
              : ListView(
                  padding: const EdgeInsets.fromLTRB(16, 4, 16, 16),
                  children: [
                    Text('${c.mediaTotal} title(s)', style: HudText.dim),
                    const SizedBox(height: 8),
                    if (c.gridView)
                      HudGrid(
                        minWidth: 230,
                        children: [
                          for (final m in c.mediaItems)
                            EntertainmentMediaCard(
                              media: m,
                              coverBaseUrl: c.coverBaseUrl,
                              onTap: () => c.openMedia(m.id),
                              onToggleFavorite: () => c.toggleFavorite(m.id),
                            ),
                        ],
                      )
                    else
                      for (final m in c.mediaItems)
                        EntertainmentMediaCard(
                          media: m,
                          compactList: true,
                          coverBaseUrl: c.coverBaseUrl,
                          onTap: () => c.openMedia(m.id),
                          onToggleFavorite: () => c.toggleFavorite(m.id),
                        ),
                    if (c.mediaTotalPages > 1) ...[
                      const SizedBox(height: 12),
                      Row(
                        mainAxisAlignment: MainAxisAlignment.center,
                        children: [
                          OutlinedButton(
                            onPressed: c.mediaPage > 1 ? () => c.fetchMedia(page: c.mediaPage - 1) : null,
                            child: const Text('Previous'),
                          ),
                          Padding(
                            padding: const EdgeInsets.symmetric(horizontal: 14),
                            child: Text('Page ${c.mediaPage} / ${c.mediaTotalPages}', style: HudText.dim),
                          ),
                          OutlinedButton(
                            onPressed: c.mediaPage < c.mediaTotalPages ? () => c.fetchMedia(page: c.mediaPage + 1) : null,
                            child: const Text('Next'),
                          ),
                        ],
                      ),
                    ],
                  ],
                ),
        ),
      ],
    );
  }

  Widget _dropFilter(String label, String? value, Map<String, String> items, ValueChanged<String?> onChanged) {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 10),
      decoration: BoxDecoration(
        color: HudColors.field,
        borderRadius: HudRadius.medium,
        border: Border.all(color: HudColors.line),
      ),
      child: DropdownButtonHideUnderline(
        child: DropdownButton<String?>(
          value: value,
          isDense: true,
          dropdownColor: HudColors.raised,
          hint: Text(label, style: HudText.dim),
          items: [
            DropdownMenuItem<String?>(value: null, child: Text('All $label', style: HudText.dim)),
            for (final e in items.entries)
              DropdownMenuItem<String?>(value: e.key, child: Text(e.value, style: HudText.body)),
          ],
          onChanged: onChanged,
        ),
      ),
    );
  }

  Widget _dropListFilter(String label, String? value, List<String> names, ValueChanged<String?> onChanged) {
    return _dropFilter(label, value, {for (final n in names) n: n}, onChanged);
  }

  // ------------------------------------------------------------------
  // 2. Watchlist
  // ------------------------------------------------------------------

  Widget _buildWatchlist() {
    final labels = c.statusLabelsMap;
    final activeSlug = labels.containsKey(_watchlistStatusTab)
        ? _watchlistStatusTab
        : (labels.keys.isNotEmpty ? labels.keys.first : 'watching');
    final matching = c.mediaItems.where((m) => m.watchStatus == activeSlug).toList();
    return Column(
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        Padding(
          padding: const EdgeInsets.fromLTRB(16, 12, 16, 8),
          child: Row(
            children: [
              Expanded(
                child: SingleChildScrollView(
                  scrollDirection: Axis.horizontal,
                  child: Row(
                    children: [
                      for (final e in labels.entries) ...[
                        HudTab(
                          label: e.value,
                          selected: activeSlug == e.key,
                          onTap: () {
                            setState(() => _watchlistStatusTab = e.key);
                          },
                        ),
                        const SizedBox(width: 4),
                      ],
                    ],
                  ),
                ),
              ),
              const SizedBox(width: 8),
              OutlinedButton.icon(
                onPressed: _openManageStatusesDialog,
                icon: const Icon(Icons.tune_rounded, size: 16),
                label: const Text('Manage Statuses'),
              ),
            ],
          ),
        ),
        Expanded(
          child: matching.isEmpty
              ? HudEmpty(
                  icon: Icons.bookmark_border_rounded,
                  message: 'No titles marked "${labels[activeSlug] ?? activeSlug}". Open any item to update its status.',
                )
              : ListView(
                  padding: const EdgeInsets.all(16),
                  children: [
                    for (final m in matching)
                      EntertainmentMediaCard(
                        media: m,
                        compactList: true,
                        coverBaseUrl: c.coverBaseUrl,
                        onTap: () => c.openMedia(m.id),
                        onToggleFavorite: () => c.toggleFavorite(m.id),
                      ),
                  ],
                ),
        ),
      ],
    );
  }

  // ------------------------------------------------------------------
  // 3. Franchises & Watch Orders (Release / Manual / Chronological)
  // ------------------------------------------------------------------

  Widget _buildFranchises() {
    final detail = c.selectedFranchise;
    if (detail != null) {
      return ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              IconButton(
                icon: const Icon(Icons.arrow_back_rounded),
                onPressed: () {
                  c.selectedFranchise = null;
                  setState(() {});
                },
              ),
              Expanded(child: Text(detail.franchise.name, style: HudText.page)),
              HudIconButton(
                icon: Icons.edit_outlined,
                tooltip: 'Edit franchise',
                onTap: () => _openEditFranchiseDialog(detail.franchise),
              ),
              HudIconButton(
                icon: Icons.delete_outline_rounded,
                tooltip: 'Delete franchise',
                color: HudColors.red,
                onTap: () => _confirmDeleteFranchise(detail.franchise),
              ),
              const SizedBox(width: 6),
              OutlinedButton.icon(
                onPressed: () => _openAddMemberDialog(detail.franchise.id),
                icon: const Icon(Icons.add_rounded, size: 16),
                label: const Text('Add Media'),
              ),
            ],
          ),
          if (detail.franchise.description.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(detail.franchise.description, style: HudText.dim),
          ],
          const SizedBox(height: 10),
          HudCard(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                HudStats([
                  ('Total', '${detail.franchise.totalItems}'),
                  ('Watched', '${detail.franchise.watchedCount}'),
                  ('Pending', '${detail.franchise.pendingCount}'),
                  ('Completion', detail.franchise.completionPct == null ? '—' : '${detail.franchise.completionPct!.toStringAsFixed(1)}%'),
                ]),
                const SizedBox(height: 10),
                Wrap(
                  spacing: 6,
                  children: [
                    for (final mode in const ['release', 'manual', 'chronological'])
                      ChoiceChip(
                        label: Text('${mode[0].toUpperCase()}${mode.substring(1)} Order'),
                        selected: detail.orderMode == mode,
                        onSelected: (_) => c.openFranchise(detail.franchise.id, orderMode: mode),
                      ),
                  ],
                ),
              ],
            ),
          ),
          const SizedBox(height: 12),
          if (detail.members.isEmpty)
            const HudEmpty(message: 'No media added to this franchise yet.')
          else
            ReorderableListView.builder(
              shrinkWrap: true,
              physics: const NeverScrollableScrollPhysics(),
              itemCount: detail.members.length,
              onReorder: (oldIdx, newIdx) {
                if (newIdx > oldIdx) newIdx -= 1;
                final ids = [for (final m in detail.members) m.media.id];
                final moved = ids.removeAt(oldIdx);
                ids.insert(newIdx, moved);
                c.saveFranchiseOrder(detail.franchise.id, 'manual', ids);
              },
              itemBuilder: (ctx, i) {
                final m = detail.members[i];
                return Padding(
                  key: ValueKey(m.media.id),
                  padding: const EdgeInsets.only(bottom: 6),
                  child: HudCard(
                    onTap: () => c.openMedia(m.media.id),
                    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
                    child: Row(
                      children: [
                        Text('#${i + 1}', style: HudText.number(color: HudColors.tealSoft)),
                        const SizedBox(width: 10),
                        Expanded(
                          child: Column(
                            crossAxisAlignment: CrossAxisAlignment.start,
                            children: [
                              Text(m.media.title, style: HudText.strong),
                              Text(
                                [
                                  m.media.releaseDate ?? (m.media.releaseYear?.toString() ?? 'Unknown date'),
                                  if (m.roleLabel.isNotEmpty) m.roleLabel,
                                ].join(' • '),
                                style: HudText.dim,
                              ),
                            ],
                          ),
                        ),
                        HudBadge(m.media.statusLabel, color: statusColor(m.media.watchStatus)),
                        const SizedBox(width: 4),
                        HudIconButton(
                          icon: Icons.close_rounded,
                          tooltip: 'Remove from franchise',
                          color: HudColors.textDim,
                          onTap: () => c.removeFranchiseMember(detail.franchise.id, m.media.id),
                        ),
                        const SizedBox(width: 4),
                        const Icon(Icons.drag_handle_rounded, color: HudColors.textDim, size: 18),
                      ],
                    ),
                  ),
                );
              },
            ),
        ],
      );
    }

    final q = _franchiseSearch.trim().toLowerCase();
    final filteredFranchises = q.isEmpty
        ? c.franchises
        : c.franchises.where((f) => f.name.toLowerCase().contains(q) || (f.universeName ?? '').toLowerCase().contains(q)).toList();

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        HudHeading(
          title: 'Franchises & Universes (${c.franchises.length})',
          actions: [
            FilledButton.icon(
              onPressed: _openCreateFranchiseDialog,
              icon: const Icon(Icons.add_rounded, size: 16),
              label: const Text('New Franchise'),
            ),
          ],
        ),
        const SizedBox(height: 10),
        TextField(
          controller: _franchiseSearchCtrl,
          decoration: InputDecoration(
            hintText: 'Search franchises (e.g. DC, John Wick, MCU, Stree)...',
            prefixIcon: const Icon(Icons.search_rounded, size: 18),
            suffixIcon: _franchiseSearch.isEmpty
                ? null
                : IconButton(
                    icon: const Icon(Icons.clear_rounded, size: 16),
                    tooltip: 'Clear search',
                    onPressed: () {
                      _franchiseSearchCtrl.clear();
                      setState(() => _franchiseSearch = '');
                    },
                  ),
          ),
          onChanged: (v) => setState(() => _franchiseSearch = v),
        ),
        const SizedBox(height: 12),
        if (filteredFranchises.isEmpty)
          const HudEmpty(
            icon: Icons.account_tree_outlined,
            message: 'Group sequels, prequels, spin-offs, or shared universes here.',
          )
        else
          HudGrid(
            minWidth: 250,
            children: [
              for (final f in filteredFranchises)
                HudCard(
                  onTap: () => c.openFranchise(f.id),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(f.name, style: HudText.section),
                      if (f.universeName != null) Text(f.universeName!, style: HudText.dim),
                      const SizedBox(height: 6),
                      Text('${f.watchedCount}/${f.totalItems} watched • ${f.defaultOrderMode} order', style: HudText.dim),
                      const SizedBox(height: 8),
                      LinearProgressIndicator(value: ((f.completionPct ?? 0) / 100.0).clamp(0.0, 1.0)),
                    ],
                  ),
                ),
            ],
          ),
      ],
    );
  }

  // ------------------------------------------------------------------
  // 4. Collections
  // ------------------------------------------------------------------

  Widget _buildCollections() {
    final detail = c.selectedCollection;
    if (detail != null) {
      return ListView(
        padding: const EdgeInsets.all(16),
        children: [
          Row(
            children: [
              IconButton(
                icon: const Icon(Icons.arrow_back_rounded),
                onPressed: () {
                  c.selectedCollection = null;
                  setState(() {});
                },
              ),
              Expanded(child: Text(detail.collection.name, style: HudText.page)),
              HudIconButton(
                icon: Icons.edit_outlined,
                tooltip: 'Edit collection',
                onTap: () => _openEditCollectionDialog(detail.collection),
              ),
              HudIconButton(
                icon: Icons.delete_outline_rounded,
                tooltip: 'Delete collection',
                color: HudColors.red,
                onTap: () => _confirmDeleteCollection(detail.collection),
              ),
              const SizedBox(width: 6),
              OutlinedButton.icon(
                onPressed: () => _openAddCollectionItemDialog(detail.collection.id),
                icon: const Icon(Icons.add_rounded, size: 16),
                label: const Text('Add Media'),
              ),
            ],
          ),
          if (detail.collection.description.isNotEmpty) ...[
            const SizedBox(height: 6),
            Text(detail.collection.description, style: HudText.dim),
          ],
          const SizedBox(height: 8),
          Text('${detail.collection.watchedCount}/${detail.collection.totalItems} watched', style: HudText.dim),
          const SizedBox(height: 12),
          for (final m in detail.items)
            Row(
              children: [
                Expanded(
                  child: EntertainmentMediaCard(
                    media: m,
                    compactList: true,
                    coverBaseUrl: c.coverBaseUrl,
                    onTap: () => c.openMedia(m.id),
                  ),
                ),
                Padding(
                  padding: const EdgeInsets.only(bottom: 8, left: 4),
                  child: HudIconButton(
                    icon: Icons.close_rounded,
                    tooltip: 'Remove from collection',
                    color: HudColors.textDim,
                    onTap: () => c.removeCollectionItem(detail.collection.id, m.id),
                  ),
                ),
              ],
            ),
        ],
      );
    }

    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        HudHeading(
          title: 'Personal Collections (${c.collections.length})',
          actions: [
            OutlinedButton.icon(
              onPressed: c.isLoading ? null : c.autoOrganizeCollections,
              icon: const Icon(Icons.auto_awesome_rounded, size: 16),
              label: const Text('Auto-Organize'),
            ),
            const SizedBox(width: 8),
            FilledButton.icon(
              onPressed: _openCreateCollectionDialog,
              icon: const Icon(Icons.add_rounded, size: 16),
              label: const Text('New Collection'),
            ),
          ],
        ),
        const SizedBox(height: 12),
        if (c.collections.isEmpty)
          const HudEmpty(
            icon: Icons.collections_bookmark_outlined,
            message: 'Create themed lists like "Weekend Sci-Fi" or "Best Bangla Cinema".',
          )
        else
          HudGrid(
            minWidth: 240,
            children: [
              for (final col in c.collections)
                HudCard(
                  onTap: () => c.openCollection(col.id),
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(col.name, style: HudText.section),
                      const SizedBox(height: 4),
                      Text('${col.watchedCount}/${col.totalItems} watched', style: HudText.dim),
                      const SizedBox(height: 8),
                      LinearProgressIndicator(value: ((col.completionPct ?? 0) / 100.0).clamp(0.0, 1.0)),
                    ],
                  ),
                ),
            ],
          ),
      ],
    );
  }

  // ------------------------------------------------------------------
  // 5. History, Sessions & Reminders
  // ------------------------------------------------------------------

  Widget _buildHistory() {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        HudHeading(
          title: 'Watch Reminders',
          actions: [
            OutlinedButton.icon(
              onPressed: _openCreateReminderDialog,
              icon: const Icon(Icons.alarm_add_outlined, size: 16),
              label: const Text('New Reminder'),
            ),
          ],
        ),
        const SizedBox(height: 8),
        if (c.reminders.isEmpty)
          const HudCard(child: Text('No entertainment reminders yet.', style: HudText.dim))
        else
          for (final r in c.reminders)
            HudCard(
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              child: Row(
                children: [
                  Checkbox(
                    value: r.completed,
                    onChanged: (v) => c.completeReminder(r.id, v ?? false),
                  ),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(r.title, style: HudText.strong),
                        Text(r.remindAt, style: HudText.dim),
                      ],
                    ),
                  ),
                ],
              ),
            ),
        const SizedBox(height: 16),
        const HudHeading(title: 'Recent Watch History'),
        const SizedBox(height: 8),
        if (c.history.isEmpty)
          const HudCard(child: Text('No watch history entries yet.', style: HudText.dim))
        else
          for (final h in c.history.take(30))
            HudCard(
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 10),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(h.mediaTitle, style: HudText.strong),
                        Text(
                          [
                            if (h.episodeLabel != null) h.episodeLabel!,
                            h.completionStatus,
                            h.watchedAt.length >= 10 ? h.watchedAt.substring(0, 10) : h.watchedAt,
                          ].join(' • '),
                          style: HudText.dim,
                        ),
                      ],
                    ),
                  ),
                  if (h.rewatchNumber > 0) HudBadge('Rewatch #${h.rewatchNumber}', color: HudColors.amber),
                ],
              ),
            ),
      ],
    );
  }

  // ------------------------------------------------------------------
  // 6. Analytics
  // ------------------------------------------------------------------

  Widget _buildAnalytics() {
    final a = c.analytics;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        HudCard(
          child: HudStats([
            ('Total Media', '${a.totalMedia}'),
            ('Movies Watched', '${a.moviesWatched}'),
            ('Series Completed', '${a.seriesCompleted}'),
            ('Episodes', '${a.episodesWatched}'),
            ('Est. Runtime', '${(a.estimatedMinutes / 60).toStringAsFixed(1)}h'),
            ('Logged Sessions', '${(a.actualSessionMinutes / 60).toStringAsFixed(1)}h'),
          ]),
        ),
        const SizedBox(height: 16),
        HudCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Monthly Activity', style: HudText.section),
              const SizedBox(height: 10),
              ActivityBarChart(points: a.monthlyActivity),
            ],
          ),
        ),
        const SizedBox(height: 12),
        HudGrid(
          minWidth: 260,
          children: [
            HudCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('By Industry', style: HudText.section),
                  const SizedBox(height: 10),
                  DistributionBars(buckets: a.byIndustry, color: HudColors.teal),
                ],
              ),
            ),
            HudCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('By Genre', style: HudText.section),
                  const SizedBox(height: 10),
                  DistributionBars(buckets: a.byGenre, color: HudColors.sky),
                ],
              ),
            ),
            HudCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('By Country', style: HudText.section),
                  const SizedBox(height: 10),
                  DistributionBars(buckets: a.byCountry, color: HudColors.green),
                ],
              ),
            ),
            HudCard(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  const Text('Personal Ratings (1–10)', style: HudText.section),
                  const SizedBox(height: 10),
                  DistributionBars(buckets: a.ratingDistribution, color: HudColors.amber, maxRows: 10),
                ],
              ),
            ),
          ],
        ),
      ],
    );
  }

  // ------------------------------------------------------------------
  // 7. Add Media (Manual + TMDb)
  // ------------------------------------------------------------------

  Widget _buildAdd() {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        HudCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Search TMDb (Backend Metadata)', style: HudText.section),
              const SizedBox(height: 4),
              Text(
                c.tmdbConfigured
                    ? 'Search movies and series directly from TMDb.'
                    : 'TMDb key not configured on backend (.env). Add media manually below anytime.',
                style: HudText.dim,
              ),
              const SizedBox(height: 10),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _tmdbSearchCtrl,
                      decoration: const InputDecoration(hintText: 'e.g. Inception, Attack on Titan...'),
                      onSubmitted: (v) {
                        if (v.trim().isNotEmpty) c.searchTmdb(v.trim());
                      },
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    onPressed: c.tmdbConfigured
                        ? () {
                            final q = _tmdbSearchCtrl.text.trim();
                            if (q.isNotEmpty) c.searchTmdb(q);
                          }
                        : null,
                    child: const Text('Search'),
                  ),
                ],
              ),
              for (final hit in c.tmdbResults)
                ListTile(
                  contentPadding: EdgeInsets.zero,
                  title: Text('${hit.title} (${hit.releaseYear ?? "n/a"})'),
                  subtitle: Text(hit.overview, maxLines: 2, overflow: TextOverflow.ellipsis),
                  trailing: FilledButton(onPressed: () => c.importTmdb(hit), child: const Text('Import')),
                ),
            ],
          ),
        ),
        const SizedBox(height: 14),
        _ManualMediaForm(
          controller: c,
          onSaved: () => _selectSubTab(1),
        ),
      ],
    );
  }

  // ------------------------------------------------------------------
  // 8. Microsoft To Do Importer
  // ------------------------------------------------------------------

  Widget _buildImport() {
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        HudCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Import Microsoft To Do Watchlist', style: HudText.section),
              const SizedBox(height: 4),
              const Text('Paste CSV, JSON, or plain lines. Preview duplicates & ambiguous statuses before confirming.', style: HudText.dim),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final fmt in const ['csv', 'json', 'text'])
                    ChoiceChip(
                      label: Text(fmt.toUpperCase()),
                      selected: _importFormat == fmt,
                      onSelected: (_) => setState(() => _importFormat = fmt),
                    ),
                  SizedBox(
                    width: 220,
                    child: TextField(
                      controller: _importListCtrl,
                      decoration: const InputDecoration(labelText: 'Default list / collection'),
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 10),
              TextField(
                controller: _importCtrl,
                maxLines: 6,
                decoration: const InputDecoration(
                  hintText: 'title,list,status\nInterstellar,Sci-Fi,want to watch\nDark,Series,watching',
                ),
              ),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                children: [
                  FilledButton(
                    onPressed: () {
                      if (_importCtrl.text.trim().isNotEmpty) {
                        c.previewImport(_importFormat, _importCtrl.text, _importListCtrl.text.trim());
                      }
                    },
                    child: const Text('Preview Import'),
                  ),
                  if (c.importPreview.isNotEmpty)
                    OutlinedButton(
                      onPressed: c.isLoading
                          ? null
                          : () async {
                              final msg = await c.confirmImport();
                              if (msg != null && mounted) {
                                ScaffoldMessenger.of(context).showSnackBar(SnackBar(content: Text(msg)));
                              }
                            },
                      child: Text(c.isLoading ? 'Importing...' : 'Confirm (${c.importPreview.length} rows)'),
                    ),
                ],
              ),
            ],
          ),
        ),
        if (c.importPreview.isNotEmpty) ...[
          const SizedBox(height: 12),
          for (final row in c.importPreview)
            HudCard(
              margin: const EdgeInsets.only(bottom: 6),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
              child: Row(
                children: [
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Text(row.cleanedTitle, style: HudText.strong),
                        Text(
                          '${contentTypeLabels[row.inferredType] ?? row.inferredType} • ${row.listName}'
                          '${row.statusAmbiguous ? " • Needs status confirmation" : ""}'
                          '${row.duplicateMediaId != null ? " • Duplicate found" : ""}',
                          style: HudText.dim.copyWith(color: row.statusAmbiguous ? HudColors.amber : HudColors.textDim),
                        ),
                      ],
                    ),
                  ),
                  DropdownButton<String>(
                    value: row.action,
                    dropdownColor: HudColors.raised,
                    items: const [
                      DropdownMenuItem(value: 'import', child: Text('Import')),
                      DropdownMenuItem(value: 'merge', child: Text('Merge')),
                      DropdownMenuItem(value: 'skip', child: Text('Skip')),
                    ],
                    onChanged: (v) => setState(() => row.action = v ?? 'import'),
                  ),
                ],
              ),
            ),
        ],
      ],
    );
  }

  // ------------------------------------------------------------------
  // Dialogs
  // ------------------------------------------------------------------

  Future<void> _openRandomPicker() async {
    await c.pickRandom();
    if (!mounted) return;
    await showDialog<void>(
      context: context,
      builder: (ctx) => ListenableBuilder(
        listenable: c,
        builder: (context, _) {
          final pick = c.randomPick;
          return AlertDialog(
            title: const Text('What Should I Watch Tonight?'),
            content: SizedBox(
              width: 380,
              child: pick == null
                  ? const Text('No unwatched media matches yet. Add a title to your watchlist!', style: HudText.dim)
                  : Column(
                      mainAxisSize: MainAxisSize.min,
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        EntertainmentMediaCard(
                          media: pick,
                          compactList: true,
                          coverBaseUrl: c.coverBaseUrl,
                          onTap: () {
                            Navigator.pop(ctx);
                            c.openMedia(pick.id);
                          },
                        ),
                        const SizedBox(height: 6),
                        Text('Picked from ${c.randomCandidateCount} matching title(s).', style: HudText.dim),
                      ],
                    ),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
              FilledButton.icon(
                onPressed: () => c.pickRandom(excludeIds: pick == null ? const [] : [pick.id]),
                icon: const Icon(Icons.shuffle_rounded, size: 16),
                label: const Text('Pick Another'),
              ),
            ],
          );
        },
      ),
    );
  }

  Future<void> _openCreateFranchiseDialog() async {
    final nameCtrl = TextEditingController();
    final descCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('New Franchise'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name')),
            const SizedBox(height: 8),
            TextField(controller: descCtrl, decoration: const InputDecoration(labelText: 'Description')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Create')),
        ],
      ),
    );
    if (ok == true && nameCtrl.text.trim().isNotEmpty) {
      await c.createFranchise(nameCtrl.text.trim(), descCtrl.text.trim());
    }
    nameCtrl.dispose();
    descCtrl.dispose();
  }

  Future<void> _openCreateCollectionDialog() async {
    final nameCtrl = TextEditingController();
    final descCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('New Collection'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name')),
            const SizedBox(height: 8),
            TextField(controller: descCtrl, decoration: const InputDecoration(labelText: 'Description')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Create')),
        ],
      ),
    );
    if (ok == true && nameCtrl.text.trim().isNotEmpty) {
      await c.createCollection(nameCtrl.text.trim(), descCtrl.text.trim());
    }
    nameCtrl.dispose();
    descCtrl.dispose();
  }

  Future<void> _openEditFranchiseDialog(FranchiseModel fr) async {
    final nameCtrl = TextEditingController(text: fr.name);
    final descCtrl = TextEditingController(text: fr.description);
    final notesCtrl = TextEditingController(text: fr.notes);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Edit "${fr.name}"'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name *')),
            const SizedBox(height: 8),
            TextField(controller: descCtrl, decoration: const InputDecoration(labelText: 'Description')),
            const SizedBox(height: 8),
            TextField(controller: notesCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Notes')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
        ],
      ),
    );
    if (ok == true && nameCtrl.text.trim().isNotEmpty) {
      await c.updateFranchise(fr.id, nameCtrl.text.trim(), descCtrl.text.trim(), notesCtrl.text.trim());
    }
    nameCtrl.dispose();
    descCtrl.dispose();
    notesCtrl.dispose();
  }

  Future<void> _confirmDeleteFranchise(FranchiseModel fr) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete franchise "${fr.name}"?'),
        content: const Text('Movies and shows inside stay safely in your library; only this franchise grouping is removed.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep')),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete', style: TextStyle(color: HudColors.red)),
          ),
        ],
      ),
    );
    if (ok == true) await c.deleteFranchise(fr.id);
  }

  Future<void> _openEditCollectionDialog(CollectionModel col) async {
    final nameCtrl = TextEditingController(text: col.name);
    final descCtrl = TextEditingController(text: col.description);
    final notesCtrl = TextEditingController(text: col.notes);
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Edit "${col.name}"'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Name *')),
            const SizedBox(height: 8),
            TextField(controller: descCtrl, decoration: const InputDecoration(labelText: 'Description')),
            const SizedBox(height: 8),
            TextField(controller: notesCtrl, maxLines: 2, decoration: const InputDecoration(labelText: 'Notes')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
        ],
      ),
    );
    if (ok == true && nameCtrl.text.trim().isNotEmpty) {
      await c.updateCollection(col.id, nameCtrl.text.trim(), descCtrl.text.trim(), notesCtrl.text.trim());
    }
    nameCtrl.dispose();
    descCtrl.dispose();
    notesCtrl.dispose();
  }

  Future<void> _confirmDeleteCollection(CollectionModel col) async {
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Delete collection "${col.name}"?'),
        content: const Text('Media items stay safely in your library; only this collection list is removed.'),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep')),
          TextButton(
            onPressed: () => Navigator.pop(ctx, true),
            child: const Text('Delete', style: TextStyle(color: HudColors.red)),
          ),
        ],
      ),
    );
    if (ok == true) await c.deleteCollection(col.id);
  }

  Color _parseHexColor(String hex, {Color fallback = HudColors.sky}) {
    final clean = hex.replaceAll('#', '').trim();
    final value = int.tryParse(clean.length == 6 ? 'FF$clean' : clean, radix: 16);
    return value == null ? fallback : Color(value);
  }

  Future<void> _openManageStatusesDialog() async {
    const palette = ['#62B8F5', '#2DD4BF', '#34D399', '#FBBF24', '#F87171', '#A78BFA', '#F472B6'];
    final labelCtrl = TextEditingController();
    var chosenColor = palette.first;
    await showDialog<void>(
      context: context,
      builder: (ctx) => ListenableBuilder(
        listenable: c,
        builder: (context, _) => StatefulBuilder(
          builder: (context, setD) => AlertDialog(
            title: const Text('Manage Watch Statuses'),
            content: SizedBox(
              width: 440,
              child: SingleChildScrollView(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    for (final st in c.statuses)
                      Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Row(
                          children: [
                            Container(
                              width: 12,
                              height: 12,
                              decoration: BoxDecoration(
                                color: _parseHexColor(st.colorHex),
                                shape: BoxShape.circle,
                              ),
                            ),
                            const SizedBox(width: 8),
                            Expanded(child: Text(st.label, style: HudText.body)),
                            Text(st.slug, style: HudText.dim),
                            const SizedBox(width: 6),
                            HudIconButton(
                              icon: Icons.edit_outlined,
                              tooltip: 'Rename / recolor',
                              onTap: () => _openEditStatusDialog(st, palette),
                            ),
                            if (!st.isDefault)
                              HudIconButton(
                                icon: Icons.delete_outline_rounded,
                                tooltip: 'Delete status',
                                color: HudColors.red,
                                onTap: () => c.deleteWatchStatusDef(st.id),
                              ),
                          ],
                        ),
                      ),
                    const Divider(height: 20),
                    const Text('Add New Status', style: HudText.strong),
                    const SizedBox(height: 8),
                    TextField(
                      controller: labelCtrl,
                      decoration: const InputDecoration(hintText: 'e.g. Plan to Download, Waiting for Sequel'),
                    ),
                    const SizedBox(height: 8),
                    Wrap(
                      spacing: 8,
                      children: [
                        for (final hex in palette)
                          GestureDetector(
                            onTap: () => setD(() => chosenColor = hex),
                            child: Container(
                              width: 24,
                              height: 24,
                              decoration: BoxDecoration(
                                color: _parseHexColor(hex),
                                shape: BoxShape.circle,
                                border: Border.all(
                                  color: chosenColor == hex ? Colors.white : Colors.transparent,
                                  width: 2,
                                ),
                              ),
                            ),
                          ),
                      ],
                    ),
                  ],
                ),
              ),
            ),
            actions: [
              TextButton(onPressed: () => Navigator.pop(ctx), child: const Text('Close')),
              FilledButton(
                onPressed: () async {
                  final lbl = labelCtrl.text.trim();
                  if (lbl.isEmpty) return;
                  await c.createWatchStatus(lbl, colorHex: chosenColor);
                  labelCtrl.clear();
                },
                child: const Text('Add Status'),
              ),
            ],
          ),
        ),
      ),
    );
    labelCtrl.dispose();
  }

  Future<void> _openEditStatusDialog(WatchStatusModel st, List<String> palette) async {
    final lblCtrl = TextEditingController(text: st.label);
    var colorHex = st.colorHex;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setD) => AlertDialog(
          title: Text('Edit "${st.label}"'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(controller: lblCtrl, decoration: const InputDecoration(labelText: 'Label *')),
              const SizedBox(height: 10),
              Wrap(
                spacing: 8,
                children: [
                  for (final hex in palette)
                    GestureDetector(
                      onTap: () => setD(() => colorHex = hex),
                      child: Container(
                        width: 24,
                        height: 24,
                        decoration: BoxDecoration(
                          color: _parseHexColor(hex),
                          shape: BoxShape.circle,
                          border: Border.all(
                            color: colorHex == hex ? Colors.white : Colors.transparent,
                            width: 2,
                          ),
                        ),
                      ),
                    ),
                ],
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
          ],
        ),
      ),
    );
    if (ok == true && lblCtrl.text.trim().isNotEmpty) {
      await c.updateWatchStatusDef(st.id, lblCtrl.text.trim(), colorHex);
    }
    lblCtrl.dispose();
  }

  Future<void> _openAddMemberDialog(String franchiseId) async {
    if (c.mediaItems.isEmpty) return;
    String chosen = c.mediaItems.first.id;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setS) => AlertDialog(
          title: const Text('Add Media to Franchise'),
          content: DropdownButton<String>(
            isExpanded: true,
            value: chosen,
            dropdownColor: HudColors.raised,
            items: [for (final m in c.mediaItems) DropdownMenuItem(value: m.id, child: Text(m.title))],
            onChanged: (v) => setS(() => chosen = v ?? chosen),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
          ],
        ),
      ),
    );
    if (ok == true) await c.addFranchiseMember(franchiseId, chosen);
  }

  Future<void> _openAddCollectionItemDialog(String collectionId) async {
    if (c.mediaItems.isEmpty) return;
    String chosen = c.mediaItems.first.id;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setS) => AlertDialog(
          title: const Text('Add Media to Collection'),
          content: DropdownButton<String>(
            isExpanded: true,
            value: chosen,
            dropdownColor: HudColors.raised,
            items: [for (final m in c.mediaItems) DropdownMenuItem(value: m.id, child: Text(m.title))],
            onChanged: (v) => setS(() => chosen = v ?? chosen),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
          ],
        ),
      ),
    );
    if (ok == true) await c.addCollectionItem(collectionId, chosen);
  }

  Future<void> _openCreateReminderDialog() async {
    final titleCtrl = TextEditingController();
    final dateCtrl = TextEditingController(text: DateTime.now().toIso8601String().substring(0, 10));
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('New Watch Reminder'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: titleCtrl, decoration: const InputDecoration(labelText: 'Title')),
            const SizedBox(height: 8),
            TextField(controller: dateCtrl, decoration: const InputDecoration(labelText: 'Remind date (YYYY-MM-DD)')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
        ],
      ),
    );
    if (ok == true && titleCtrl.text.trim().isNotEmpty) {
      await c.createReminder(titleCtrl.text.trim(), dateCtrl.text.trim());
    }
    titleCtrl.dispose();
    dateCtrl.dispose();
  }
}

class _ManualMediaForm extends StatefulWidget {
  final EntertainmentController controller;
  final VoidCallback onSaved;

  const _ManualMediaForm({required this.controller, required this.onSaved});

  @override
  State<_ManualMediaForm> createState() => _ManualMediaFormState();
}

class _ManualMediaFormState extends State<_ManualMediaForm> {
  static const _seriesTypes = {'tv_series', 'web_series', 'anime', 'tv_show', 'reality_show'};
  static const _newFranchiseSentinel = '__new_franchise__';
  static const _newCollectionSentinel = '__new_collection__';

  final _title = TextEditingController();
  final _year = TextEditingController();
  final _runtime = TextEditingController();
  final _director = TextEditingController();
  final _totalSeasons = TextEditingController();
  final _epsPerSeason = TextEditingController();
  final _genres = TextEditingController();
  final _industries = TextEditingController();
  final _languages = TextEditingController();
  final _countries = TextEditingController();
  final _posterUrl = TextEditingController();
  final _overview = TextEditingController();
  String _type = 'movie';
  String _status = 'want_to_watch';
  String? _franchiseId;
  String? _collectionId;
  bool _saving = false;

  bool get _isSeries => _seriesTypes.contains(_type);

  @override
  void dispose() {
    _title.dispose();
    _year.dispose();
    _runtime.dispose();
    _director.dispose();
    _totalSeasons.dispose();
    _epsPerSeason.dispose();
    _genres.dispose();
    _industries.dispose();
    _languages.dispose();
    _countries.dispose();
    _posterUrl.dispose();
    _overview.dispose();
    super.dispose();
  }

  List<String> _split(String raw) => [for (final s in raw.split(',')) if (s.trim().isNotEmpty) s.trim()];

  Future<String?> _quickCreateDialog(String title, Future<String?> Function(String name, String desc) onCreate) async {
    final nameCtrl = TextEditingController();
    final descCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text(title),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: nameCtrl, autofocus: true, decoration: const InputDecoration(labelText: 'Name *')),
            const SizedBox(height: 8),
            TextField(controller: descCtrl, decoration: const InputDecoration(labelText: 'Description')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Create')),
        ],
      ),
    );
    String? createdId;
    if (ok == true && nameCtrl.text.trim().isNotEmpty) {
      createdId = await onCreate(nameCtrl.text.trim(), descCtrl.text.trim());
    }
    nameCtrl.dispose();
    descCtrl.dispose();
    return createdId;
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    final labels = c.statusLabelsMap;
    final statusVal = labels.containsKey(_status) ? _status : (labels.keys.isNotEmpty ? labels.keys.first : 'want_to_watch');
    final frVal = (_franchiseId != null && c.franchises.any((f) => f.id == _franchiseId)) ? _franchiseId : null;
    final colVal = (_collectionId != null && c.collections.any((col) => col.id == _collectionId)) ? _collectionId : null;

    return HudCard(
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            _isSeries ? 'Add Series / Show Manually' : 'Add Movie / Media Manually',
            style: HudText.section,
          ),
          const SizedBox(height: 10),
          TextField(controller: _title, decoration: const InputDecoration(labelText: 'Title *')),
          const SizedBox(height: 8),
          Wrap(
            spacing: 10,
            runSpacing: 8,
            children: [
              SizedBox(
                width: 170,
                child: DropdownButtonFormField<String>(
                  initialValue: _type,
                  decoration: const InputDecoration(labelText: 'Content Type'),
                  items: [for (final e in contentTypeLabels.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
                  onChanged: (v) => setState(() => _type = v ?? 'movie'),
                ),
              ),
              SizedBox(
                width: 175,
                child: DropdownButtonFormField<String>(
                  initialValue: statusVal,
                  decoration: const InputDecoration(labelText: 'Watch Status'),
                  items: [for (final e in labels.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
                  onChanged: (v) => setState(() => _status = v ?? statusVal),
                ),
              ),
              SizedBox(
                width: 105,
                child: TextField(
                  controller: _year,
                  keyboardType: TextInputType.number,
                  decoration: const InputDecoration(labelText: 'Year'),
                ),
              ),
              if (!_isSeries) ...[
                SizedBox(
                  width: 120,
                  child: TextField(
                    controller: _runtime,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Runtime (m)'),
                  ),
                ),
                SizedBox(
                  width: 190,
                  child: TextField(
                    controller: _director,
                    decoration: const InputDecoration(labelText: 'Director'),
                  ),
                ),
              ] else ...[
                SizedBox(
                  width: 125,
                  child: TextField(
                    controller: _totalSeasons,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Total Seasons'),
                  ),
                ),
                SizedBox(
                  width: 135,
                  child: TextField(
                    controller: _epsPerSeason,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Eps / Season'),
                  ),
                ),
                SizedBox(
                  width: 130,
                  child: TextField(
                    controller: _runtime,
                    keyboardType: TextInputType.number,
                    decoration: const InputDecoration(labelText: 'Ep Runtime (m)'),
                  ),
                ),
              ],
            ],
          ),
          const SizedBox(height: 8),
          Wrap(
            spacing: 10,
            runSpacing: 8,
            children: [
              SizedBox(
                width: 260,
                child: DropdownButtonFormField<String?>(
                  key: ValueKey('fr_${frVal ?? "none"}_${c.franchises.length}'),
                  initialValue: frVal,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Add to Franchise (optional)'),
                  items: [
                    const DropdownMenuItem<String?>(value: null, child: Text('None (Standalone)')),
                    for (final f in c.franchises)
                      DropdownMenuItem<String?>(
                        value: f.id,
                        child: Text(f.name, overflow: TextOverflow.ellipsis),
                      ),
                    const DropdownMenuItem<String?>(
                      value: _newFranchiseSentinel,
                      child: Text('+ New Franchise...'),
                    ),
                  ],
                  onChanged: (v) async {
                    if (v == _newFranchiseSentinel) {
                      final newId = await _quickCreateDialog(
                        'New Franchise',
                        (n, d) async => (await c.createFranchise(n, d))?.id,
                      );
                      if (mounted) setState(() => _franchiseId = newId);
                    } else {
                      setState(() => _franchiseId = v);
                    }
                  },
                ),
              ),
              SizedBox(
                width: 260,
                child: DropdownButtonFormField<String?>(
                  key: ValueKey('col_${colVal ?? "none"}_${c.collections.length}'),
                  initialValue: colVal,
                  isExpanded: true,
                  decoration: const InputDecoration(labelText: 'Add to Collection (optional)'),
                  items: [
                    const DropdownMenuItem<String?>(value: null, child: Text('None')),
                    for (final col in c.collections)
                      DropdownMenuItem<String?>(
                        value: col.id,
                        child: Text(col.name, overflow: TextOverflow.ellipsis),
                      ),
                    const DropdownMenuItem<String?>(
                      value: _newCollectionSentinel,
                      child: Text('+ New Collection...'),
                    ),
                  ],
                  onChanged: (v) async {
                    if (v == _newCollectionSentinel) {
                      final newId = await _quickCreateDialog(
                        'New Collection',
                        (n, d) async => (await c.createCollection(n, d))?.id,
                      );
                      if (mounted) setState(() => _collectionId = newId);
                    } else {
                      setState(() => _collectionId = v);
                    }
                  },
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          TextField(controller: _genres, decoration: const InputDecoration(labelText: 'Genres (comma separated)')),
          const SizedBox(height: 8),
          TextField(controller: _industries, decoration: const InputDecoration(labelText: 'Industries (e.g. Hollywood, Bangla, Korean)')),
          const SizedBox(height: 8),
          TextField(controller: _languages, decoration: const InputDecoration(labelText: 'Languages')),
          const SizedBox(height: 8),
          TextField(controller: _countries, decoration: const InputDecoration(labelText: 'Countries')),
          const SizedBox(height: 8),
          TextField(controller: _posterUrl, decoration: const InputDecoration(labelText: 'Cover / Poster URL (downloaded & saved locally)')),
          const SizedBox(height: 8),
          TextField(controller: _overview, maxLines: 3, decoration: const InputDecoration(labelText: 'Overview')),
          const SizedBox(height: 12),
          FilledButton(
            onPressed: _saving
                ? null
                : () async {
                    final title = _title.text.trim();
                    if (title.isEmpty) return;
                    setState(() => _saving = true);
                    try {
                      final created = await c.createMedia({
                        'title': title,
                        'content_type': _type,
                        'overview': _overview.text.trim(),
                        if (int.tryParse(_year.text) != null) 'release_year': int.parse(_year.text),
                        if (int.tryParse(_runtime.text) != null) 'runtime_minutes': int.parse(_runtime.text),
                        if (!_isSeries && _director.text.trim().isNotEmpty) 'director': _director.text.trim(),
                        'genres': _split(_genres.text),
                        'industries': _split(_industries.text),
                        'languages': _split(_languages.text),
                        'countries': _split(_countries.text),
                        if (_posterUrl.text.trim().isNotEmpty) 'poster_url': _posterUrl.text.trim(),
                        'add_to_watchlist': true,
                        'watchlist_status': statusVal,
                      });
                      if (created != null) {
                        final mediaId = created.summary.id;
                        if (_franchiseId != null) {
                          await c.addFranchiseMember(_franchiseId!, mediaId);
                        }
                        if (_collectionId != null) {
                          await c.addCollectionItem(_collectionId!, mediaId);
                        }
                        if (_isSeries) {
                          final nSeasons = (int.tryParse(_totalSeasons.text.trim()) ?? 0).clamp(0, 30);
                          final nEps = (int.tryParse(_epsPerSeason.text.trim()) ?? 0).clamp(0, 100);
                          final epRuntime = int.tryParse(_runtime.text.trim());
                          for (var sIdx = 1; sIdx <= nSeasons; sIdx++) {
                            final sid = await c.addSeason(
                              mediaId,
                              sIdx,
                              'Season $sIdx',
                              episodeCount: nEps > 0 ? nEps : null,
                              releaseDate: sIdx == 1 && _year.text.trim().isNotEmpty ? _year.text.trim() : null,
                              reload: false,
                            );
                            if (sid != null && nEps > 0) {
                              for (var eIdx = 1; eIdx <= nEps; eIdx++) {
                                await c.addEpisode(
                                  mediaId,
                                  sid,
                                  eIdx,
                                  'Episode $eIdx',
                                  runtime: epRuntime,
                                  reload: false,
                                );
                              }
                            }
                          }
                        }
                        await c.refreshAll();
                        widget.onSaved();
                      }
                    } finally {
                      if (mounted) setState(() => _saving = false);
                    }
                  },
            child: Text(_saving ? 'Saving...' : 'Save to Library'),
          ),
        ],
      ),
    );
  }
}

class _MediaDetailView extends StatefulWidget {
  final EntertainmentController controller;
  final MediaDetailModel detail;

  const _MediaDetailView({required this.controller, required this.detail});

  @override
  State<_MediaDetailView> createState() => _MediaDetailViewState();
}

class _MediaDetailViewState extends State<_MediaDetailView> {
  final _noteCtrl = TextEditingController();
  double _ratingDraft = 7;

  @override
  void initState() {
    super.initState();
    _ratingDraft = (widget.detail.summary.personalRating ?? 7).toDouble();
  }

  @override
  void dispose() {
    _noteCtrl.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final c = widget.controller;
    final d = widget.detail;
    final s = d.summary;
    final prog = d.seriesProgress;
    return ListView(
      padding: const EdgeInsets.all(16),
      children: [
        Row(
          children: [
            IconButton(icon: const Icon(Icons.arrow_back_rounded), onPressed: c.closeMedia),
            Expanded(child: Text(s.title, style: HudText.page)),
            HudIconButton(
              icon: s.isFavorite ? Icons.favorite_rounded : Icons.favorite_border_rounded,
              tooltip: 'Toggle favorite',
              color: s.isFavorite ? HudColors.red : HudColors.textDim,
              onTap: () => c.toggleFavorite(s.id),
            ),
            HudIconButton(
              icon: Icons.edit_outlined,
              tooltip: 'Edit media',
              onTap: () => _promptEditMedia(c, d),
            ),
            HudIconButton(
              icon: Icons.image_outlined,
              tooltip: 'Save cover pic',
              onTap: () => _promptSaveCover(c, s.id),
            ),
            if (c.tmdbConfigured || d.hasTmdbId)
              HudIconButton(
                icon: Icons.sync_rounded,
                tooltip: 'Auto-match & sync with TMDb',
                onTap: c.isLoading ? null : () => c.syncMediaTmdb(s.id),
              ),
            HudIconButton(
              icon: Icons.delete_outline_rounded,
              tooltip: 'Delete media',
              color: HudColors.red,
              onTap: () async {
                final ok = await showDialog<bool>(
                  context: context,
                  builder: (ctx) => AlertDialog(
                    title: Text('Delete "${s.title}"?'),
                    content: const Text('This removes it from your library, watchlist, and history.'),
                    actions: [
                      TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Keep')),
                      TextButton(
                        onPressed: () => Navigator.pop(ctx, true),
                        child: const Text('Delete', style: TextStyle(color: HudColors.red)),
                      ),
                    ],
                  ),
                );
                if (ok == true) await c.deleteMedia(s.id);
              },
            ),
          ],
        ),
        const SizedBox(height: 8),
        HudCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              Row(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  if (resolveEntertainmentCoverUrl(s.posterUrl, baseUrl: c.coverBaseUrl) case final coverUrl?)
                    Padding(
                      padding: const EdgeInsets.only(right: 14),
                      child: ClipRRect(
                        borderRadius: HudRadius.medium,
                        child: Image.network(
                          coverUrl,
                          width: 96,
                          height: 140,
                          fit: BoxFit.cover,
                          errorBuilder: (_, _, _) => Container(
                            width: 96,
                            height: 140,
                            color: HudColors.raised,
                            child: const Icon(Icons.broken_image_outlined, color: HudColors.textDim),
                          ),
                        ),
                      ),
                    ),
                  Expanded(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        Wrap(
                          spacing: 8,
                          runSpacing: 6,
                          children: [
                            HudBadge(s.typeLabel, color: HudColors.sky),
                            if (s.releaseYear != null) HudBadge('${s.releaseYear}'),
                            if (s.runtimeMinutes != null) HudBadge('${s.runtimeMinutes}m'),
                            for (final g in s.genres) HudBadge(g, color: HudColors.teal),
                            for (final ind in s.industries) HudBadge(ind, color: HudColors.amber),
                            if (s.externalRating != null) HudBadge('TMDb ${s.externalRating!.toStringAsFixed(1)}', color: HudColors.steel),
                          ],
                        ),
                        if (s.overview.isNotEmpty) ...[
                          const SizedBox(height: 10),
                          Text(s.overview, style: HudText.body),
                        ],
                        if (d.franchises.isNotEmpty || d.collections.isNotEmpty) ...[
                          const SizedBox(height: 10),
                          Wrap(
                            spacing: 6,
                            runSpacing: 6,
                            children: [
                              for (final fr in d.franchises)
                                HudBadge('Franchise: ${fr.name}', color: HudColors.tealSoft),
                              for (final col in d.collections)
                                HudBadge('Collection: $col', color: HudColors.steel),
                            ],
                          ),
                        ],
                      ],
                    ),
                  ),
                ],
              ),
              const SizedBox(height: 12),
              Wrap(
                spacing: 8,
                runSpacing: 6,
                children: [
                  for (final e in c.statusLabelsMap.entries)
                    ChoiceChip(
                      label: Text(e.value),
                      selected: s.watchStatus == e.key,
                      onSelected: (_) => c.setWatchStatus(s.id, e.key),
                    ),
                ],
              ),
              const SizedBox(height: 12),
              Row(
                children: [
                  Text('Your Rating: ${_ratingDraft.round()}/10', style: HudText.strong),
                  Expanded(
                    child: Slider(
                      value: _ratingDraft,
                      min: 1,
                      max: 10,
                      divisions: 9,
                      onChanged: (v) => setState(() => _ratingDraft = v),
                    ),
                  ),
                  FilledButton(
                    onPressed: () => c.setRating(s.id, _ratingDraft.round(), d.review ?? ''),
                    child: const Text('Rate'),
                  ),
                ],
              ),
            ],
          ),
        ),
        if (prog != null || d.seasons.isNotEmpty) ...[
          const SizedBox(height: 14),
          HudHeading(
            title: 'Seasons & Episodes',
            detail: prog == null
                ? null
                : prog.totalTrackableEpisodes == 0
                    ? 'Episode count unknown'
                    : '${prog.watchedEpisodes}/${prog.totalTrackableEpisodes} watched (${prog.completionPct?.toStringAsFixed(1) ?? "0"}%)',
            actions: [
              if (prog?.nextUnwatchedEpisode case final nextEp?)
                FilledButton.icon(
                  onPressed: () => c.setEpisodeWatched(s.id, nextEp.id, true),
                  icon: const Icon(Icons.play_arrow_rounded, size: 16),
                  label: Text('Watch E${nextEp.episodeNumber}'),
                ),
              const SizedBox(width: 6),
              OutlinedButton.icon(
                onPressed: () => _promptAddSeason(c, s.id, d.seasons.length + 1),
                icon: const Icon(Icons.add_rounded, size: 16),
                label: const Text('Season'),
              ),
            ],
          ),
          const SizedBox(height: 8),
          for (final season in d.seasons)
            HudCard(
              margin: const EdgeInsets.only(bottom: 10),
              padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 4),
              child: Theme(
                data: Theme.of(context).copyWith(dividerColor: Colors.transparent),
                child: ExpansionTile(
                  tilePadding: EdgeInsets.zero,
                  childrenPadding: const EdgeInsets.only(bottom: 8),
                  initiallyExpanded: season.parts.isNotEmpty || season.totalTrackableEpisodes <= 5,
                  title: Wrap(
                    spacing: 8,
                    runSpacing: 4,
                    crossAxisAlignment: WrapCrossAlignment.center,
                    children: [
                      Text(season.name, style: HudText.section),
                      if (season.totalTrackableEpisodes > 0)
                        HudBadge(
                          '${season.watchedEpisodes}/${season.totalTrackableEpisodes} watched',
                          color: season.watchedEpisodes == season.totalTrackableEpisodes ? HudColors.green : HudColors.teal,
                        )
                      else
                        HudBadge(
                          season.status == 'upcoming' ? 'Upcoming' : (season.status == 'completed' ? 'Completed' : 'Ep count unknown'),
                          color: season.status == 'upcoming' ? HudColors.amber : (season.status == 'completed' ? HudColors.green : HudColors.steel),
                        ),
                      if (season.releaseDate != null && season.releaseDate!.isNotEmpty)
                        Text(season.releaseDate!, style: HudText.dim),
                    ],
                  ),
                  trailing: Row(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      if (season.totalTrackableEpisodes > 0)
                        TextButton(
                          onPressed: () => c.markSeasonWatched(
                            s.id,
                            season.id,
                            season.watchedEpisodes < season.totalTrackableEpisodes,
                          ),
                          child: Text(season.watchedEpisodes < season.totalTrackableEpisodes ? 'Mark Watched' : 'Unwatch'),
                        ),
                      HudIconButton(
                        icon: Icons.edit_outlined,
                        tooltip: 'Edit season / year',
                        onTap: () => _promptEditSeason(c, s.id, season),
                      ),
                      TextButton(
                        onPressed: () => _promptAddEpisode(c, s.id, season),
                        child: const Text('+ Ep'),
                      ),
                    ],
                  ),
                  children: [
                    if (season.parts.isNotEmpty)
                      for (final part in season.parts) ...[
                        Padding(
                          padding: const EdgeInsets.only(top: 6, bottom: 4),
                          child: Align(
                            alignment: Alignment.centerLeft,
                            child: Text(
                              '${part.name} (${part.watchedEpisodes}/${part.totalTrackableEpisodes})',
                              style: HudText.strong.copyWith(color: HudColors.tealSoft),
                            ),
                          ),
                        ),
                        for (final ep in part.episodes) _episodeTile(c, s.id, ep),
                      ],
                    for (final ep in season.episodes) _episodeTile(c, s.id, ep),
                  ],
                ),
              ),
            ),
        ],
        const SizedBox(height: 14),
        HudCard(
          child: Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const Text('Personal Notes', style: HudText.section),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _noteCtrl,
                      decoration: const InputDecoration(hintText: 'Add a thought or review note...'),
                    ),
                  ),
                  const SizedBox(width: 8),
                  FilledButton(
                    onPressed: () {
                      final txt = _noteCtrl.text.trim();
                      if (txt.isEmpty) return;
                      c.addNote('media', s.id, txt);
                      _noteCtrl.clear();
                    },
                    child: const Text('Add'),
                  ),
                ],
              ),
              const SizedBox(height: 8),
              for (final n in d.notes)
                Padding(
                  padding: const EdgeInsets.only(bottom: 6),
                  child: Text('• ${n.content}', style: HudText.body),
                ),
            ],
          ),
        ),
      ],
    );
  }

  Widget _episodeTile(EntertainmentController c, String mediaId, EpisodeModel ep) => CheckboxListTile(
        dense: true,
        contentPadding: EdgeInsets.zero,
        value: ep.watched,
        title: Text('E${ep.episodeNumber} — ${ep.name}', style: HudText.body),
        subtitle: ep.runtimeMinutes != null ? Text('${ep.runtimeMinutes}m', style: HudText.dim) : null,
        onChanged: (v) => c.setEpisodeWatched(mediaId, ep.id, v ?? false),
      );

  Future<void> _promptEditMedia(EntertainmentController c, MediaDetailModel d) async {
    final s = d.summary;
    final titleCtrl = TextEditingController(text: s.title);
    final origTitleCtrl = TextEditingController(text: s.originalTitle ?? '');
    final yearCtrl = TextEditingController(text: s.releaseYear?.toString() ?? '');
    final dateCtrl = TextEditingController(text: s.releaseDate ?? '');
    final runtimeCtrl = TextEditingController(text: s.runtimeMinutes?.toString() ?? '');
    final directorCtrl = TextEditingController(text: d.director ?? '');
    final origLangCtrl = TextEditingController(text: s.originalLanguage ?? '');
    final genresCtrl = TextEditingController(text: s.genres.join(', '));
    final industriesCtrl = TextEditingController(text: s.industries.join(', '));
    final languagesCtrl = TextEditingController(text: s.languages.join(', '));
    final countriesCtrl = TextEditingController(text: s.countries.join(', '));
    final posterCtrl = TextEditingController(text: s.posterUrl ?? '');
    final backdropCtrl = TextEditingController(text: s.backdropUrl ?? '');
    final overviewCtrl = TextEditingController(text: s.overview);
    final tmdbQueryCtrl = TextEditingController(text: s.title);
    var selectedType = s.contentType;
    var tmdbHits = <TmdbSearchHit>[];
    var tmdbSearching = false;
    String? tmdbErr;

    List<String> splitCsv(String raw) => [for (final x in raw.split(',')) if (x.trim().isNotEmpty) x.trim()];

    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setD) => AlertDialog(
          title: Text('Edit "${s.title}"'),
          content: SizedBox(
            width: 560,
            child: SingleChildScrollView(
              padding: const EdgeInsets.only(top: 6),
              child: Column(
                mainAxisSize: MainAxisSize.min,
                crossAxisAlignment: CrossAxisAlignment.stretch,
                children: [
                  if (c.tmdbConfigured) ...[
                    Container(
                      padding: const EdgeInsets.all(10),
                      margin: const EdgeInsets.only(bottom: 12),
                      decoration: BoxDecoration(
                        color: HudColors.field,
                        borderRadius: HudRadius.medium,
                        border: Border.all(color: HudColors.line),
                      ),
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          const Text('Find in TMDb', style: HudText.strong),
                          const SizedBox(height: 6),
                          Row(
                            children: [
                              Expanded(
                                child: TextField(
                                  controller: tmdbQueryCtrl,
                                  decoration: const InputDecoration(
                                    hintText: 'e.g. Avatar: The Way of Water',
                                    isDense: true,
                                  ),
                                  onSubmitted: (_) async {
                                    final q = tmdbQueryCtrl.text.trim();
                                    if (q.isEmpty) return;
                                    setD(() {
                                      tmdbSearching = true;
                                      tmdbErr = null;
                                    });
                                    try {
                                      final hits = await c.searchTmdbForPicker(q);
                                      setD(() => tmdbHits = hits);
                                    } catch (e) {
                                      setD(() => tmdbErr = '$e');
                                    } finally {
                                      setD(() => tmdbSearching = false);
                                    }
                                  },
                                ),
                              ),
                              const SizedBox(width: 8),
                              FilledButton(
                                onPressed: tmdbSearching
                                    ? null
                                    : () async {
                                        final q = tmdbQueryCtrl.text.trim();
                                        if (q.isEmpty) return;
                                        setD(() {
                                          tmdbSearching = true;
                                          tmdbErr = null;
                                        });
                                        try {
                                          final hits = await c.searchTmdbForPicker(q);
                                          setD(() => tmdbHits = hits);
                                        } catch (e) {
                                          setD(() => tmdbErr = '$e');
                                        } finally {
                                          setD(() => tmdbSearching = false);
                                        }
                                      },
                                child: Text(tmdbSearching ? '...' : 'Search TMDb'),
                              ),
                            ],
                          ),
                          if (tmdbErr != null) ...[
                            const SizedBox(height: 6),
                            Text(tmdbErr!, style: HudText.dim.copyWith(color: HudColors.red)),
                          ],
                          for (final hit in tmdbHits.take(6))
                            Padding(
                              padding: const EdgeInsets.only(top: 6),
                              child: Row(
                                children: [
                                  if (hit.posterUrl != null && hit.posterUrl!.isNotEmpty)
                                    Padding(
                                      padding: const EdgeInsets.only(right: 8),
                                      child: ClipRRect(
                                        borderRadius: HudRadius.small,
                                        child: Image.network(
                                          hit.posterUrl!,
                                          width: 30,
                                          height: 44,
                                          fit: BoxFit.cover,
                                          errorBuilder: (_, _, _) => const SizedBox(width: 30, height: 44),
                                        ),
                                      ),
                                    ),
                                  Expanded(
                                    child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Text('${hit.title} (${hit.releaseYear ?? "n/a"})', maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong),
                                        Text(
                                          '${contentTypeLabels[hit.mediaType] ?? hit.mediaType}'
                                          '${hit.externalRating != null ? " • TMDb ${hit.externalRating!.toStringAsFixed(1)}" : ""}',
                                          style: HudText.dim,
                                        ),
                                      ],
                                    ),
                                  ),
                                  TextButton(
                                    onPressed: () async {
                                      final linked = await c.linkMediaToTmdb(s.id, hit.tmdbId, hit.mediaType);
                                      if (linked && ctx.mounted) Navigator.pop(ctx, false);
                                    },
                                    child: const Text('Use Match'),
                                  ),
                                ],
                              ),
                            ),
                        ],
                      ),
                    ),
                  ],
                  TextField(controller: titleCtrl, decoration: const InputDecoration(labelText: 'Title *')),
                  const SizedBox(height: 8),
                  TextField(controller: origTitleCtrl, decoration: const InputDecoration(labelText: 'Original Title')),
                  const SizedBox(height: 8),
                  DropdownButtonFormField<String>(
                    initialValue: contentTypeLabels.containsKey(selectedType) ? selectedType : 'movie',
                    decoration: const InputDecoration(labelText: 'Content Type'),
                    items: [for (final e in contentTypeLabels.entries) DropdownMenuItem(value: e.key, child: Text(e.value))],
                    onChanged: (v) => setD(() => selectedType = v ?? selectedType),
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(child: TextField(controller: yearCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Release Year'))),
                      const SizedBox(width: 8),
                      Expanded(child: TextField(controller: dateCtrl, decoration: const InputDecoration(labelText: 'Release Date (YYYY-MM-DD)'))),
                      const SizedBox(width: 8),
                      Expanded(child: TextField(controller: runtimeCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Runtime (min)'))),
                    ],
                  ),
                  const SizedBox(height: 8),
                  Row(
                    children: [
                      Expanded(child: TextField(controller: directorCtrl, decoration: const InputDecoration(labelText: 'Director / Creator'))),
                      const SizedBox(width: 8),
                      Expanded(child: TextField(controller: origLangCtrl, decoration: const InputDecoration(labelText: 'Original Language'))),
                    ],
                  ),
                  const SizedBox(height: 8),
                  TextField(controller: genresCtrl, decoration: const InputDecoration(labelText: 'Genres (comma separated)')),
                  const SizedBox(height: 8),
                  TextField(controller: industriesCtrl, decoration: const InputDecoration(labelText: 'Industries (comma separated)')),
                  const SizedBox(height: 8),
                  TextField(controller: languagesCtrl, decoration: const InputDecoration(labelText: 'Languages (comma separated)')),
                  const SizedBox(height: 8),
                  TextField(controller: countriesCtrl, decoration: const InputDecoration(labelText: 'Countries (comma separated)')),
                  const SizedBox(height: 8),
                  TextField(controller: posterCtrl, decoration: const InputDecoration(labelText: 'Cover / Poster URL (saved locally)')),
                  const SizedBox(height: 8),
                  TextField(controller: backdropCtrl, decoration: const InputDecoration(labelText: 'Backdrop URL (saved locally)')),
                  const SizedBox(height: 8),
                  TextField(controller: overviewCtrl, maxLines: 3, decoration: const InputDecoration(labelText: 'Overview')),
                ],
              ),
            ),
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save Changes')),
          ],
        ),
      ),
    );

    if (ok == true && titleCtrl.text.trim().isNotEmpty) {
      final body = <String, dynamic>{
        'title': titleCtrl.text.trim(),
        'content_type': selectedType,
        'original_title': origTitleCtrl.text.trim().isEmpty ? null : origTitleCtrl.text.trim(),
        'release_date': dateCtrl.text.trim().isEmpty ? null : dateCtrl.text.trim(),
        'release_year': int.tryParse(yearCtrl.text.trim()),
        'runtime_minutes': int.tryParse(runtimeCtrl.text.trim()),
        'director': directorCtrl.text.trim().isEmpty ? null : directorCtrl.text.trim(),
        'original_language': origLangCtrl.text.trim().isEmpty ? null : origLangCtrl.text.trim(),
        'genres': splitCsv(genresCtrl.text),
        'industries': splitCsv(industriesCtrl.text),
        'languages': splitCsv(languagesCtrl.text),
        'countries': splitCsv(countriesCtrl.text),
        'overview': overviewCtrl.text.trim(),
        if (posterCtrl.text.trim().isNotEmpty) 'poster_url': posterCtrl.text.trim(),
        if (backdropCtrl.text.trim().isNotEmpty) 'backdrop_url': backdropCtrl.text.trim(),
        'mark_manual': true,
      };
      await c.updateMedia(s.id, body);
    }

    titleCtrl.dispose();
    origTitleCtrl.dispose();
    yearCtrl.dispose();
    dateCtrl.dispose();
    runtimeCtrl.dispose();
    directorCtrl.dispose();
    origLangCtrl.dispose();
    genresCtrl.dispose();
    industriesCtrl.dispose();
    languagesCtrl.dispose();
    countriesCtrl.dispose();
    posterCtrl.dispose();
    backdropCtrl.dispose();
    overviewCtrl.dispose();
    tmdbQueryCtrl.dispose();
  }

  Future<void> _promptSaveCover(EntertainmentController c, String mediaId) async {
    final urlCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Save Cover Picture'),
        content: TextField(
          controller: urlCtrl,
          decoration: const InputDecoration(labelText: 'Image URL (saved locally on disk)'),
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save Cover')),
        ],
      ),
    );
    if (ok == true && urlCtrl.text.trim().isNotEmpty) {
      await c.saveCoverFromUrl(mediaId, urlCtrl.text.trim());
    }
    urlCtrl.dispose();
  }

  Future<void> _promptAddSeason(EntertainmentController c, String mediaId, int nextNum) async {
    final nameCtrl = TextEditingController(text: 'Season $nextNum');
    final yearCtrl = TextEditingController();
    final epsCtrl = TextEditingController();
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: const Text('Add Season'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Season Name')),
            const SizedBox(height: 8),
            TextField(controller: yearCtrl, decoration: const InputDecoration(labelText: 'Year / Date (e.g. 2025 or 2026-03-24)')),
            const SizedBox(height: 8),
            TextField(controller: epsCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Episode Count (optional)')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
        ],
      ),
    );
    if (ok == true && nameCtrl.text.trim().isNotEmpty) {
      await c.addSeason(
        mediaId,
        nextNum,
        nameCtrl.text.trim(),
        episodeCount: int.tryParse(epsCtrl.text.trim()),
        releaseDate: yearCtrl.text.trim().isEmpty ? null : yearCtrl.text.trim(),
      );
    }
    nameCtrl.dispose();
    yearCtrl.dispose();
    epsCtrl.dispose();
  }

  Future<void> _promptEditSeason(EntertainmentController c, String mediaId, SeasonModel season) async {
    final nameCtrl = TextEditingController(text: season.name);
    final dateCtrl = TextEditingController(text: season.releaseDate ?? '');
    final epsCtrl = TextEditingController(text: season.episodeCount?.toString() ?? '');
    var statusVal = season.status;
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => StatefulBuilder(
        builder: (context, setD) => AlertDialog(
          title: Text('Edit ${season.name}'),
          content: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Season Name')),
              const SizedBox(height: 8),
              TextField(controller: dateCtrl, decoration: const InputDecoration(labelText: 'Year / Release Date (e.g. 2024 or 2026-03-24)')),
              const SizedBox(height: 8),
              TextField(controller: epsCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Episode Count (optional)')),
              const SizedBox(height: 8),
              DropdownButtonFormField<String>(
                initialValue: const {'upcoming', 'airing', 'completed', 'cancelled', 'unknown'}.contains(statusVal) ? statusVal : 'unknown',
                decoration: const InputDecoration(labelText: 'Status'),
                items: const [
                  DropdownMenuItem(value: 'completed', child: Text('Completed')),
                  DropdownMenuItem(value: 'airing', child: Text('Airing')),
                  DropdownMenuItem(value: 'upcoming', child: Text('Upcoming')),
                  DropdownMenuItem(value: 'cancelled', child: Text('Cancelled')),
                  DropdownMenuItem(value: 'unknown', child: Text('Unknown')),
                ],
                onChanged: (v) => setD(() => statusVal = v ?? statusVal),
              ),
            ],
          ),
          actions: [
            TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
            FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Save')),
          ],
        ),
      ),
    );
    if (ok == true) {
      await c.updateSeason(
        mediaId,
        season.id,
        name: nameCtrl.text.trim().isEmpty ? null : nameCtrl.text.trim(),
        releaseDate: dateCtrl.text.trim().isEmpty ? null : dateCtrl.text.trim(),
        status: statusVal,
        episodeCount: int.tryParse(epsCtrl.text.trim()),
      );
    }
    nameCtrl.dispose();
    dateCtrl.dispose();
    epsCtrl.dispose();
  }

  Future<void> _promptAddEpisode(EntertainmentController c, String mediaId, SeasonModel season) async {
    final nameCtrl = TextEditingController();
    final numCtrl = TextEditingController(text: '${season.episodes.length + 1}');
    final ok = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        title: Text('Add Episode to ${season.name}'),
        content: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            TextField(controller: numCtrl, keyboardType: TextInputType.number, decoration: const InputDecoration(labelText: 'Episode #')),
            const SizedBox(height: 8),
            TextField(controller: nameCtrl, decoration: const InputDecoration(labelText: 'Episode Title')),
          ],
        ),
        actions: [
          TextButton(onPressed: () => Navigator.pop(ctx, false), child: const Text('Cancel')),
          FilledButton(onPressed: () => Navigator.pop(ctx, true), child: const Text('Add')),
        ],
      ),
    );
    if (ok == true && nameCtrl.text.trim().isNotEmpty) {
      await c.addEpisode(mediaId, season.id, int.tryParse(numCtrl.text) ?? 1, nameCtrl.text.trim());
    }
    nameCtrl.dispose();
    numCtrl.dispose();
  }
}
