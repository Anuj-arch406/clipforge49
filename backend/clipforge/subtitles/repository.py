"""Subtitle track and caption entry persistence (M8)."""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Sequence

from clipforge.media.subtitles import (
    Caption,
    captions_from_segments,
    merge_style,
    resolve_overlaps,
)


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class SubtitleTrack:
    id: str
    source_video_id: str
    candidate_id: str | None
    format: str
    path: str | None
    style_json: str
    language: str | None
    status: str
    title: str | None
    created_at: str
    updated_at: str


@dataclass
class CaptionEntry:
    id: str
    track_id: str
    idx: int
    start_ms: int
    end_ms: int
    text: str
    created_at: str
    updated_at: str


class SubtitleRepository:
    def __init__(self, conn):
        self.conn = conn

    def list_tracks(self, source_video_id: str) -> list[SubtitleTrack]:
        rows = self.conn.execute(
            """SELECT * FROM subtitle_tracks WHERE source_video_id=?
               ORDER BY created_at DESC""",
            (source_video_id,),
        ).fetchall()
        return [self._track(r) for r in rows]

    def get_track(self, track_id: str) -> SubtitleTrack | None:
        row = self.conn.execute(
            "SELECT * FROM subtitle_tracks WHERE id=?", (track_id,)
        ).fetchone()
        return self._track(row) if row else None

    def create_track(
        self,
        *,
        source_video_id: str,
        language: str | None = None,
        fmt: str = "srt",
        style: dict | None = None,
        candidate_id: str | None = None,
        title: str | None = None,
        path: str | None = None,
    ) -> SubtitleTrack:
        tid = str(uuid.uuid4())
        now = _now()
        style_json = json.dumps(merge_style(style))
        self.conn.execute(
            """INSERT INTO subtitle_tracks
               (id, source_video_id, candidate_id, format, path, style_json,
                language, status, title, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                tid,
                source_video_id,
                candidate_id,
                fmt if fmt in ("srt", "vtt") else "srt",
                path,
                style_json,
                language,
                "ready",
                title,
                now,
                now,
            ),
        )
        self.conn.commit()
        track = self.get_track(tid)
        assert track is not None
        return track

    def update_track_style(self, track_id: str, style: dict) -> SubtitleTrack | None:
        track = self.get_track(track_id)
        if not track:
            return None
        merged = merge_style({**json.loads(track.style_json or "{}"), **style})
        now = _now()
        self.conn.execute(
            "UPDATE subtitle_tracks SET style_json=?, updated_at=? WHERE id=?",
            (json.dumps(merged), now, track_id),
        )
        self.conn.commit()
        return self.get_track(track_id)

    def update_track_meta(
        self,
        track_id: str,
        *,
        language: str | None = None,
        title: str | None = None,
        path: str | None = None,
        status: str | None = None,
        fmt: str | None = None,
    ) -> SubtitleTrack | None:
        track = self.get_track(track_id)
        if not track:
            return None
        updates: list[str] = []
        params: list[Any] = []
        if language is not None:
            updates.append("language=?")
            params.append(language)
        if title is not None:
            updates.append("title=?")
            params.append(title)
        if path is not None:
            updates.append("path=?")
            params.append(path)
        if status is not None:
            updates.append("status=?")
            params.append(status)
        if fmt is not None and fmt in ("srt", "vtt"):
            updates.append("format=?")
            params.append(fmt)
        if not updates:
            return track
        updates.append("updated_at=?")
        params.append(_now())
        params.append(track_id)
        self.conn.execute(
            f"UPDATE subtitle_tracks SET {', '.join(updates)} WHERE id=?",
            params,
        )
        self.conn.commit()
        return self.get_track(track_id)

    def delete_track(self, track_id: str) -> bool:
        cur = self.conn.execute(
            "DELETE FROM subtitle_tracks WHERE id=?", (track_id,)
        )
        self.conn.commit()
        return cur.rowcount > 0

    def list_captions(self, track_id: str) -> list[CaptionEntry]:
        rows = self.conn.execute(
            """SELECT * FROM caption_entries WHERE track_id=?
               ORDER BY idx, start_ms""",
            (track_id,),
        ).fetchall()
        return [self._caption(r) for r in rows]

    def get_caption(self, caption_id: str) -> CaptionEntry | None:
        row = self.conn.execute(
            "SELECT * FROM caption_entries WHERE id=?", (caption_id,)
        ).fetchone()
        return self._caption(row) if row else None

    def replace_captions(
        self, track_id: str, captions: Sequence[Caption]
    ) -> list[CaptionEntry]:
        self.conn.execute(
            "DELETE FROM caption_entries WHERE track_id=?", (track_id,)
        )
        now = _now()
        out: list[CaptionEntry] = []
        for i, c in enumerate(captions):
            c.validate()
            cid = str(uuid.uuid4())
            self.conn.execute(
                """INSERT INTO caption_entries
                   (id, track_id, idx, start_ms, end_ms, text, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (cid, track_id, i, c.start_ms, c.end_ms, c.text, now, now),
            )
            out.append(
                CaptionEntry(
                    id=cid,
                    track_id=track_id,
                    idx=i,
                    start_ms=c.start_ms,
                    end_ms=c.end_ms,
                    text=c.text,
                    created_at=now,
                    updated_at=now,
                )
            )
        self.conn.execute(
            "UPDATE subtitle_tracks SET updated_at=? WHERE id=?",
            (now, track_id),
        )
        self.conn.commit()
        return out

    def add_caption(
        self,
        track_id: str,
        *,
        start_ms: int,
        end_ms: int,
        text: str,
        idx: int | None = None,
    ) -> CaptionEntry:
        if end_ms <= start_ms:
            raise ValueError("end_ms must be greater than start_ms")
        if start_ms < 0:
            raise ValueError("start_ms must be >= 0")
        now = _now()
        if idx is None:
            row = self.conn.execute(
                "SELECT COALESCE(MAX(idx), -1) AS m FROM caption_entries WHERE track_id=?",
                (track_id,),
            ).fetchone()
            idx = int(row["m"]) + 1
        cid = str(uuid.uuid4())
        self.conn.execute(
            """INSERT INTO caption_entries
               (id, track_id, idx, start_ms, end_ms, text, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (cid, track_id, idx, start_ms, end_ms, text, now, now),
        )
        self.conn.execute(
            "UPDATE subtitle_tracks SET updated_at=? WHERE id=?",
            (now, track_id),
        )
        self.conn.commit()
        entry = self.get_caption(cid)
        assert entry is not None
        return entry

    def update_caption(
        self,
        caption_id: str,
        *,
        start_ms: int | None = None,
        end_ms: int | None = None,
        text: str | None = None,
    ) -> CaptionEntry | None:
        entry = self.get_caption(caption_id)
        if not entry:
            return None
        new_start = entry.start_ms if start_ms is None else start_ms
        new_end = entry.end_ms if end_ms is None else end_ms
        new_text = entry.text if text is None else text
        if new_start < 0:
            raise ValueError("start_ms must be >= 0")
        if new_end <= new_start:
            raise ValueError("end_ms must be greater than start_ms")
        now = _now()
        self.conn.execute(
            """UPDATE caption_entries SET start_ms=?, end_ms=?, text=?, updated_at=?
               WHERE id=?""",
            (new_start, new_end, new_text, now, caption_id),
        )
        self.conn.execute(
            "UPDATE subtitle_tracks SET updated_at=? WHERE id=?",
            (now, entry.track_id),
        )
        self.conn.commit()
        return self.get_caption(caption_id)

    def delete_caption(self, caption_id: str) -> bool:
        entry = self.get_caption(caption_id)
        if not entry:
            return False
        self.conn.execute(
            "DELETE FROM caption_entries WHERE id=?", (caption_id,)
        )
        self.conn.execute(
            "UPDATE subtitle_tracks SET updated_at=? WHERE id=?",
            (_now(), entry.track_id),
        )
        self.conn.commit()
        return True

    def generate_from_transcript(
        self,
        *,
        source_video_id: str,
        language: str | None = None,
        fmt: str = "srt",
        style: dict | None = None,
        title: str | None = None,
        resolve_overlap: bool = True,
    ) -> tuple[SubtitleTrack, list[CaptionEntry]]:
        """Create track + captions from transcript segments. Never mutates transcripts."""
        row = self.conn.execute(
            """SELECT id, language, status FROM transcripts
               WHERE source_video_id=? AND status='done'""",
            (source_video_id,),
        ).fetchone()
        if not row:
            raise ValueError("No completed transcript for source")
        tid = row["id"]
        lang = language or row["language"]
        segs = [
            dict(s)
            for s in self.conn.execute(
                """SELECT start_ms, end_ms, text FROM transcript_segments
                   WHERE transcript_id=? ORDER BY idx""",
                (tid,),
            ).fetchall()
        ]
        caps = captions_from_segments(segs)
        if resolve_overlap:
            caps = resolve_overlaps(caps)
        track = self.create_track(
            source_video_id=source_video_id,
            language=lang,
            fmt=fmt,
            style=style,
            title=title or "Auto-generated",
        )
        entries = self.replace_captions(track.id, caps)
        return track, entries

    def captions_as_models(self, track_id: str) -> list[Caption]:
        return [
            Caption(start_ms=c.start_ms, end_ms=c.end_ms, text=c.text, idx=c.idx)
            for c in self.list_captions(track_id)
        ]

    def _track(self, row) -> SubtitleTrack:
        d = dict(row)
        return SubtitleTrack(
            id=d["id"],
            source_video_id=d["source_video_id"],
            candidate_id=d.get("candidate_id"),
            format=d.get("format") or "srt",
            path=d.get("path"),
            style_json=d.get("style_json") or "{}",
            language=d.get("language"),
            status=d.get("status") or "ready",
            title=d.get("title"),
            created_at=d["created_at"],
            updated_at=d["updated_at"],
        )

    def _caption(self, row) -> CaptionEntry:
        d = dict(row)
        return CaptionEntry(
            id=d["id"],
            track_id=d["track_id"],
            idx=d["idx"],
            start_ms=d["start_ms"],
            end_ms=d["end_ms"],
            text=d["text"],
            created_at=d["created_at"],
            updated_at=d["updated_at"],
        )
