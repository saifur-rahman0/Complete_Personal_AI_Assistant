"""Comprehensive unit & API tests for the Personal Entertainment Library & Watchlist module."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

from fastapi import FastAPI
from fastapi.testclient import TestClient
import httpx
import pytest

from automation_service.api.routes import entertainment as ent_routes
from automation_service.domain.entertainment import (
    DuplicateMediaError,
    EntertainmentService,
)
from automation_service.integrations.tmdb.client import TmdbClient, TmdbNotConfiguredError
from automation_service.repository.sqlite_entertainment import SqliteEntertainmentRepository
from contracts.entertainment.models import (
    BulkEpisodeWatchRequest,
    CollectionCreate,
    CollectionItemAdd,
    ContentType,
    EntertainmentNoteCreate,
    EntertainmentReminderCreate,
    EpisodeCreate,
    EpisodeUpdate,
    ExternalIdInput,
    FranchiseCreate,
    FranchiseMemberCreate,
    ImportConfirmItem,
    ImportConfirmRequest,
    ImportItemAction,
    ImportPreviewRequest,
    ImportSourceFormat,
    MediaCreate,
    MediaRelationshipCreate,
    MediaRelationshipType,
    MediaUpdate,
    OrderUpdateItem,
    OrderUpdateRequest,
    PriorityLevel,
    RandomPickRequest,
    RatingUpsertRequest,
    SeasonCreate,
    SeasonPartCreate,
    TmdbImportRequest,
    UniverseCreate,
    WatchlistUpsertRequest,
    WatchOrderMode,
    WatchSessionCreate,
    WatchStatus,
)


def _make_svc(tmp_path: Path, tmdb_client: TmdbClient | None = None) -> EntertainmentService:
    repo = SqliteEntertainmentRepository(db_path=tmp_path / "test_workforce.db")
    return EntertainmentService(repo=repo, tmdb_client=tmdb_client)


class _FakeResponse:
    def __init__(self, status_code: int, payload: Dict[str, Any]):
        self.status_code = status_code
        self._payload = payload

    def json(self) -> Dict[str, Any]:
        return self._payload


class _FakeClient:
    def __init__(self, handler):
        self._handler = handler

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def get(self, url: str, params=None, headers=None):
        return self._handler(url, params or {}, headers or {})


def test_media_crud_taxonomy_filters_and_duplicate_guard(tmp_path: Path):
    svc = _make_svc(tmp_path)
    m1 = svc.create_media(
        MediaCreate(
            title="Inception",
            content_type=ContentType.MOVIE,
            release_date="2010-07-16",
            runtime_minutes=148,
            genres=["Sci-Fi", "Thriller"],
            industries=["Hollywood"],
            languages=["English"],
            countries=["United States"],
            external_ids=[ExternalIdInput(provider="tmdb", external_id="27205", external_rating=8.4)],
            add_to_watchlist=True,
            watchlist_status=WatchStatus.COMPLETED,
        )
    )
    m2 = svc.create_media(
        MediaCreate(
            title="Hawa",
            content_type=ContentType.MOVIE,
            release_date="2022-07-29",
            runtime_minutes=124,
            genres=["Drama", "Mystery"],
            industries=["Bangla", "Other"],
            languages=["Bangla"],
            countries=["Bangladesh"],
            add_to_watchlist=True,
            watchlist_status=WatchStatus.WANT_TO_WATCH,
        )
    )
    # Duplicate external ID blocked
    with pytest.raises(DuplicateMediaError):
        svc.create_media(
            MediaCreate(
                title="Inception Duplicate",
                external_ids=[ExternalIdInput(provider="tmdb", external_id="27205")],
            )
        )

    # Personal rating is completely independent of TMDb external_rating
    svc.upsert_rating(m1.id, RatingUpsertRequest(score=10, review="Masterpiece"))
    detail = svc.get_media_detail(m1.id)
    assert detail.personal_rating == 10
    assert detail.external_rating == pytest.approx(8.4)

    # Multi-dimension filter
    bangla = svc.list_media(industry="Bangla", language="Bangla")
    assert bangla.total == 1 and bangla.items[0].id == m2.id
    sci_fi = svc.list_media(genre="Sci-Fi", min_rating=9)
    assert sci_fi.total == 1 and sci_fi.items[0].id == m1.id

    # Favorite + notes
    fav = svc.toggle_favorite(m2.id)
    assert fav.is_favorite is True
    assert svc.list_media(favorite=True).total == 1
    svc.add_note(EntertainmentNoteCreate(entity_type="media", entity_id=m2.id, content="Watch this weekend"))
    assert len(svc.list_notes("media", m2.id)) == 1

    # User ownership isolation
    assert svc.list_media(user_id="other_user").total == 0

    svc.delete_media(m2.id)
    assert svc.list_media().total == 1


def test_universe_franchise_orders_and_relationships(tmp_path: Path):
    svc = _make_svc(tmp_path)
    uni = svc.create_universe(UniverseCreate(name="Marvel Cinematic Universe"))
    fr = svc.create_franchise(FranchiseCreate(name="Avengers Saga", universe_id=uni.id))

    a = svc.create_media(MediaCreate(title="First Avenger", release_date="2011-07-22", add_to_watchlist=True, watchlist_status=WatchStatus.COMPLETED))
    b = svc.create_media(MediaCreate(title="Iron Man", release_date="2008-05-02", add_to_watchlist=True, watchlist_status=WatchStatus.COMPLETED))
    c = svc.create_media(MediaCreate(title="Untitled Sequel"))  # Unknown release date

    svc.add_franchise_member(fr.id, FranchiseMemberCreate(media_id=a.id, chronological_order=1))
    svc.add_franchise_member(fr.id, FranchiseMemberCreate(media_id=b.id, chronological_order=2))
    svc.add_franchise_member(fr.id, FranchiseMemberCreate(media_id=c.id, chronological_order=3))

    svc.create_relationship(
        MediaRelationshipCreate(
            source_media_id=b.id,
            target_media_id=a.id,
            relationship_type=MediaRelationshipType.SHARED_UNIVERSE,
        )
    )

    # Default release order keeps Iron Man first, unknown date last
    rel_detail = svc.get_franchise_detail(fr.id, order_mode=WatchOrderMode.RELEASE)
    assert [m.media.title for m in rel_detail.members] == ["Iron Man", "First Avenger", "Untitled Sequel"]
    assert rel_detail.watched_count == 2
    assert rel_detail.pending_count == 1
    assert rel_detail.completion_pct == pytest.approx(66.7, abs=0.2)
    assert len(rel_detail.relationships) == 1

    # Manual order overrides viewing order without touching release dates
    svc.update_franchise_order(
        fr.id,
        OrderUpdateRequest(
            order_mode=WatchOrderMode.MANUAL,
            items=[
                OrderUpdateItem(media_id=c.id, order_index=0),
                OrderUpdateItem(media_id=a.id, order_index=1),
                OrderUpdateItem(media_id=b.id, order_index=2),
            ],
        ),
    )
    man_detail = svc.get_franchise_detail(fr.id, order_mode=WatchOrderMode.MANUAL)
    assert [m.media.title for m in man_detail.members] == ["Untitled Sequel", "First Avenger", "Iron Man"]
    assert svc.get_media_detail(b.id).release_date == "2008-05-02"

    # Chronological order works independently
    chr_detail = svc.get_franchise_detail(fr.id, order_mode=WatchOrderMode.CHRONOLOGICAL)
    assert [m.media.title for m in chr_detail.members] == ["First Avenger", "Iron Man", "Untitled Sequel"]


def test_tv_series_optional_parts_progress_and_unknown_count(tmp_path: Path):
    svc = _make_svc(tmp_path)
    anime = svc.create_media(MediaCreate(title="Attack on Titan", content_type=ContentType.ANIME))
    s1 = svc.create_season(anime.id, SeasonCreate(season_number=1, name="Season 1"))
    p1 = svc.create_part(s1.id, SeasonPartCreate(part_number=1, name="Part 1"))
    part_id = p1.parts[0].id
    ep1 = svc.create_episode(s1.id, EpisodeCreate(episode_number=1, name="To You", part_id=part_id, runtime_minutes=24))
    ep2 = svc.create_episode(s1.id, EpisodeCreate(episode_number=2, name="That Day", part_id=part_id, runtime_minutes=24))

    # Season without parts also supported
    s2 = svc.create_season(anime.id, SeasonCreate(season_number=2, name="Season 2"))
    ep3 = svc.create_episode(s2.id, EpisodeCreate(episode_number=1, name="Beast Titan"))

    # Empty season with unknown count should NOT show misleading 0% or 100%
    empty_show = svc.create_media(MediaCreate(title="Mystery Show", content_type=ContentType.TV_SERIES))
    svc.create_season(empty_show.id, SeasonCreate(season_number=1, name="Season 1"))
    unk_prog = svc.get_series_progress(empty_show.id)
    assert unk_prog.total_trackable_episodes == 0
    assert unk_prog.completion_pct is None

    # Mark ep1 watched -> history created, next unwatched is ep2
    svc.update_episode(ep1.id, EpisodeUpdate(watched=True))
    prog = svc.get_series_progress(anime.id)
    assert prog.watched_episodes == 1
    assert prog.total_trackable_episodes == 3
    assert prog.completion_pct == pytest.approx(33.3, abs=0.2)
    assert prog.next_unwatched_episode is not None and prog.next_unwatched_episode.id == ep2.id

    # Rewatch increments rewatch_count and logs immutable history
    svc.update_episode(ep1.id, EpisodeUpdate(watched=True))
    assert len(svc.list_watch_history(media_id=anime.id)) == 2

    # Bulk mark rest of episodes
    svc.bulk_mark_episodes(BulkEpisodeWatchRequest(episode_ids=[ep2.id, ep3.id], watched=True))
    done_prog = svc.get_series_progress(anime.id)
    assert done_prog.completion_pct == 100.0
    assert done_prog.next_unwatched_episode is None

    # Update season release year/date & status
    from contracts.entertainment.models import SeasonStatus, SeasonUpdate
    updated_s2 = svc.update_season(s2.id, SeasonUpdate(release_date="2017", status=SeasonStatus.COMPLETED))
    assert updated_s2.release_date == "2017"
    assert updated_s2.status == SeasonStatus.COMPLETED


def test_collections_reminders_random_picker_and_analytics(tmp_path: Path):
    svc = _make_svc(tmp_path)
    m1 = svc.create_media(
        MediaCreate(
            title="Interstellar",
            runtime_minutes=169,
            genres=["Sci-Fi"],
            industries=["Hollywood"],
            add_to_watchlist=True,
            watchlist_status=WatchStatus.COMPLETED,
        )
    )
    m2 = svc.create_media(
        MediaCreate(
            title="Short Gem",
            runtime_minutes=78,
            genres=["Sci-Fi"],
            industries=["Bangla"],
            add_to_watchlist=True,
            watchlist_status=WatchStatus.WANT_TO_WATCH,
        )
    )
    svc.toggle_favorite(m2.id)
    svc.upsert_rating(m1.id, RatingUpsertRequest(score=9))
    svc.add_watch_session(WatchSessionCreate(media_id=m1.id, duration_minutes=180, notes="Rewatch night"))

    col = svc.create_collection(CollectionCreate(name="Weekend Sci-Fi"))
    svc.add_collection_item(col.id, CollectionItemAdd(media_id=m1.id))
    svc.add_collection_item(col.id, CollectionItemAdd(media_id=m2.id))
    cd = svc.get_collection_detail(col.id)
    assert cd.total_items == 2 and cd.watched_count == 1 and cd.completion_pct == 50.0

    rem = svc.create_reminder(EntertainmentReminderCreate(media_id=m2.id, title="Watch Short Gem", remind_at="2027-01-10"))
    assert len(svc.list_reminders()) == 1
    svc.delete_reminder(rem.id)
    assert len(svc.list_reminders()) == 0

    pick = svc.random_pick(RandomPickRequest(genre="Sci-Fi", max_runtime_minutes=90, exclude_watched=True))
    assert pick.item is not None and pick.item.id == m2.id
    empty_pick = svc.random_pick(RandomPickRequest(genre="Horror"))
    assert empty_pick.item is None and empty_pick.candidate_count == 0

    dash = svc.get_dashboard()
    assert dash.total_movies == 2 and dash.movies_watched == 1 and dash.movies_pending == 1
    analytics = svc.get_analytics()
    assert analytics.viewing_time.estimated_completed_minutes == 169
    assert analytics.viewing_time.actual_session_minutes == 180
    assert any(b.label == "Sci-Fi" and b.count == 2 for b in analytics.by_genre)


def test_tmdb_client_unconfigured_cache_retry_and_manual_edit_preservation(tmp_path: Path):
    repo = SqliteEntertainmentRepository(db_path=tmp_path / "tmdb.db")
    unconf = TmdbClient(repo, api_key="", read_token="")
    with pytest.raises(TmdbNotConfiguredError):
        unconf.search("Dune")

    calls = {"count": 0}

    def handler(url: str, params: Dict[str, Any], headers: Dict[str, str]):
        calls["count"] += 1
        if "search/multi" in url:
            if calls["count"] == 1:
                return _FakeResponse(429, {})
            return _FakeResponse(200, {"results": [{"id": 438631, "media_type": "movie", "title": "Dune", "release_date": "2021-10-22", "vote_average": 7.8}]})
        if "movie/438631" in url:
            return _FakeResponse(
                200,
                {
                    "id": 438631,
                    "title": "Dune (Updated)",
                    "overview": "Updated TMDb overview",
                    "release_date": "2021-10-22",
                    "runtime": 155,
                    "original_language": "en",
                    "vote_average": 7.9,
                    "genres": [{"name": "Sci-Fi"}],
                    "production_countries": [{"name": "United States"}],
                },
            )
        return _FakeResponse(404, {})

    tmdb = TmdbClient(repo, api_key="test-key", client_factory=lambda: _FakeClient(handler))
    svc = EntertainmentService(repo=repo, tmdb_client=tmdb)

    # First call retries past 429, second call hits SQLite cache
    hits1 = svc.search_tmdb("Dune")
    assert len(hits1) == 1 and hits1[0].tmdb_id == "438631"
    after_first = calls["count"]
    hits2 = svc.search_tmdb("Dune")
    assert len(hits2) == 1 and calls["count"] == after_first

    imported = svc.import_from_tmdb(TmdbImportRequest(tmdb_id="438631", media_type=ContentType.MOVIE, add_to_watchlist=True))
    assert imported.watch_status == WatchStatus.WANT_TO_WATCH
    svc.upsert_rating(imported.id, RatingUpsertRequest(score=9))

    # User manually edits title — subsequent sync must preserve it & personal rating
    svc.update_media(imported.id, MediaUpdate(title="My Custom Dune Title"))
    sync = svc.sync_media_from_tmdb(imported.id)
    assert sync.synced is True
    assert "title" in sync.preserved_manual_fields
    reloaded = svc.get_media_detail(imported.id)
    assert reloaded.title == "My Custom Dune Title"
    assert reloaded.personal_rating == 9
    assert reloaded.watch_status == WatchStatus.WANT_TO_WATCH


def test_microsoft_todo_importer_preview_ambiguous_guard_and_confirm(tmp_path: Path):
    svc = _make_svc(tmp_path)
    svc.create_media(MediaCreate(title="Existing Movie"))

    csv_data = (
        "title,list,status,notes\n"
        "Existing Movie,Favorites,want to watch,Already in DB\n"
        "Attack on Titan,Anime,maybe half done,Check episode\n"
        "Oppenheimer,Movies,want to watch,IMAX\n"
        "Dune,Movies,completed,Watched in theater\n"
    )
    prev = svc.preview_import(ImportPreviewRequest(source_format=ImportSourceFormat.CSV, content=csv_data))
    assert prev.total_rows == 4
    assert prev.duplicate_count == 1
    assert prev.ambiguous_status_count == 1
    amb = next(i for i in prev.items if i.cleaned_title == "Attack on Titan")
    assert amb.status_ambiguous is True and amb.mapped_status is None
    assert amb.inferred_type == ContentType.ANIME

    confirm = svc.confirm_import(
        ImportConfirmRequest(
            items=[
                ImportConfirmItem(
                    title=i.cleaned_title,
                    content_type=i.inferred_type,
                    list_name=i.list_name,
                    mapped_status=i.mapped_status,
                    action=i.suggested_action,
                    duplicate_media_id=i.duplicate_media_id,
                    notes=i.notes,
                )
                for i in prev.items
            ]
        )
    )
    assert confirm.imported == 3
    assert confirm.skipped == 1
    assert "Anime" in confirm.created_collections
    # Ambiguous row MUST NOT have been auto-marked completed
    aot = next(m for m in svc.list_media().items if m.title == "Attack on Titan")
    assert aot.watch_status == WatchStatus.WANT_TO_WATCH


def test_fastapi_entertainment_routes(tmp_path: Path, monkeypatch):
    svc = _make_svc(tmp_path)
    monkeypatch.setattr(ent_routes, "entertainment_service", svc)
    app = FastAPI()
    app.include_router(ent_routes.router)
    client = TestClient(app)

    assert client.get("/api/v1/entertainment/tmdb/status").status_code == 200
    r = client.post("/api/v1/entertainment/media", json={"title": "Blade Runner 2049", "release_year": 2017, "genres": ["Sci-Fi"], "add_to_watchlist": True})
    assert r.status_code == 201
    mid = r.json()["id"]
    assert client.get("/api/v1/entertainment/media").json()["total"] == 1
    assert client.post(f"/api/v1/entertainment/media/{mid}/rating", json={"score": 10}).status_code == 200
    assert client.get("/api/v1/entertainment/dashboard").json()["watchlist_count"] == 1
    assert client.get("/api/v1/entertainment/analytics").json()["total_media"] == 1
    assert client.delete(f"/api/v1/entertainment/media/{mid}").status_code == 200
    assert client.get(f"/api/v1/entertainment/media/{mid}").status_code == 404


def test_cover_storage_download_serve_upload_and_backfill(tmp_path: Path, monkeypatch):
    from automation_service.domain.entertainment_covers import CoverStorage, COVER_API_PREFIX

    # Valid tiny 1x1 PNG bytes
    tiny_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00"
        b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
    )

    class _ImgResp:
        status_code = 200
        headers = {"content-type": "image/png"}
        content = tiny_png

    class _ImgClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url, headers=None):
            return _ImgResp()

    covers = CoverStorage(covers_dir=tmp_path / "covers", client_factory=_ImgClient)
    repo = SqliteEntertainmentRepository(db_path=tmp_path / "covers.db")
    svc = EntertainmentService(repo=repo, covers=covers)

    # Creating media with a remote poster URL downloads & saves it locally
    created = svc.create_media(
        MediaCreate(
            title="Cover Test Movie",
            poster_url="https://image.tmdb.org/t/p/w500/example.png",
        )
    )
    assert created.poster_url is not None and created.poster_url.startswith(COVER_API_PREFIX)
    fname = created.poster_url.split("/")[-1]
    found = covers.get_file(fname)
    assert found is not None and found[0].exists() and found[1] == "image/png"

    # Reject path traversal on cover serving
    assert covers.get_file("../secret.png") is None
    assert covers.get_file("sub/cover.png") is None

    # Base64 upload updates poster_url and marks field manual
    import base64
    updated = svc.save_media_cover(
        created.id,
        kind="poster",
        image_base64=base64.b64encode(tiny_png).decode("ascii"),
        content_type="image/png",
    )
    assert updated.poster_url is not None and updated.poster_url.startswith(COVER_API_PREFIX)
    assert "poster_url" in updated.manually_edited_fields

    # Route serves raw bytes cleanly
    monkeypatch.setattr(ent_routes, "cover_storage", covers)
    monkeypatch.setattr(ent_routes, "entertainment_service", svc)
    app = FastAPI()
    app.include_router(ent_routes.router)
    client = TestClient(app)
    r = client.get(updated.poster_url)
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/png"
    assert r.content == tiny_png

    # Backfill converts legacy remote URLs to local cached files
    repo.update_media_record(created.id, "default", updates={"poster_url": "https://image.tmdb.org/t/p/w500/legacy.png"})
    bf = svc.backfill_remote_covers()
    assert bf["downloaded"] == 1
    assert svc.get_media_detail(created.id).poster_url.startswith(COVER_API_PREFIX)


def test_confirm_import_bulk_is_fast_and_idempotent(tmp_path: Path):
    import time

    svc = _make_svc(tmp_path)
    items = [
        ImportConfirmItem(
            title=f"Movie Title {i}",
            content_type=ContentType.MOVIE,
            list_name=f"List {i % 5}",
            mapped_status=WatchStatus.COMPLETED if i % 2 == 0 else WatchStatus.WANT_TO_WATCH,
            action=ImportItemAction.IMPORT,
        )
        for i in range(200)
    ]
    t0 = time.monotonic()
    r1 = svc.confirm_import(ImportConfirmRequest(items=items))
    elapsed = time.monotonic() - t0
    assert r1.imported == 200
    assert r1.skipped == 0
    assert elapsed < 30.0, f"Bulk import took too long: {elapsed:.2f}s"

    # Re-running the same confirm_import must NOT create duplicate media rows
    r2 = svc.confirm_import(ImportConfirmRequest(items=items))
    assert r2.imported == 0
    assert r2.skipped == 200
    assert svc.list_media().total == 200


def test_auto_and_bulk_sync_tmdb_matches_unlinked_and_preserves_personal_state(tmp_path: Path):
    def handler(url: str, params: Dict[str, Any], headers: Dict[str, str]):
        if "search/movie" in url:
            return _FakeResponse(
                200,
                {
                    "results": [
                        {"id": 157336, "media_type": "movie", "title": "Interstellar", "release_date": "2014-11-05", "vote_average": 8.4}
                    ]
                },
            )
        if "movie/157336" in url:
            return _FakeResponse(
                200,
                {
                    "id": 157336,
                    "title": "Interstellar",
                    "overview": "Earth's future...",
                    "release_date": "2014-11-05",
                    "runtime": 169,
                    "original_language": "en",
                    "vote_average": 8.4,
                    "genres": [{"name": "Sci-Fi"}],
                    "production_countries": [{"name": "United States"}],
                },
            )
        return _FakeResponse(404, {})

    repo = SqliteEntertainmentRepository(db_path=tmp_path / "autosync.db")
    tmdb = TmdbClient(repo, api_key="test-key", client_factory=lambda: _FakeClient(handler))
    svc = EntertainmentService(repo=repo, tmdb_client=tmdb)

    # Create unlinked movie with personal rating & completed status
    m = svc.create_media(MediaCreate(title="Interstellar 2014", add_to_watchlist=True, watchlist_status=WatchStatus.COMPLETED))
    svc.upsert_rating(m.id, RatingUpsertRequest(score=10, review="All-time fav"))

    bulk = svc.bulk_sync_tmdb(limit=10, only_unlinked=True)
    assert bulk["synced"] == 1
    assert bulk["unmatched"] == 0
    assert bulk["remaining"] == 0

    reloaded = svc.get_media_detail(m.id)
    assert reloaded.metadata_provider == "tmdb"
    assert reloaded.runtime_minutes == 169
    assert reloaded.personal_rating == 10
    assert reloaded.watch_status == WatchStatus.COMPLETED
    assert any(e.provider == "tmdb" and e.external_id == "157336" for e in reloaded.external_ids)


def test_link_media_to_tmdb_overrides_title_and_keeps_personal_state(tmp_path: Path):
    def handler(url: str, params: Dict[str, Any], headers: Dict[str, str]):
        if "movie/76600" in url:
            return _FakeResponse(
                200,
                {
                    "id": 76600,
                    "title": "Avatar: The Way of Water",
                    "overview": "Set more than a decade after the events of the first film...",
                    "release_date": "2022-12-14",
                    "runtime": 192,
                    "original_language": "en",
                    "vote_average": 7.6,
                    "genres": [{"name": "Sci-Fi"}, {"name": "Adventure"}],
                    "production_countries": [{"name": "United States"}],
                },
            )
        return _FakeResponse(404, {})

    repo = SqliteEntertainmentRepository(db_path=tmp_path / "link.db")
    tmdb = TmdbClient(repo, api_key="test-key", client_factory=lambda: _FakeClient(handler))
    svc = EntertainmentService(repo=repo, tmdb_client=tmdb)

    m = svc.create_media(MediaCreate(title="Avatar 2", add_to_watchlist=True, watchlist_status=WatchStatus.COMPLETED))
    svc.upsert_rating(m.id, RatingUpsertRequest(score=9))
    linked = svc.link_media_to_tmdb(m.id, "76600", ContentType.MOVIE, overwrite_manual=True)
    assert linked.title == "Avatar: The Way of Water"
    assert linked.runtime_minutes == 192
    assert linked.personal_rating == 9
    assert linked.watch_status == WatchStatus.COMPLETED
    assert any(e.provider == "tmdb" and e.external_id == "76600" for e in linked.external_ids)


def test_cover_storage_concurrent_writes_are_safe(tmp_path: Path):
    import concurrent.futures
    from automation_service.domain.entertainment_covers import CoverStorage

    tiny_png = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15c4\x00\x00\x00\nIDATx\x9cc`\x00\x00\x00"
        b"\x02\x00\x01H\xaf\xa4q\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    covers = CoverStorage(covers_dir=tmp_path / "covers")
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        results = list(ex.map(lambda _: covers.save_bytes(tiny_png, content_type="image/png", prefix="poster"), range(16)))
    assert len(set(results)) == 1
    assert list((tmp_path / "covers").glob("*.tmp")) == []


def test_custom_watch_status_crud_and_assignment(tmp_path: Path):
    from contracts.entertainment.models import CustomWatchStatusCreate, CustomWatchStatusUpdate

    svc = _make_svc(tmp_path)
    defaults = svc.list_watch_statuses()
    assert len(defaults) >= 6
    assert any(s.slug == "watching" and s.is_default for s in defaults)

    created = svc.create_watch_status(CustomWatchStatusCreate(label="Plan to Download", color_hex="#A78BFA"))
    assert created.slug == "plan_to_download"
    assert created.is_default is False

    updated = svc.update_watch_status(created.id, CustomWatchStatusUpdate(label="Queued Download", color_hex="#F472B6"))
    assert updated.label == "Queued Download"
    assert updated.color_hex == "#F472B6"

    m = svc.create_media(MediaCreate(title="Dune Part Three", add_to_watchlist=True, watchlist_status=created.slug))
    assert svc.get_media_detail(m.id).watch_status == created.slug
    assert svc.list_media(watch_status=created.slug).total == 1

    svc.delete_watch_status(created.id)
    assert all(s.id != created.id for s in svc.list_watch_statuses())


def test_auto_organize_collections_populates_real_collections(tmp_path: Path):
    svc = _make_svc(tmp_path)
    m1 = svc.create_media(
        MediaCreate(
            title="Interstellar",
            genres=["Sci-Fi", "Drama"],
            add_to_watchlist=True,
            watchlist_status="completed",
        )
    )
    svc.upsert_rating(m1.id, RatingUpsertRequest(score=10))
    svc.toggle_favorite(m1.id)

    m2 = svc.create_media(
        MediaCreate(
            title="Spirited Away",
            content_type=ContentType.ANIME,
            genres=["Animation", "Fantasy"],
        )
    )

    res = svc.auto_organize_collections()
    assert res["collections_updated"] >= 4
    assert res["links_added"] >= 4
    cols = {c.name: c for c in svc.list_collections()}
    assert "Sci-Fi & Mind-Bending" in cols
    assert "Top Rated (8+)" in cols
    assert "Favorites" in cols
    assert "Animation & Anime" in cols

    # Running a second time is idempotent
    res2 = svc.auto_organize_collections()
    assert res2["links_added"] == 0
    assert cols["Animation & Anime"].total_items == 1
    assert m2.id


def test_bulk_sync_tmdb_skips_cached_unmatched_titles(tmp_path: Path):
    calls: list[str] = []

    def handler(url: str, params: Dict[str, Any], headers: Dict[str, str]):
        q = str(params.get("query") or "")
        calls.append(q)
        if "Inception" in q:
            return _FakeResponse(
                200,
                {"results": [{"id": 27205, "media_type": "movie", "title": "Inception", "release_date": "2010-07-16"}]},
            )
        if "movie/27205" in url:
            return _FakeResponse(
                200,
                {"id": 27205, "title": "Inception", "release_date": "2010-07-16", "runtime": 148, "genres": [{"name": "Sci-Fi"}]},
            )
        return _FakeResponse(200, {"results": []})

    repo = SqliteEntertainmentRepository(db_path=tmp_path / "skip_unmatched.db")
    tmdb = TmdbClient(repo, api_key="test-key", client_factory=lambda: _FakeClient(handler))
    svc = EntertainmentService(repo=repo, tmdb_client=tmdb)

    # First created is Inception; second (newer created_at DESC) is an unmatchable title.
    svc.create_media(MediaCreate(title="Inception"))
    svc.create_media(MediaCreate(title="Sonic 4 (19 March, 2027)"))

    # Batch 1 processes Sonic 4 (unmatched -> cached and skipped on next batch).
    r1 = svc.bulk_sync_tmdb(limit=1, only_unlinked=True)
    assert r1["unmatched"] == 1
    assert r1["synced"] == 0

    # Batch 2 advances to Inception instead of repeating Sonic 4 forever.
    r2 = svc.bulk_sync_tmdb(limit=1, only_unlinked=True)
    assert r2["synced"] == 1
    assert r2["unmatched"] == 0
    assert r2["remaining"] == 0


def test_tmdb_unreachable_stops_bulk_sync_early_without_caching_unmatched(tmp_path: Path):
    from automation_service.integrations.tmdb import TmdbUnreachableError

    def failing_handler(url: str, params: Dict[str, Any], headers: Dict[str, str]):
        raise httpx.ReadTimeout("timed out")

    repo = SqliteEntertainmentRepository(db_path=tmp_path / "offline.db")
    tmdb = TmdbClient(repo, api_key="test-key", client_factory=lambda: _FakeClient(failing_handler))
    svc = EntertainmentService(repo=repo, tmdb_client=tmdb)

    # Interactive search raises TmdbUnreachableError clearly
    with pytest.raises(TmdbUnreachableError):
        tmdb.search("Dune")

    m1 = svc.create_media(MediaCreate(title="Dune"))
    m2 = svc.create_media(MediaCreate(title="Interstellar"))
    m3 = svc.create_media(MediaCreate(title="Arrival"))

    res = svc.bulk_sync_tmdb(limit=10, only_unlinked=True)
    assert res["stopped_early"] is True
    assert res["processed"] == 2
    assert res["errors"] == 2
    assert res["unmatched"] == 0
    assert res["remaining"] == 1
    assert "unreachable" in res["message"].lower() or "timed out" in res["message"].lower()
    # Must NOT poison tmdb_unmatched cache on network failures
    for mid in (m1.id, m2.id, m3.id):
        assert repo.get_cache(f"tmdb_unmatched:{mid}") is None



