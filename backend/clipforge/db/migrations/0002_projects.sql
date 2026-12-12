-- M2: content profiles + projects

CREATE TABLE IF NOT EXISTS content_profiles (
    id                  TEXT PRIMARY KEY,
    name                TEXT NOT NULL,
    builtin             INTEGER NOT NULL DEFAULT 0,
    weights_json        TEXT NOT NULL DEFAULT '{}',
    clip_length_min_ms  INTEGER NOT NULL DEFAULT 15000,
    clip_length_max_ms  INTEGER NOT NULL DEFAULT 60000,
    signals_json        TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id              TEXT PRIMARY KEY,
    title           TEXT NOT NULL,
    profile_id      TEXT REFERENCES content_profiles(id),
    status          TEXT NOT NULL DEFAULT 'active'
                    CHECK (status IN ('active', 'archived', 'deleted')),
    settings_json   TEXT NOT NULL DEFAULT '{}',
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_projects_status
    ON projects (status, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_projects_profile
    ON projects (profile_id);
