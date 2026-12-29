-- Personal Entertainment Library & Watchlist Management System
-- PostgreSQL Reference DDL Migration (matches unified SQLite schema in data/ai_workforce.db)
-- Non-destructive: uses CREATE TABLE IF NOT EXISTS / CREATE INDEX IF NOT EXISTS.

CREATE TABLE IF NOT EXISTS entertainment_taxonomies (
    id TEXT PRIMARY KEY,
    category TEXT NOT NULL CHECK (category IN ('industry','language','country','genre')),
    name TEXT NOT NULL,
    slug TEXT NOT NULL,
    is_custom BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (category, slug)
);

CREATE TABLE IF NOT EXISTS entertainment_media (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    title TEXT NOT NULL,
    original_title TEXT,
    content_type TEXT NOT NULL DEFAULT 'movie',
    overview TEXT NOT NULL DEFAULT '',
    poster_url TEXT,
    backdrop_url TEXT,
    release_date TEXT,
    release_year INTEGER,
    runtime_minutes INTEGER,
    original_language TEXT,
    content_rating TEXT,
    director TEXT,
    production_companies_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    cast_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    crew_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    manually_edited_fields_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    metadata_provider TEXT NOT NULL DEFAULT 'manual',
    metadata_synced_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_ent_media_user_type ON entertainment_media(user_id, content_type);
CREATE INDEX IF NOT EXISTS idx_ent_media_user_year ON entertainment_media(user_id, release_year);
CREATE INDEX IF NOT EXISTS idx_ent_media_user_title ON entertainment_media(user_id, title);

CREATE TABLE IF NOT EXISTS entertainment_media_external_ids (
    id TEXT PRIMARY KEY,
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    provider TEXT NOT NULL,
    external_id TEXT NOT NULL,
    external_rating DOUBLE PRECISION,
    external_vote_count INTEGER,
    external_url TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (provider, external_id)
);

CREATE TABLE IF NOT EXISTS entertainment_media_genres (
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    taxonomy_id TEXT NOT NULL REFERENCES entertainment_taxonomies(id) ON DELETE CASCADE,
    PRIMARY KEY (media_id, taxonomy_id)
);

CREATE TABLE IF NOT EXISTS entertainment_media_industries (
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    taxonomy_id TEXT NOT NULL REFERENCES entertainment_taxonomies(id) ON DELETE CASCADE,
    PRIMARY KEY (media_id, taxonomy_id)
);

CREATE TABLE IF NOT EXISTS entertainment_media_languages (
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    taxonomy_id TEXT NOT NULL REFERENCES entertainment_taxonomies(id) ON DELETE CASCADE,
    PRIMARY KEY (media_id, taxonomy_id)
);

CREATE TABLE IF NOT EXISTS entertainment_media_countries (
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    taxonomy_id TEXT NOT NULL REFERENCES entertainment_taxonomies(id) ON DELETE CASCADE,
    PRIMARY KEY (media_id, taxonomy_id)
);

CREATE TABLE IF NOT EXISTS entertainment_universes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    cover_url TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, name)
);

CREATE TABLE IF NOT EXISTS entertainment_franchises (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    universe_id TEXT REFERENCES entertainment_universes(id) ON DELETE SET NULL,
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    cover_url TEXT,
    notes TEXT NOT NULL DEFAULT '',
    default_order_mode TEXT NOT NULL DEFAULT 'release',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, name)
);

CREATE TABLE IF NOT EXISTS entertainment_franchise_members (
    franchise_id TEXT NOT NULL REFERENCES entertainment_franchises(id) ON DELETE CASCADE,
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    role_label TEXT NOT NULL DEFAULT '',
    manual_order INTEGER NOT NULL DEFAULT 0,
    chronological_order INTEGER,
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (franchise_id, media_id)
);

CREATE TABLE IF NOT EXISTS entertainment_media_relationships (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    source_media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    target_media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    relationship_type TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (source_media_id, target_media_id, relationship_type)
);

CREATE TABLE IF NOT EXISTS entertainment_seasons (
    id TEXT PRIMARY KEY,
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    season_number INTEGER NOT NULL,
    name TEXT NOT NULL,
    overview TEXT NOT NULL DEFAULT '',
    poster_url TEXT,
    release_date TEXT,
    episode_count INTEGER,
    status TEXT NOT NULL DEFAULT 'unknown',
    manual_order INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (media_id, season_number)
);

