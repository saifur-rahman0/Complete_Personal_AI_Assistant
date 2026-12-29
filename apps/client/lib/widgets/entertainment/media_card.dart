import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/models/entertainment.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';

String? resolveEntertainmentCoverUrl(String? url, {String? baseUrl}) {
  if (url == null) return null;
  final trimmed = url.trim();
  if (trimmed.isEmpty) return null;
  if (trimmed.startsWith('http://') || trimmed.startsWith('https://')) return trimmed;
  if (trimmed.startsWith('/') && baseUrl != null && baseUrl.trim().isNotEmpty) {
    final root = baseUrl.endsWith('/') ? baseUrl.substring(0, baseUrl.length - 1) : baseUrl;
    return '$root$trimmed';
  }
  return trimmed;
}

Color statusColor(String? status) => switch (status) {
      'completed' => HudColors.green,
      'watching' || 'rewatching' => HudColors.teal,
      'on_hold' => HudColors.amber,
      'dropped' => HudColors.red,
      _ => HudColors.sky,
    };

class EntertainmentMediaCard extends StatelessWidget {
  final MediaSummary media;
  final bool compactList;
  final VoidCallback onTap;
  final VoidCallback? onToggleFavorite;
  final String? coverBaseUrl;

  const EntertainmentMediaCard({
    super.key,
    required this.media,
    required this.onTap,
    this.compactList = false,
    this.onToggleFavorite,
    this.coverBaseUrl,
  });

  Widget _poster({double width = 56, double height = 80}) {
    final url = resolveEntertainmentCoverUrl(media.posterUrl, baseUrl: coverBaseUrl);
    return ClipRRect(
      borderRadius: HudRadius.small,
      child: Container(
        width: width,
        height: height,
        color: HudColors.raised,
        child: url != null && url.isNotEmpty
            ? Image.network(
                url,
                fit: BoxFit.cover,
                errorBuilder: (_, _, _) => _posterFallback(),
              )
            : _posterFallback(),
      ),
    );
  }

  Widget _posterFallback() => Center(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Icon(
              media.contentType == 'movie' || media.contentType == 'short_film'
                  ? Icons.movie_outlined
                  : Icons.tv_rounded,
              color: HudColors.textDim,
              size: 22,
            ),
            const SizedBox(height: 2),
            Text(
              media.title.isNotEmpty ? media.title[0].toUpperCase() : '?',
              style: HudText.strong.copyWith(color: HudColors.tealSoft),
            ),
          ],
        ),
      );

  @override
  Widget build(BuildContext context) {
    if (compactList) {
      return HudCard(
        onTap: onTap,
        padding: const EdgeInsets.all(10),
        margin: const EdgeInsets.only(bottom: 8),
        child: Row(
          children: [
            _poster(width: 44, height: 64),
            const SizedBox(width: 12),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(media.title, maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.strong),
                  const SizedBox(height: 3),
                  Text(
                    [
                      media.typeLabel,
                      if (media.releaseYear != null) '${media.releaseYear}',
                      if (media.runtimeMinutes != null) '${media.runtimeMinutes}m',
                      if (media.industries.isNotEmpty) media.industries.first,
                    ].join(' • '),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                    style: HudText.dim,
                  ),
                  const SizedBox(height: 5),
                  Wrap(
                    spacing: 6,
                    runSpacing: 4,
                    children: [
                      HudBadge(media.statusLabel, color: statusColor(media.watchStatus)),
                      if (media.personalRating != null)
                        HudBadge('You ${media.personalRating}/10', color: HudColors.amber),
                      if (media.progressPct != null && media.totalEpisodes > 0)
                        HudBadge('${media.watchedEpisodes}/${media.totalEpisodes} (${media.progressPct!.toStringAsFixed(0)}%)', color: HudColors.teal),
                    ],
                  ),
                ],
              ),
            ),
            if (onToggleFavorite != null)
              HudIconButton(
                icon: media.isFavorite ? Icons.favorite_rounded : Icons.favorite_border_rounded,
                tooltip: media.isFavorite ? 'Remove favorite' : 'Favorite',
                color: media.isFavorite ? HudColors.red : HudColors.textDim,
                onTap: onToggleFavorite,
              ),
          ],
        ),
      );
    }

    return HudCard(
      onTap: onTap,
      padding: const EdgeInsets.all(10),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              _poster(width: 58, height: 84),
              const SizedBox(width: 10),
              Expanded(
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(media.title, maxLines: 2, overflow: TextOverflow.ellipsis, style: HudText.strong),
                    const SizedBox(height: 4),
                    Text(
                      [
                        media.typeLabel,
                        if (media.releaseYear != null) '${media.releaseYear}',
                      ].join(' • '),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis,
                      style: HudText.dim,
                    ),
                    const SizedBox(height: 6),
                    HudBadge(media.statusLabel, color: statusColor(media.watchStatus)),
                  ],
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          if (media.progressPct != null && media.totalEpisodes > 0) ...[
            LinearProgressIndicator(value: (media.progressPct! / 100.0).clamp(0.0, 1.0)),
            const SizedBox(height: 4),
            Text('${media.watchedEpisodes}/${media.totalEpisodes} episodes', style: HudText.dim),
          ] else if (media.genres.isNotEmpty)
            Text(media.genres.take(3).join(' • '), maxLines: 1, overflow: TextOverflow.ellipsis, style: HudText.dim),
          const SizedBox(height: 6),
          Row(
            children: [
              if (media.personalRating != null)
                Text('★ ${media.personalRating}/10', style: HudText.number(color: HudColors.amber, size: 12))
              else if (media.externalRating != null)
                Text('TMDb ${media.externalRating!.toStringAsFixed(1)}', style: HudText.number(color: HudColors.steel, size: 11))
              else
                Text('Unrated', style: HudText.dim),
              const Spacer(),
              if (onToggleFavorite != null)
                HudIconButton(
                  icon: media.isFavorite ? Icons.favorite_rounded : Icons.favorite_border_rounded,
                  tooltip: media.isFavorite ? 'Remove favorite' : 'Favorite',
                  color: media.isFavorite ? HudColors.red : HudColors.textDim,
                  onTap: onToggleFavorite,
                ),
            ],
          ),
        ],
      ),
    );
  }
}
