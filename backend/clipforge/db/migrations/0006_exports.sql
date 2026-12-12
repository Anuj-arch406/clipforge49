-- M7: exports and subtitle tracks

CREATE TABLE IF NOT EXISTS exports (
    id                  TEXT PRIMARY KEY,
    candidate_id        TEXT REFERENCES clip_candidates(id) ON DELETE SET NULL,
    source_video_id     TEXT NOT NULL REFERENCES source_videos(id) ON DELETE CASCADE,
    project_id          TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    output_path         TEXT,
    aspect_ratio        TEXT NOT NULL DEFAULT '16:9',
    start_ms            INTEGER NOT NULL,
    end_ms              INTEGER NOT NULL,
    width               INTEGER,
    height              INTEGER,
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN (
                            'pending', 'rendering', 'done', 'failed', 'cancelled'
                        )),
    burn_subtitles      INTEGER NOT NULL DEFAULT 0,
    last_error          TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    finished_at         TEXT
);

CREATE INDEX IF NOT EXISTS idx_exports_project ON exports (project_id, status);

CREATE TABLE IF NOT EXISTS subtitle_tracks (
    id                  TEXT PRIMARY KEY,
    source_video_id     TEXT NOT NULL REFERENCES source_videos(id) ON DELETE CASCADE,
    candidate_id        TEXT REFERENCES clip_candidates(id) ON DELETE CASCADE,
    format              TEXT NOT NULL DEFAULT 'srt',
    path                TEXT,
    style_json          TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);
