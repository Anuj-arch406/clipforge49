"""Apply numbered SQL migrations from the migrations package."""

from __future__ import annotations

import logging
import sqlite3
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

from clipforge.db.connection import connect

logger = logging.getLogger(__name__)

MIGRATIONS_PACKAGE = "clipforge.db.migrations"


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _list_migration_files() -> list[tuple[int, str]]:
    """Return sorted (version, filename) pairs from the migrations package."""
    # Prefer filesystem path when running from source; fall back to package resources.
    try:
        import clipforge.db.migrations as mig_pkg

        pkg_path = Path(mig_pkg.__file__).parent
        files = sorted(pkg_path.glob("*.sql"))
        result: list[tuple[int, str]] = []
        for f in files:
            # Expected name: 0001_init.sql
            version = int(f.name.split("_", 1)[0])
            result.append((version, f.name))
        return result
    except Exception:
        # Fallback via importlib.resources
        result = []
        for name in resources.contents(MIGRATIONS_PACKAGE):  # type: ignore[attr-defined]
            if name.endswith(".sql"):
                version = int(name.split("_", 1)[0])
                result.append((version, name))
        return sorted(result)


def _read_migration(filename: str) -> str:
    try:
        import clipforge.db.migrations as mig_pkg

        path = Path(mig_pkg.__file__).parent / filename
        return path.read_text(encoding="utf-8")
    except Exception:
        return resources.read_text(MIGRATIONS_PACKAGE, filename)  # type: ignore[attr-defined]


def applied_versions(conn: sqlite3.Connection) -> set[int]:
    try:
        rows = conn.execute("SELECT version FROM schema_migrations").fetchall()
        return {int(r[0]) for r in rows}
    except sqlite3.OperationalError:
        # Table does not exist yet
        return set()


def migrate(db_path: Path) -> list[int]:
    """Apply all pending migrations. Returns list of newly applied versions.

    Running twice is a no-op (M0-B1).
    """
    conn = connect(db_path)
    try:
        applied: list[int] = []
        current = applied_versions(conn)
        for version, filename in _list_migration_files():
            if version in current:
                continue
            sql = _read_migration(filename)
            logger.info("Applying migration %s (%s)", version, filename)
            conn.executescript(sql)
            conn.execute(
                "INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                (version, _utc_now()),
            )
            conn.commit()
            applied.append(version)
        # Ensure WAL + FKs are still on after any migration
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        return applied
    finally:
        conn.close()
