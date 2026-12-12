-- M9: sources that live on YouTube (analysed from captions, sections downloaded on export)

CREATE TABLE IF NOT EXISTS remote_sources (
    source_video_id TEXT PRIMARY KEY REFERENCES source_videos(id) ON DELETE CASCADE,
    url             TEXT NOT NULL,
    video_id        TEXT NOT NULL,
    title           TEXT,
    duration_ms     INTEGER,
    caption_lang    TEXT,
    created_at      TEXT NOT NULL
);
