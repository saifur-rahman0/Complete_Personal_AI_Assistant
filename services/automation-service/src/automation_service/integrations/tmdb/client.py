"""Backend-only TMDb API client with persistent caching, retry/backoff, and strict secret hygiene."""

from __future__ import annotations

import logging
import time
from typing import Any, Callable, Dict, List, Optional

import httpx
from core_security.http_tls import shared_ssl_context

from automation_service.config import settings
from automation_service.repository.sqlite_entertainment import SqliteEntertainmentRepository
from contracts.entertainment.models import ContentType, TmdbSearchResult

logger = logging.getLogger("automation_service.tmdb")

_LANG_NAMES: Dict[str, str] = {
    "en": "English", "bn": "Bangla", "hi": "Hindi", "ta": "Tamil", "te": "Telugu",
    "ko": "Korean", "ja": "Japanese", "zh": "Chinese", "ml": "Malayalam",
    "es": "Spanish", "fr": "French", "de": "German",
}


class TmdbNotConfiguredError(RuntimeError):
    """Raised when neither TMDB_API_KEY nor TMDB_READ_ACCESS_TOKEN is configured."""


class TmdbApiError(RuntimeError):
    """Raised when TMDb returns an unrecoverable API error."""


class TmdbUnreachableError(TmdbApiError):
    """Raised when TMDb cannot be reached (offline, DNS failure, or read/connect timeout)."""


_NETWORK_EXC = (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout, httpx.WriteTimeout, httpx.PoolTimeout, httpx.NetworkError)


