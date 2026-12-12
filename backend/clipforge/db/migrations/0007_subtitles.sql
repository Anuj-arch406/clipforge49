-- M8: subtitle tracks and editable caption entries
-- Extends the skeleton subtitle_tracks table from 0006.

-- New columns on subtitle_tracks (SQLite ADD COLUMN is idempotent only if not present;
-- migrate runner applies each version once, so these are safe).
ALTER TABLE subtitle_tracks ADD COLUMN language TEXT;
ALTER TABLE subtitle_tracks ADD COLUMN status TEXT NOT NULL DEFAULT 'ready';
ALTER TABLE subtitle_tracks ADD COLUMN title TEXT;

CREATE TABLE IF NOT EXISTS caption_entries (
    id                  TEXT PRIMARY KEY,
    track_id            TEXT NOT NULL REFERENCES subtitle_tracks(id) ON DELETE CASCADE,
    idx                 INTEGER NOT NULL,
    start_ms            INTEGER NOT NULL,
    end_ms              INTEGER NOT NULL,
    text                TEXT NOT NULL DEFAULT '',
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    UNIQUE (track_id, idx),
    CHECK (end_ms > start_ms),
    CHECK (start_ms >= 0)
);

CREATE INDEX IF NOT EXISTS idx_caption_entries_track
    ON caption_entries (track_id, idx);

CREATE INDEX IF NOT EXISTS idx_caption_entries_time
    ON caption_entries (track_id, start_ms, end_ms);

CREATE INDEX IF NOT EXISTS idx_subtitle_tracks_source
    ON subtitle_tracks (source_video_id);
