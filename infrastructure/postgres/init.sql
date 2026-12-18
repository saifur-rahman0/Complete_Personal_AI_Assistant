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