CREATE TABLE IF NOT EXISTS entertainment_season_parts (
    id TEXT PRIMARY KEY,
    season_id TEXT NOT NULL REFERENCES entertainment_seasons(id) ON DELETE CASCADE,
    part_number INTEGER NOT NULL,
    name TEXT NOT NULL,
    overview TEXT NOT NULL DEFAULT '',
    release_date TEXT,
    episode_count INTEGER,
    manual_order INTEGER NOT NULL DEFAULT 0,
    UNIQUE (season_id, part_number)
);

CREATE TABLE IF NOT EXISTS entertainment_episodes (
    id TEXT PRIMARY KEY,
    season_id TEXT NOT NULL REFERENCES entertainment_seasons(id) ON DELETE CASCADE,
    part_id TEXT REFERENCES entertainment_season_parts(id) ON DELETE SET NULL,
    episode_number INTEGER NOT NULL,
    name TEXT NOT NULL,
    overview TEXT NOT NULL DEFAULT '',
    air_date TEXT,
    runtime_minutes INTEGER,
    still_url TEXT,
    watched BOOLEAN NOT NULL DEFAULT FALSE,
    watched_at TIMESTAMPTZ,
    rewatch_count INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT '',
    UNIQUE (season_id, episode_number)
);
CREATE INDEX IF NOT EXISTS idx_ent_ep_season ON entertainment_episodes(season_id, watched);

CREATE TABLE IF NOT EXISTS entertainment_watchlist (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    status TEXT NOT NULL DEFAULT 'want_to_watch',
    priority TEXT NOT NULL DEFAULT 'medium',
    notes TEXT NOT NULL DEFAULT '',
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    rewatch_count INTEGER NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, media_id)
);
CREATE INDEX IF NOT EXISTS idx_ent_watchlist_user_status ON entertainment_watchlist(user_id, status);

CREATE TABLE IF NOT EXISTS entertainment_watch_history (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    episode_id TEXT REFERENCES entertainment_episodes(id) ON DELETE SET NULL,
    watched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    completion_status TEXT NOT NULL DEFAULT 'completed',
    rewatch_number INTEGER NOT NULL DEFAULT 0,
    notes TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ent_history_user_ts ON entertainment_watch_history(user_id, watched_at DESC);

CREATE TABLE IF NOT EXISTS entertainment_watch_sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    episode_id TEXT REFERENCES entertainment_episodes(id) ON DELETE SET NULL,
    session_date TEXT NOT NULL,
    started_at TIMESTAMPTZ,
    ended_at TIMESTAMPTZ,
    duration_minutes INTEGER,
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS entertainment_ratings (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    score INTEGER NOT NULL CHECK (score BETWEEN 1 AND 10),
    review TEXT NOT NULL DEFAULT '',
    rated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, media_id)
);

CREATE TABLE IF NOT EXISTS entertainment_favorites (
    user_id TEXT NOT NULL DEFAULT 'default',
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, media_id)
);

CREATE TABLE IF NOT EXISTS entertainment_notes (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    entity_type TEXT NOT NULL CHECK (entity_type IN ('media','franchise','collection','episode')),
    entity_id TEXT NOT NULL,
    content TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_ent_notes_entity ON entertainment_notes(user_id, entity_type, entity_id);

CREATE TABLE IF NOT EXISTS entertainment_collections (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    cover_url TEXT,
    is_private BOOLEAN NOT NULL DEFAULT TRUE,
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, name)
);

CREATE TABLE IF NOT EXISTS entertainment_collection_items (
    collection_id TEXT NOT NULL REFERENCES entertainment_collections(id) ON DELETE CASCADE,
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    manual_order INTEGER NOT NULL DEFAULT 0,
    added_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (collection_id, media_id)
);

CREATE TABLE IF NOT EXISTS entertainment_custom_orders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    name TEXT NOT NULL,
    scope_type TEXT NOT NULL DEFAULT 'global',
    scope_id TEXT,
    description TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS entertainment_order_items (
    order_id TEXT NOT NULL REFERENCES entertainment_custom_orders(id) ON DELETE CASCADE,
    media_id TEXT NOT NULL REFERENCES entertainment_media(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (order_id, media_id)
);

CREATE TABLE IF NOT EXISTS entertainment_reminders (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    media_id TEXT REFERENCES entertainment_media(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    remind_at TEXT NOT NULL,
    release_date TEXT,
    notes TEXT NOT NULL DEFAULT '',
    completed BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS entertainment_tmdb_cache (
    cache_key TEXT PRIMARY KEY,
    payload_json JSONB NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    expires_at TIMESTAMPTZ NOT NULL
);
