-- M4: transcripts and word-level timestamps

CREATE TABLE IF NOT EXISTS transcripts (
    id                  TEXT PRIMARY KEY,
    source_video_id     TEXT NOT NULL REFERENCES source_videos(id) ON DELETE CASCADE,
    language            TEXT,
    language_prob       REAL,
    model               TEXT NOT NULL DEFAULT 'base',
    status              TEXT NOT NULL DEFAULT 'pending'
                        CHECK (status IN (
                            'pending', 'running', 'done', 'failed', 'partial'
                        )),
    full_text           TEXT,
    duration_ms         INTEGER,
    word_count          INTEGER NOT NULL DEFAULT 0,
    last_error          TEXT,
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    UNIQUE (source_video_id)
);

CREATE INDEX IF NOT EXISTS idx_transcripts_source ON transcripts (source_video_id);

CREATE TABLE IF NOT EXISTS transcript_segments (
    id              TEXT PRIMARY KEY,
    transcript_id   TEXT NOT NULL REFERENCES transcripts(id) ON DELETE CASCADE,
    idx             INTEGER NOT NULL,
    start_ms        INTEGER NOT NULL,
    end_ms          INTEGER NOT NULL,
    text            TEXT NOT NULL,
    avg_logprob     REAL,
    no_speech_prob  REAL,
    UNIQUE (transcript_id, idx)
);

CREATE INDEX IF NOT EXISTS idx_transcript_segments_tid ON transcript_segments (transcript_id, idx);

CREATE TABLE IF NOT EXISTS transcript_words (
    id              TEXT PRIMARY KEY,
    transcript_id   TEXT NOT NULL REFERENCES transcripts(id) ON DELETE CASCADE,
    segment_id      TEXT REFERENCES transcript_segments(id) ON DELETE CASCADE,
    idx             INTEGER NOT NULL,
    start_ms        INTEGER NOT NULL,
    end_ms          INTEGER NOT NULL,
    word            TEXT NOT NULL,
    probability     REAL,
    UNIQUE (transcript_id, idx)
);

CREATE INDEX IF NOT EXISTS idx_transcript_words_tid ON transcript_words (transcript_id, idx);
CREATE INDEX IF NOT EXISTS idx_transcript_words_time ON transcript_words (transcript_id, start_ms, end_ms);
