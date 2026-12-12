"""M6 clip management: list, update, accept/favourite/reject, auth, persistence."""

from __future__ import annotations

import time
import uuid
from pathlib import Path

import pytest


def _seed_clip(db_path: Path, *, project_id: str, source_id: str, status: str = "proposed") -> str:
    from clipforge.db.connection import connect

    cid = str(uuid.uuid4())
    now = "2026-01-01T00:00:00.000000Z"
    conn = connect(db_path)
    try:
        conn.execute(
            """INSERT INTO clip_candidates (
                id, source_video_id, project_id, start_ms, end_ms, score, rank,
                title, explanation, signals_json, status, profile_id, created_at, updated_at
            ) VALUES (?, ?, ?, 1000, 20000, 0.75, 1, 'Test clip', 'unit test', '{}', ?, NULL, ?, ?)""",
            (cid, source_id, project_id, status, now, now),
        )
        conn.commit()
        return cid
    finally:
        conn.close()


def _project_source(client, auth_headers):
    import subprocess
    import tempfile
    from pathlib import Path as P

    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "Clips M6", "profile_id": "profile-general"},
    )
    assert r.status_code == 201
    project_id = r.json()["id"]
    tmp = P(tempfile.mkdtemp())
    video = tmp / "c.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
            "-shortest", str(video),
        ],
        capture_output=True, check=True, timeout=30,
    )
    r = client.post(
        f"/projects/{project_id}/sources",
        headers=auth_headers,
        json={"path": str(video), "rights_confirmed": True},
    )
    assert r.status_code == 201
    return project_id, r.json()["id"]


def test_m6_list_clips_by_project(client, auth_headers):
    project_id, source_id = _project_source(client, auth_headers)
    db = client.app.state.config.db_path
    c1 = _seed_clip(db, project_id=project_id, source_id=source_id)
    c2 = _seed_clip(db, project_id=project_id, source_id=source_id)

    r = client.get(f"/projects/{project_id}/clips", headers=auth_headers)
    assert r.status_code == 200
    ids = {c["id"] for c in r.json()}
    assert c1 in ids and c2 in ids


def test_m6_list_clips_by_source_and_status_filter(client, auth_headers):
    project_id, source_id = _project_source(client, auth_headers)
    db = client.app.state.config.db_path
    _seed_clip(db, project_id=project_id, source_id=source_id, status="proposed")
    _seed_clip(db, project_id=project_id, source_id=source_id, status="accepted")

    proposed = client.get(
        f"/sources/{source_id}/clips",
        headers=auth_headers,
        params={"status": "proposed"},
    ).json()
    assert all(c["status"] == "proposed" for c in proposed)
    assert len(proposed) >= 1


def test_m6_accept_favourite_reject(client, auth_headers):
    project_id, source_id = _project_source(client, auth_headers)
    cid = _seed_clip(client.app.state.config.db_path, project_id=project_id, source_id=source_id)

    r = client.patch(f"/clips/{cid}", headers=auth_headers, json={"status": "accepted"})
    assert r.status_code == 200
    assert r.json()["status"] == "accepted"

    r = client.patch(f"/clips/{cid}", headers=auth_headers, json={"status": "favourite"})
    assert r.status_code == 200
    assert r.json()["status"] == "favourite"

    r = client.patch(f"/clips/{cid}", headers=auth_headers, json={"status": "rejected"})
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"

    # Persistence across requests
    r = client.get(f"/clips/{cid}", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["status"] == "rejected"


def test_m6_update_boundaries_and_title(client, auth_headers):
    project_id, source_id = _project_source(client, auth_headers)
    cid = _seed_clip(client.app.state.config.db_path, project_id=project_id, source_id=source_id)

    r = client.patch(
        f"/clips/{cid}",
        headers=auth_headers,
        json={"start_ms": 2000, "end_ms": 18000, "title": "Adjusted"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["start_ms"] == 2000
    assert body["end_ms"] == 18000
    assert body["title"] == "Adjusted"


def test_m6_invalid_boundary_rejected(client, auth_headers):
    project_id, source_id = _project_source(client, auth_headers)
    cid = _seed_clip(client.app.state.config.db_path, project_id=project_id, source_id=source_id)
    r = client.patch(
        f"/clips/{cid}",
        headers=auth_headers,
        json={"start_ms": 5000, "end_ms": 1000},
    )
    assert r.status_code == 400


def test_m6_invalid_status_rejected(client, auth_headers):
    project_id, source_id = _project_source(client, auth_headers)
    cid = _seed_clip(client.app.state.config.db_path, project_id=project_id, source_id=source_id)
    r = client.patch(f"/clips/{cid}", headers=auth_headers, json={"status": "bogus"})
    assert r.status_code == 400


def test_m6_unknown_clip_404(client, auth_headers):
    r = client.get(
        "/clips/00000000-0000-0000-0000-000000000000",
        headers=auth_headers,
    )
    assert r.status_code == 404
    r = client.patch(
        "/clips/00000000-0000-0000-0000-000000000000",
        headers=auth_headers,
        json={"status": "accepted"},
    )
    assert r.status_code == 404


def test_m6_unknown_project_404(client, auth_headers):
    r = client.get(
        "/projects/00000000-0000-0000-0000-000000000000/clips",
        headers=auth_headers,
    )
    assert r.status_code == 404


def test_m6_requires_auth(client):
    assert client.get("/projects/x/clips").status_code == 401
    assert client.patch("/clips/x", json={"status": "accepted"}).status_code == 401
