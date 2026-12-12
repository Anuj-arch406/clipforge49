-- M0 schema: migrations tracker, settings, jobs, job_stages, job_events

PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS schema_migrations (
    version     INTEGER PRIMARY KEY,
    applied_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key         TEXT PRIMARY KEY,
    value_json  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS jobs (
    id                  TEXT PRIMARY KEY,
    project_id          TEXT,
    kind                TEXT NOT NULL,
    status              TEXT NOT NULL CHECK (status IN (
                            'queued', 'running', 'paused',
                            'succeeded', 'failed', 'cancelled'
                        )),
    priority            INTEGER NOT NULL DEFAULT 0,
    attempts            INTEGER NOT NULL DEFAULT 0,
    max_attempts        INTEGER NOT NULL DEFAULT 3,
    run_after           TEXT NOT NULL,
    lease_owner         TEXT,
    lease_expires_at    TEXT,
    last_error          TEXT,
    params_json         TEXT NOT NULL DEFAULT '{}',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    finished_at         TEXT
);

CREATE INDEX IF NOT EXISTS idx_jobs_status_priority
    ON jobs (status, priority DESC, created_at);

CREATE INDEX IF NOT EXISTS idx_jobs_lease
    ON jobs (status, lease_expires_at);

CREATE TABLE IF NOT EXISTS job_stages (
    id              TEXT PRIMARY KEY,
    job_id          TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    stage           TEXT NOT NULL,
    ordinal         INTEGER NOT NULL,
    status          TEXT NOT NULL CHECK (status IN (
                        'pending', 'running', 'done', 'failed', 'skipped'
                    )),
    progress        REAL NOT NULL DEFAULT 0.0,
    units_done      INTEGER NOT NULL DEFAULT 0,
    units_total     INTEGER NOT NULL DEFAULT 0,
    attempts        INTEGER NOT NULL DEFAULT 0,
    checkpoint_json TEXT NOT NULL DEFAULT '{}',
    error           TEXT,
    started_at      TEXT,
    finished_at     TEXT,
    UNIQUE (job_id, ordinal)
);

CREATE INDEX IF NOT EXISTS idx_job_stages_job
    ON job_stages (job_id, ordinal);

CREATE TABLE IF NOT EXISTS job_events (
    id          TEXT PRIMARY KEY,
    job_id      TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    ts          TEXT NOT NULL,
    level       TEXT NOT NULL CHECK (level IN ('debug', 'info', 'warn', 'error')),
    message     TEXT NOT NULL,
    data_json   TEXT NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_job_events_job
    ON job_events (job_id, ts);
