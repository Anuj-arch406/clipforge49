"""Builtin content profiles (Architecture §7)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone

# Profiles are data, not code. Users can duplicate and edit later.
BUILTIN_PROFILES = [
    {
        "id": "profile-general",
        "name": "General",
        "weights": {"loudness": 0.3, "speech": 0.3, "silence_gap": 0.2, "energy": 0.2},
        "clip_length_min_ms": 15000,
        "clip_length_max_ms": 60000,
        "signals": {"use_vision": False, "laughter_sensitive": False},
    },
    {
        "id": "profile-gaming",
        "name": "Gaming",
        "weights": {"loudness": 0.45, "speech": 0.15, "silence_gap": 0.1, "energy": 0.3},
        "clip_length_min_ms": 10000,
        "clip_length_max_ms": 45000,
        "signals": {"use_vision": True, "laughter_sensitive": False},
    },
    {
        "id": "profile-podcast",
        "name": "Podcast",
        "weights": {"loudness": 0.15, "speech": 0.55, "silence_gap": 0.2, "energy": 0.1},
        "clip_length_min_ms": 30000,
        "clip_length_max_ms": 90000,
        "signals": {"use_vision": False, "laughter_sensitive": True},
    },
    {
        "id": "profile-interview",
        "name": "Interview",
        "weights": {"loudness": 0.15, "speech": 0.5, "silence_gap": 0.25, "energy": 0.1},
        "clip_length_min_ms": 20000,
        "clip_length_max_ms": 75000,
        "signals": {"use_vision": False, "laughter_sensitive": False},
    },
    {
        "id": "profile-education",
        "name": "Education",
        "weights": {"loudness": 0.1, "speech": 0.5, "silence_gap": 0.3, "energy": 0.1},
        "clip_length_min_ms": 25000,
        "clip_length_max_ms": 90000,
        "signals": {"use_vision": True, "laughter_sensitive": False},
    },
    {
        "id": "profile-reaction",
        "name": "Reaction",
        "weights": {"loudness": 0.35, "speech": 0.25, "silence_gap": 0.1, "energy": 0.3},
        "clip_length_min_ms": 8000,
        "clip_length_max_ms": 40000,
        "signals": {"use_vision": True, "laughter_sensitive": True},
    },
    {
        "id": "profile-entertainment",
        "name": "Entertainment",
        "weights": {"loudness": 0.3, "speech": 0.3, "silence_gap": 0.15, "energy": 0.25},
        "clip_length_min_ms": 12000,
        "clip_length_max_ms": 60000,
        "signals": {"use_vision": True, "laughter_sensitive": True},
    },
]


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def seed_builtin_profiles(conn: sqlite3.Connection) -> int:
    """Insert builtin profiles if missing. Returns count inserted."""
    now = _utc_now()
    inserted = 0
    for p in BUILTIN_PROFILES:
        row = conn.execute(
            "SELECT id FROM content_profiles WHERE id = ?", (p["id"],)
        ).fetchone()
        if row:
            continue
        conn.execute(
            """
            INSERT INTO content_profiles (
                id, name, builtin, weights_json, clip_length_min_ms,
                clip_length_max_ms, signals_json, created_at, updated_at
            ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)
            """,
            (
                p["id"],
                p["name"],
                json.dumps(p["weights"]),
                p["clip_length_min_ms"],
                p["clip_length_max_ms"],
                json.dumps(p["signals"]),
                now,
                now,
            ),
        )
        inserted += 1
    if inserted:
        conn.commit()
    return inserted
