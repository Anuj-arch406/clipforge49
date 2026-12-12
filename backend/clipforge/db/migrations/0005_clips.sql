-- M5/M6: clip candidates

CREATE TABLE IF NOT EXISTS clip_candidates (
    id                  TEXT PRIMARY KEY,
    source_video_id     TEXT NOT NULL REFERENCES source_videos(id) ON DELETE CASCADE,
    project_id          TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    start_ms            INTEGER NOT NULL,
    end_ms              INTEGER NOT NULL,
    score               REAL NOT NULL DEFAULT 0.0,
    rank                INTEGER,
    title               TEXT,
    explanation         TEXT,
    signals_json        TEXT NOT NULL DEFAULT '{}',
    status              TEXT NOT NULL DEFAULT 'proposed'
                        CHECK (status IN (
                            'proposed', 'accepted', 'rejected', 'favourite', 'exported'
                        )),
    profile_id          TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_clip_candidates_source ON clip_candidates (source_video_id, rank);
CREATE INDEX IF NOT EXISTS idx_clip_candidates_project ON clip_candidates (project_id, status);

CREATE TABLE IF NOT EXISTS clip_edits (
    id                  TEXT PRIMARY KEY,
    candidate_id        TEXT NOT NULL REFERENCES clip_candidates(id) ON DELETE CASCADE,
    start_ms            INTEGER NOT NULL,
    end_ms              INTEGER NOT NULL,
    crop_json           TEXT NOT NULL DEFAULT '{}',
    aspect_ratio        TEXT NOT NULL DEFAULT '16:9',
    notes               TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_clip_edits_candidate ON clip_edits (candidate_id);
