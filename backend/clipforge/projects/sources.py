"""Source video repository (M3)."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from clipforge.media.fingerprint import fingerprint_file


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class SourceVideo:
    id: str
    project_id: str
    path: str
    size_bytes: int
    mtime_ns: int | None
    fingerprint: str | None
    duration_ms: int | None
    width: int | None
    height: int | None
    fps: float | None
    video_codec: str | None
    audio_streams_json: str
    proxy_path: str | None
    rights_confirmed_at: str | None
    status: str
    last_error: str | None
    created_at: str
    updated_at: str


class SourceRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    def add_source(
        self,
        *,
        project_id: str,
        path: str,
        rights_confirmed: bool = False,
    ) -> SourceVideo:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(f"Not a file: {path}")

        source_id = str(uuid.uuid4())
        now = _utc_now()
        st = p.stat()
        fp = fingerprint_file(p)
        rights_at = now if rights_confirmed else None

        self.conn.execute(
            """
            INSERT INTO source_videos (
                id, project_id, path, size_bytes, mtime_ns, fingerprint,
                duration_ms, width, height, fps, video_codec, audio_streams_json,
                proxy_path, rights_confirmed_at, status, last_error,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, NULL, NULL, NULL, NULL, NULL, '[]',
                      NULL, ?, 'pending', NULL, ?, ?)
            """,
            (
                source_id, project_id, str(p.resolve()), st.st_size,
                getattr(st, "st_mtime_ns", int(st.st_mtime * 1e9)),
                fp, rights_at, now, now,
            ),
        )
        self.conn.commit()
        return self.get(source_id)  # type: ignore[return-value]

    def get(self, source_id: str) -> SourceVideo | None:
        row = self.conn.execute(
            "SELECT * FROM source_videos WHERE id = ?", (source_id,)
        ).fetchone()
        return self._to_source(row) if row else None

    def list_for_project(self, project_id: str) -> list[SourceVideo]:
        rows = self.conn.execute(
            "SELECT * FROM source_videos WHERE project_id = ? ORDER BY created_at",
            (project_id,),
        ).fetchall()
        return [self._to_source(r) for r in rows]

    def update_from_probe(self, source_id: str, probe: dict[str, Any]) -> None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE source_videos SET
                duration_ms = ?, width = ?, height = ?, fps = ?,
                video_codec = ?, audio_streams_json = ?, fingerprint = COALESCE(?, fingerprint),
                size_bytes = COALESCE(?, size_bytes),
                status = 'ready', updated_at = ?
            WHERE id = ?
            """,
            (
                probe.get("duration_ms"),
                probe.get("width"),
                probe.get("height"),
                probe.get("fps"),
                probe.get("video_codec"),
                json.dumps(probe.get("audio_streams") or []),
                probe.get("fingerprint"),
                probe.get("size_bytes"),
                now,
                source_id,
            ),
        )
        self.conn.commit()

    def set_status(self, source_id: str, status: str, error: str | None = None) -> None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE source_videos SET status = ?, last_error = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, error, now, source_id),
        )
        self.conn.commit()

    def set_proxy_path(self, source_id: str, proxy_path: str) -> None:
        now = _utc_now()
        self.conn.execute(
            "UPDATE source_videos SET proxy_path = ?, updated_at = ? WHERE id = ?",
            (proxy_path, now, source_id),
        )
        self.conn.commit()

    def confirm_rights(self, source_id: str) -> SourceVideo | None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE source_videos SET rights_confirmed_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (now, now, source_id),
        )
        self.conn.commit()
        return self.get(source_id)

    @staticmethod
    def _to_source(row: sqlite3.Row) -> SourceVideo:
        return SourceVideo(
            id=row["id"],
            project_id=row["project_id"],
            path=row["path"],
            size_bytes=row["size_bytes"],
            mtime_ns=row["mtime_ns"],
            fingerprint=row["fingerprint"],
            duration_ms=row["duration_ms"],
            width=row["width"],
            height=row["height"],
            fps=row["fps"],
            video_codec=row["video_codec"],
            audio_streams_json=row["audio_streams_json"],
            proxy_path=row["proxy_path"],
            rights_confirmed_at=row["rights_confirmed_at"],
            status=row["status"],
            last_error=row["last_error"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
