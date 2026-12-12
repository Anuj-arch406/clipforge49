-- M3: source videos and media chunks

CREATE TABLE IF NOT EXISTS source_videos (
    id                  TEXT PRIMARY KEY,
    project_id          TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    path                TEXT NOT NULL,
    size_bytes          INTEGER NOT NULL,
    mtime_ns            INTEGER,
    fingerprint         TEXT,
    duration_ms         INTEGER,
    width               INTEGER,
    height              INTEGER,
    fps                 REAL,
    video_codec         TEXT,
    audio_streams_json  TEXT NOT NULL DEFAULT '[]',
    proxy_path          TEXT,
    rights_confirmed_at TEXT,
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN (
                            'pending', 'probing', 'ready', 'processing',
                            'failed', 'missing'
                        )),
    last_error          TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_source_videos_project
    ON source_videos (project_id, created_at);

CREATE TABLE IF NOT EXISTS media_chunks (
    id              TEXT PRIMARY KEY,
    source_video_id TEXT NOT NULL REFERENCES source_videos(id) ON DELETE CASCADE,
    idx             INTEGER NOT NULL,
    start_ms        INTEGER NOT NULL,
    end_ms          INTEGER NOT NULL,
    audio_path      TEXT,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'done', 'failed')),
    UNIQUE (source_video_id, idx)
);

CREATE INDEX IF NOT EXISTS idx_media_chunks_source
    ON media_chunks (source_video_id, idx);
