# CLIPFORGE AI — Feature Status

Last updated: 2026-11-25

## Summary

| Milestone | Status | Notes |
|-----------|--------|-------|
| M0 Local foundation | IMPLEMENTED | tests green |
| M1 Crimson Studio UI | IMPLEMENTED | source |
| M2 Projects & library | IMPLEMENTED | tests green |
| M3 Ingest | IMPLEMENTED | + media_chunks persistence fix |
| M4 Transcription | IMPLEMENTED | faster-whisper, word timestamps |
| M5 AI clip discovery | IMPLEMENTED | rule-based, profile weights |
| M6 Clip review | IMPLEMENTED | API + Clips page |
| M7 Export | IMPLEMENTED | 16:9, 9:16, 1:1, 4:5 |
| M8 Subtitles | IMPLEMENTED | SRT/VTT, editor, style, burn-in |
| M9 Production | PARTIAL | packaging TBD |

## M8 notes

- Migration `0007_subtitles.sql`: caption_entries + track language/status/title
- Generation from transcript segments (does not mutate transcripts)
- Caption CRUD API + style persistence
- FFmpeg burn-in with force_style and safe-area margins for vertical aspects
- Captions page: track list, edit, style, SRT/VTT download

## M9 (in progress)

- Import button with native file picker (desktop) + path entry
- YouTube link import via yt-dlp (rights confirmation required)
- One-click pipeline: ingest -> transcribe -> clip discovery
- Backend process now stops when the app closes
- Accounts: YouTube (OAuth, own Google keys) and Instagram (Reels, token paste)
- Calendar: schedule or post-now; runs while the app is open; retry/cancel
- Fast YouTube clipping: reads captions (no video download), downloads only the sections you export
- Clip finder rewritten to handle very long transcripts quickly
- YouTube scheduling can run with the PC off (upload now, YouTube publishes at the set time)
