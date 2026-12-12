-- M9: connected social accounts and scheduled posts

CREATE TABLE IF NOT EXISTS social_accounts (
    id              TEXT PRIMARY KEY,
    platform        TEXT NOT NULL CHECK (platform IN ('youtube', 'instagram')),
    display_name    TEXT NOT NULL,
    external_id     TEXT,
    token_json      TEXT NOT NULL,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS scheduled_posts (
    id              TEXT PRIMARY KEY,
    export_id       TEXT NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
    account_id      TEXT NOT NULL REFERENCES social_accounts(id) ON DELETE CASCADE,
    platform        TEXT NOT NULL,
    title           TEXT NOT NULL,
    description     TEXT NOT NULL DEFAULT '',
    privacy         TEXT NOT NULL DEFAULT 'public',
    scheduled_at    TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'publishing', 'published', 'failed', 'cancelled')),
    result_url      TEXT,
    last_error      TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_posts_due ON scheduled_posts (status, scheduled_at);