class TmdbClient:
    def __init__(
        self,
        repo: SqliteEntertainmentRepository,
        *,
        api_key: Optional[str] = None,
        read_token: Optional[str] = None,
        base_url: Optional[str] = None,
        image_base_url: Optional[str] = None,
        cache_ttl_seconds: Optional[int] = None,
        client_factory: Optional[Callable[[], httpx.Client]] = None,
    ) -> None:
        self._repo = repo
        self._api_key = api_key if api_key is not None else settings.TMDB_API_KEY
        self._read_token = read_token if read_token is not None else settings.TMDB_READ_ACCESS_TOKEN
        self._base_url = (base_url or settings.TMDB_BASE_URL or "https://api.themoviedb.org/3").rstrip("/")
        self._image_base = (image_base_url or settings.TMDB_IMAGE_BASE_URL or "https://image.tmdb.org/t/p").rstrip("/")
        self._cache_ttl = cache_ttl_seconds if cache_ttl_seconds is not None else int(settings.TMDB_CACHE_TTL_SECONDS)
        self._client_factory = client_factory or (
            lambda: httpx.Client(verify=shared_ssl_context(), timeout=8.0)
        )

    @property
    def is_configured(self) -> bool:
        return bool((self._api_key or "").strip() or (self._read_token or "").strip())

    def _img(self, path: Optional[str], size: str = "w500") -> Optional[str]:
        if not path:
            return None
        return f"{self._image_base}/{size}{path}" if path.startswith("/") else path

    def _get_json(
        self,
        endpoint: str,
        params: Optional[Dict[str, Any]] = None,
        *,
        use_cache: bool = True,
        max_retries: int = 2,
    ) -> Dict[str, Any]:
        if not self.is_configured:
            raise TmdbNotConfiguredError(
                "TMDb credentials are not configured. Set TMDB_API_KEY or TMDB_READ_ACCESS_TOKEN in .env on the backend."
            )
        req_params = {k: v for k, v in (params or {}).items() if v is not None}
        cache_key = f"tmdb:{endpoint}:{sorted(req_params.items())}"
        if use_cache:
            cached = self._repo.get_cache(cache_key)
            if cached is not None:
                return cached

        headers = {"Accept": "application/json"}
        if (self._read_token or "").strip():
            headers["Authorization"] = f"Bearer {self._read_token.strip()}"
        elif (self._api_key or "").strip():
            req_params["api_key"] = self._api_key.strip()

        url = f"{self._base_url}/{endpoint.lstrip('/')}"
        attempts = max(1, int(max_retries))
        last_err: Optional[Exception] = None
        network_failed = False
        for attempt in range(attempts):
            try:
                with self._client_factory() as client:
                    resp = client.get(url, params=req_params, headers=headers)
                if resp.status_code == 429:
                    wait = min(3.0, 0.5 * (2**attempt))
                    logger.warning("TMDb HTTP 429 on %s; backing off %.1fs", endpoint, wait)
                    if attempt < attempts - 1:
                        time.sleep(wait)
                    last_err = TmdbApiError("TMDb rate limit exceeded (429).")
                    network_failed = False
                    continue
                if resp.status_code >= 500:
                    last_err = TmdbApiError(f"TMDb server error ({resp.status_code}).")
                    network_failed = False
                    if attempt < attempts - 1:
                        time.sleep(0.3 * (attempt + 1))
                    continue
                if resp.status_code >= 400:
                    raise TmdbApiError(f"TMDb request failed ({resp.status_code}).")
                data = resp.json()
                if use_cache and isinstance(data, dict):
                    self._repo.set_cache(cache_key, data, ttl_seconds=self._cache_ttl)
                return data
            except _NETWORK_EXC as exc:
                last_err = exc
                network_failed = True
                if attempt < attempts - 1:
                    time.sleep(0.25 * (attempt + 1))
            except (httpx.HTTPError, ValueError) as exc:
                last_err = exc
                network_failed = False
                if attempt < attempts - 1:
                    time.sleep(0.25 * (attempt + 1))
        if network_failed:
            raise TmdbUnreachableError(
                f"TMDb is currently unreachable or timed out ({type(last_err).__name__}). Check your internet connection and try again."
            )
        raise TmdbApiError(f"TMDb request failed after retries: {last_err}")

    def _infer_content_type(self, media_type: str, genres: List[str], orig_lang: Optional[str]) -> ContentType:
        mt = (media_type or "movie").lower()
        if mt == "tv":
            if "Animation" in genres and (orig_lang or "").lower() in ("ja", "japanese"):
                return ContentType.ANIME
            return ContentType.TV_SERIES
        if "Documentary" in genres:
            return ContentType.DOCUMENTARY
        return ContentType.MOVIE

    def _parse_search_hit(self, raw: Dict[str, Any], forced_type: Optional[str] = None) -> TmdbSearchResult:
        mt = (forced_type or raw.get("media_type") or "movie").lower()
        title = str(raw.get("title") or raw.get("name") or "").strip()
        orig = raw.get("original_title") or raw.get("original_name")
        rel_date = raw.get("release_date") or raw.get("first_air_date") or None
        rel_year = int(rel_date[:4]) if rel_date and len(rel_date) >= 4 and rel_date[:4].isdigit() else None
        lang = raw.get("original_language")
        ct = ContentType.TV_SERIES if mt == "tv" else ContentType.MOVIE
        return TmdbSearchResult(
            tmdb_id=str(raw.get("id")),
            media_type=ct,
            title=title or f"TMDb #{raw.get('id')}",
            original_title=orig,
            overview=str(raw.get("overview") or ""),
            release_date=rel_date,
            release_year=rel_year,
            poster_url=self._img(raw.get("poster_path"), "w500"),
            backdrop_url=self._img(raw.get("backdrop_path"), "w1280"),
            external_rating=round(float(raw["vote_average"]), 2) if raw.get("vote_average") else None,
            original_language=_LANG_NAMES.get(lang, lang) if lang else None,
        )

    def search(self, query: str, media_type: str = "multi") -> List[TmdbSearchResult]:
        q = (query or "").strip()
        if not q:
            return []
        mt = media_type.lower()
        if mt == "movie":
            data = self._get_json("search/movie", {"query": q})
            return [self._parse_search_hit(r, "movie") for r in data.get("results", [])[:15]]
        if mt in ("tv", "tv_series", "series", "anime", "web_series"):
            data = self._get_json("search/tv", {"query": q})
            return [self._parse_search_hit(r, "tv") for r in data.get("results", [])[:15]]
        data = self._get_json("search/multi", {"query": q})
        return [
            self._parse_search_hit(r)
            for r in data.get("results", [])
            if str(r.get("media_type")) in ("movie", "tv")
        ][:15]

    def find_by_external_id(self, external_id: str, external_source: str = "imdb_id") -> List[TmdbSearchResult]:
        data = self._get_json(f"find/{external_id}", {"external_source": external_source})
        out: List[TmdbSearchResult] = []
        for r in data.get("movie_results", []):
            out.append(self._parse_search_hit(r, "movie"))
        for r in data.get("tv_results", []):
            out.append(self._parse_search_hit(r, "tv"))
        return out

    def fetch_details(self, tmdb_id: str, media_type: ContentType) -> Dict[str, Any]:
        is_tv = media_type in (
            ContentType.TV_SERIES, ContentType.WEB_SERIES, ContentType.ANIME,
            ContentType.REALITY_SHOW, ContentType.TV_SHOW,
        )
        endpoint = f"tv/{tmdb_id}" if is_tv else f"movie/{tmdb_id}"
        raw = self._get_json(endpoint, {"append_to_response": "credits,external_ids"})
        genres = [str(g.get("name")) for g in raw.get("genres", []) if g.get("name")]
        orig_lang_code = raw.get("original_language")
        orig_lang = _LANG_NAMES.get(orig_lang_code, orig_lang_code) if orig_lang_code else None
        countries = [str(c.get("name")) for c in raw.get("production_countries", []) if c.get("name")]
        if not countries and raw.get("origin_country"):
            countries = [str(c) for c in raw.get("origin_country", [])]
        companies = [str(c.get("name")) for c in raw.get("production_companies", []) if c.get("name")]
        credits = raw.get("credits") or {}
        cast = [
            {"name": c.get("name"), "character": c.get("character"), "profile_url": self._img(c.get("profile_path"), "w185")}
            for c in credits.get("cast", [])[:15]
            if c.get("name")
        ]
        crew_raw = credits.get("crew", [])
        crew = [
            {"name": c.get("name"), "job": c.get("job"), "department": c.get("department")}
            for c in crew_raw[:20]
            if c.get("name")
        ]
        director = next((c.get("name") for c in crew_raw if c.get("job") == "Director"), None)
        if not director and raw.get("created_by"):
            director = ", ".join(c.get("name") for c in raw.get("created_by", [])[:2] if c.get("name"))

        rel_date = raw.get("release_date") or raw.get("first_air_date") or None
        rel_year = int(rel_date[:4]) if rel_date and len(rel_date) >= 4 and rel_date[:4].isdigit() else None
        runtime = raw.get("runtime")
        if runtime is None and raw.get("episode_run_time"):
            runtime = raw["episode_run_time"][0]

        ext_ids: List[Dict[str, Any]] = [
            {
                "provider": "tmdb",
                "external_id": str(raw.get("id") or tmdb_id),
                "external_rating": round(float(raw["vote_average"]), 2) if raw.get("vote_average") else None,
                "external_vote_count": raw.get("vote_count"),
                "external_url": f"https://www.themoviedb.org/{'tv' if is_tv else 'movie'}/{raw.get('id') or tmdb_id}",
            }
        ]
        imdb_id = (raw.get("external_ids") or {}).get("imdb_id") or raw.get("imdb_id")
        if imdb_id:
            ext_ids.append({
                "provider": "imdb",
                "external_id": str(imdb_id),
                "external_url": f"https://www.imdb.com/title/{imdb_id}/",
            })

        inferred_type = self._infer_content_type("tv" if is_tv else "movie", genres, orig_lang_code)
        collection = raw.get("belongs_to_collection")
        seasons = [
            {
                "season_number": int(s.get("season_number", 0)),
                "name": str(s.get("name") or f"Season {s.get('season_number', 0)}"),
                "overview": str(s.get("overview") or ""),
                "poster_url": self._img(s.get("poster_path"), "w500"),
                "release_date": s.get("air_date"),
                "episode_count": s.get("episode_count"),
            }
            for s in (raw.get("seasons") or [])
            if int(s.get("season_number", 0)) >= 0
        ]
        return {
            "title": str(raw.get("title") or raw.get("name") or "").strip(),
            "original_title": raw.get("original_title") or raw.get("original_name"),
            "content_type": inferred_type,
            "overview": str(raw.get("overview") or ""),
            "poster_url": self._img(raw.get("poster_path"), "w500"),
            "backdrop_url": self._img(raw.get("backdrop_path"), "w1280"),
            "release_date": rel_date,
            "release_year": rel_year,
            "runtime_minutes": runtime,
            "original_language": orig_lang,
            "director": director,
            "production_companies": companies,
            "cast": cast,
            "crew": crew,
            "genres": genres,
            "languages": [orig_lang] if orig_lang else [],
            "countries": countries,
            "external_ids": ext_ids,
            "collection_name": collection.get("name") if isinstance(collection, dict) else None,
            "seasons": seasons,
        }

    def fetch_season_episodes(self, tmdb_id: str, season_number: int) -> List[Dict[str, Any]]:
        raw = self._get_json(f"tv/{tmdb_id}/season/{season_number}")
        return [
            {
                "episode_number": int(ep.get("episode_number", 0)),
                "name": str(ep.get("name") or f"Episode {ep.get('episode_number', 0)}"),
                "overview": str(ep.get("overview") or ""),
                "air_date": ep.get("air_date"),
                "runtime_minutes": ep.get("runtime"),
                "still_url": self._img(ep.get("still_path"), "w300"),
            }
            for ep in (raw.get("episodes") or [])
        ]
