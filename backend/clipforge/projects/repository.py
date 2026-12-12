"""Project and profile persistence."""

from __future__ import annotations

import json
import sqlite3
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


@dataclass
class ContentProfile:
    id: str
    name: str
    builtin: bool
    weights_json: str
    clip_length_min_ms: int
    clip_length_max_ms: int
    signals_json: str
    created_at: str
    updated_at: str


@dataclass
class Project:
    id: str
    title: str
    profile_id: str | None
    status: str
    settings_json: str
    created_at: str
    updated_at: str


class ProjectRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # Profiles -----------------------------------------------------------------

    def list_profiles(self) -> list[ContentProfile]:
        rows = self.conn.execute(
            "SELECT * FROM content_profiles ORDER BY builtin DESC, name"
        ).fetchall()
        return [self._row_to_profile(r) for r in rows]

    def get_profile(self, profile_id: str) -> ContentProfile | None:
        row = self.conn.execute(
            "SELECT * FROM content_profiles WHERE id = ?", (profile_id,)
        ).fetchone()
        return self._row_to_profile(row) if row else None

    # Projects -----------------------------------------------------------------

    def create_project(
        self,
        *,
        title: str,
        profile_id: str | None = None,
        settings: dict[str, Any] | None = None,
    ) -> Project:
        project_id = str(uuid.uuid4())
        now = _utc_now()
        if profile_id is None:
            profile_id = "profile-general"
        self.conn.execute(
            """
            INSERT INTO projects (id, title, profile_id, status, settings_json, created_at, updated_at)
            VALUES (?, ?, ?, 'active', ?, ?, ?)
            """,
            (project_id, title.strip(), profile_id, json.dumps(settings or {}), now, now),
        )
        self.conn.commit()
        return self.get_project(project_id)  # type: ignore[return-value]

    def get_project(self, project_id: str) -> Project | None:
        row = self.conn.execute(
            "SELECT * FROM projects WHERE id = ? AND status != 'deleted'",
            (project_id,),
        ).fetchone()
        return self._row_to_project(row) if row else None

    def list_projects(self, *, status: str | None = "active", limit: int = 100) -> list[Project]:
        if status:
            rows = self.conn.execute(
                """
                SELECT * FROM projects
                WHERE status = ?
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (status, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                """
                SELECT * FROM projects
                WHERE status != 'deleted'
                ORDER BY updated_at DESC
                LIMIT ?
                """,
                (limit,),
            ).fetchall()
        return [self._row_to_project(r) for r in rows]

    def update_project(
        self,
        project_id: str,
        *,
        title: str | None = None,
        profile_id: str | None = None,
        status: str | None = None,
        settings: dict[str, Any] | None = None,
    ) -> Project | None:
        project = self.get_project(project_id)
        if not project:
            return None
        now = _utc_now()
        new_title = title.strip() if title is not None else project.title
        new_profile = profile_id if profile_id is not None else project.profile_id
        new_status = status if status is not None else project.status
        new_settings = (
            json.dumps(settings) if settings is not None else project.settings_json
        )
        self.conn.execute(
            """
            UPDATE projects
            SET title = ?, profile_id = ?, status = ?, settings_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (new_title, new_profile, new_status, new_settings, now, project_id),
        )
        self.conn.commit()
        return self.get_project(project_id)

    def delete_project(self, project_id: str) -> bool:
        """Soft-delete."""
        now = _utc_now()
        cur = self.conn.execute(
            """
            UPDATE projects SET status = 'deleted', updated_at = ?
            WHERE id = ? AND status != 'deleted'
            """,
            (now, project_id),
        )
        self.conn.commit()
        return cur.rowcount == 1

    # Settings -----------------------------------------------------------------

    def get_setting(self, key: str) -> Any | None:
        row = self.conn.execute(
            "SELECT value_json FROM settings WHERE key = ?", (key,)
        ).fetchone()
        if not row:
            return None
        return json.loads(row[0])

    def set_setting(self, key: str, value: Any) -> None:
        self.conn.execute(
            """
            INSERT INTO settings (key, value_json) VALUES (?, ?)
            ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json
            """,
            (key, json.dumps(value)),
        )
        self.conn.commit()

    def list_settings(self) -> dict[str, Any]:
        rows = self.conn.execute("SELECT key, value_json FROM settings").fetchall()
        return {r[0]: json.loads(r[1]) for r in rows}

    # Helpers ------------------------------------------------------------------

    @staticmethod
    def _row_to_profile(row: sqlite3.Row) -> ContentProfile:
        return ContentProfile(
            id=row["id"],
            name=row["name"],
            builtin=bool(row["builtin"]),
            weights_json=row["weights_json"],
            clip_length_min_ms=row["clip_length_min_ms"],
            clip_length_max_ms=row["clip_length_max_ms"],
            signals_json=row["signals_json"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )

    @staticmethod
    def _row_to_project(row: sqlite3.Row) -> Project:
        return Project(
            id=row["id"],
            title=row["title"],
            profile_id=row["profile_id"],
            status=row["status"],
            settings_json=row["settings_json"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
