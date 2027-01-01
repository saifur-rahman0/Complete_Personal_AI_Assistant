-- Enable pgvector extension for semantic memory and file embeddings
CREATE EXTENSION IF NOT EXISTS vector;

-- ============================================================
-- 1. Gateway Service Tables (gateway owns these)
-- ============================================================
CREATE TABLE IF NOT EXISTS chat_messages (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    device TEXT NOT NULL DEFAULT 'unknown',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_chat_messages_created_at ON chat_messages (created_at DESC);

CREATE TABLE IF NOT EXISTS audit_logs (
    id BIGSERIAL PRIMARY KEY,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    correlation_id TEXT NOT NULL,
    method TEXT NOT NULL,
    path TEXT NOT NULL,
    status_code INTEGER NOT NULL,
    client_ip TEXT NOT NULL DEFAULT 'unknown',
    duration_ms DOUBLE PRECISION NOT NULL DEFAULT 0.0
);
CREATE INDEX IF NOT EXISTS idx_audit_logs_timestamp ON audit_logs (timestamp DESC);

CREATE TABLE IF NOT EXISTS sync_events (
    seq BIGINT PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    source_device TEXT NOT NULL,
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    timestamp TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- 2. Task Service Tables (task-service owns these)
-- ============================================================
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    status TEXT NOT NULL DEFAULT 'pending',
    priority TEXT NOT NULL DEFAULT 'normal',
    target_device TEXT NOT NULL DEFAULT 'windows',
    payload JSONB NOT NULL DEFAULT '{}'::jsonb,
    result_summary TEXT,
    result_data JSONB,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_tasks_status_created ON tasks (status, created_at DESC);

CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    action_type TEXT NOT NULL,
    description TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL DEFAULT 'pending',
    approved_by TEXT,
    rejection_reason TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    resolved_at TIMESTAMPTZ
);
CREATE INDEX IF NOT EXISTS idx_approvals_status ON approvals (status, created_at DESC);

CREATE TABLE IF NOT EXISTS devices (
    device_id TEXT PRIMARY KEY,
    device_name TEXT NOT NULL,
    device_type TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'paired',
    capabilities JSONB NOT NULL DEFAULT '[]'::jsonb,
    last_seen TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    paired_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- 3. Automation Service Tables (automation-service owns these)
-- ============================================================
CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    description TEXT,
    trigger_at TIMESTAMPTZ NOT NULL,
    cron_expression TEXT,
    target_device TEXT NOT NULL DEFAULT 'any',
    status TEXT NOT NULL DEFAULT 'pending',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_reminders_status_trigger ON reminders (status, trigger_at ASC);

CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY,
    content TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT 'fact',
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding vector,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_memories_category_created ON memories (category, created_at DESC);

CREATE TABLE IF NOT EXISTS file_embeddings (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL DEFAULT 'windows',
    file_path TEXT NOT NULL,
    file_name TEXT NOT NULL,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    chunk_text TEXT NOT NULL,
    storage_key TEXT,
    size_bytes BIGINT NOT NULL DEFAULT 0,
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    embedding vector,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (device_id, file_path, chunk_index)
);
CREATE INDEX IF NOT EXISTS idx_file_embeddings_path ON file_embeddings (file_path);

-- Normalized Cold File Indexer Tables (PostgreSQL + pgvector mirror)
CREATE TABLE IF NOT EXISTS indexed_files (
    id TEXT PRIMARY KEY,
    device_id TEXT NOT NULL DEFAULT 'windows',
    file_name TEXT NOT NULL,
    file_path TEXT NOT NULL,
    parent_dir TEXT NOT NULL,
    drive_letter TEXT NOT NULL DEFAULT '',
    file_type TEXT NOT NULL DEFAULT '',
    media_kind TEXT NOT NULL DEFAULT 'other',
    size_bytes BIGINT NOT NULL DEFAULT 0,
    ctime_utc TIMESTAMPTZ,
    mtime_utc TIMESTAMPTZ,
    mtime_ns BIGINT NOT NULL DEFAULT 0,
    file_hash TEXT NOT NULL DEFAULT '',
    normalized_tokens TEXT NOT NULL DEFAULT '',
    index_status TEXT NOT NULL DEFAULT 'indexed',
    last_indexed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (device_id, file_path)
);
CREATE INDEX IF NOT EXISTS idx_indexed_files_parent ON indexed_files (parent_dir);
CREATE INDEX IF NOT EXISTS idx_indexed_files_mtime ON indexed_files (mtime_utc DESC);
CREATE INDEX IF NOT EXISTS idx_indexed_files_kind_type ON indexed_files (media_kind, file_type);

CREATE TABLE IF NOT EXISTS file_chunks (
    id TEXT PRIMARY KEY,
    file_id TEXT NOT NULL REFERENCES indexed_files(id) ON DELETE CASCADE,
    chunk_index INTEGER NOT NULL DEFAULT 0,
    chunk_text TEXT NOT NULL,
    embedding vector(768),
    embedding_provider TEXT NOT NULL DEFAULT 'gemini',
    embedding_status TEXT NOT NULL DEFAULT 'pending_cloud',
    UNIQUE (file_id, chunk_index)
);
CREATE INDEX IF NOT EXISTS idx_file_chunks_pending ON file_chunks (embedding_status);

-- Timeline, Job Application Pipeline & Calendar Sync (PostgreSQL mirror)
CREATE TABLE IF NOT EXISTS phase_templates (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    kind TEXT NOT NULL,
    slug TEXT NOT NULL,
    label TEXT NOT NULL,
    color_hex TEXT NOT NULL DEFAULT '#2DD4BF',
    sort_order INTEGER NOT NULL DEFAULT 0,
    is_terminal BOOLEAN NOT NULL DEFAULT FALSE,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    UNIQUE (user_id, kind, slug)
);

CREATE TABLE IF NOT EXISTS tracked_items (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    kind TEXT NOT NULL DEFAULT 'job_application',
    title TEXT NOT NULL,
    organization TEXT NOT NULL DEFAULT '',
    url TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    overall_status TEXT NOT NULL DEFAULT 'active',
    priority TEXT NOT NULL DEFAULT 'normal',
    start_date TEXT,
    end_date TEXT,
    note_id TEXT,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_tracked_items_user_kind ON tracked_items (user_id, kind, overall_status);

CREATE TABLE IF NOT EXISTS item_phases (
    id TEXT PRIMARY KEY,
    item_id TEXT NOT NULL REFERENCES tracked_items(id) ON DELETE CASCADE,
    phase_type TEXT NOT NULL,
    title TEXT NOT NULL DEFAULT '',
    start_at TIMESTAMPTZ NOT NULL,
    end_at TIMESTAMPTZ,
    all_day BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'active',
    sort_order INTEGER NOT NULL DEFAULT 0,
    outcome_note TEXT NOT NULL DEFAULT '',
    location_or_link TEXT NOT NULL DEFAULT '',
    calendar_event_id TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_item_phases_item ON item_phases (item_id, sort_order, start_at);
CREATE INDEX IF NOT EXISTS idx_item_phases_range ON item_phases (start_at, end_at);

CREATE TABLE IF NOT EXISTS calendar_links (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    local_type TEXT NOT NULL,
    local_id TEXT NOT NULL,
    provider TEXT NOT NULL DEFAULT 'google',
    external_calendar_id TEXT NOT NULL,
    external_event_id TEXT NOT NULL,
    etag TEXT,
    sync_direction TEXT NOT NULL DEFAULT 'two_way',
    last_synced_at TIMESTAMPTZ,
    sync_state TEXT NOT NULL DEFAULT 'synced',
    UNIQUE (user_id, provider, local_type, local_id)
);

CREATE TABLE IF NOT EXISTS google_calendar_events (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL DEFAULT 'default',
    calendar_id TEXT NOT NULL,
    external_event_id TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    location TEXT NOT NULL DEFAULT '',
    start_at TIMESTAMPTZ NOT NULL,
    end_at TIMESTAMPTZ,
    all_day BOOLEAN NOT NULL DEFAULT FALSE,
    status TEXT NOT NULL DEFAULT 'confirmed',
    etag TEXT,
    html_link TEXT,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, calendar_id, external_event_id)
);
CREATE INDEX IF NOT EXISTS idx_google_events_range ON google_calendar_events (user_id, start_at, end_at);

CREATE TABLE IF NOT EXISTS calendar_sync_state (
    user_id TEXT NOT NULL DEFAULT 'default',
    provider TEXT NOT NULL DEFAULT 'google',
    calendar_id TEXT NOT NULL DEFAULT '',
    sync_token TEXT,
    last_sync_at TIMESTAMPTZ,
    last_error TEXT,
    ics_token_hash TEXT,
    PRIMARY KEY (user_id, provider)
);
