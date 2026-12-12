"""M0-B1: migrations and DB setup."""

from __future__ import annotations

from pathlib import Path

from clipforge.db.connection import connect
from clipforge.db.migrate import migrate


def test_m0_b1_fresh_data_dir_creates_db_and_migrations(tmp_path: Path):
    data = tmp_path / "data"
    data.mkdir()
    db_path = data / "app.db"

    assert not db_path.exists()
    applied = migrate(db_path)
    assert applied == [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
    assert db_path.exists()

    conn = connect(db_path)
    try:
        # WAL mode
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert mode.lower() == "wal"

        # Foreign keys
        fk = conn.execute("PRAGMA foreign_keys;").fetchone()[0]
        assert fk == 1

        # Tables exist
        tables = {
            r[0]
            for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "schema_migrations" in tables
        assert "settings" in tables
        assert "jobs" in tables
        assert "job_stages" in tables
        assert "job_events" in tables
        assert "content_profiles" in tables
        assert "projects" in tables
        assert "source_videos" in tables
        assert "media_chunks" in tables
        assert "transcripts" in tables
        assert "clip_candidates" in tables
        assert "exports" in tables
        assert "subtitle_tracks" in tables
        assert "caption_entries" in tables

        versions = {
            r[0] for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        assert versions == {1, 2, 3, 4, 5, 6, 7, 8, 9, 10}
    finally:
        conn.close()


def test_m0_b1_migrations_idempotent(tmp_path: Path):
    db_path = tmp_path / "app.db"
    first = migrate(db_path)
    second = migrate(db_path)
    assert set(first) >= {1, 2, 3, 4, 5, 6, 7, 8, 9, 10}
    assert second == []  # no-op
