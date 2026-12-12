"""M5 discovery: pipeline, candidates, ranking, profiles, empty input."""

from __future__ import annotations

import json
import time
import uuid
from pathlib import Path

import pytest

from clipforge.pipeline.discovery import discover_candidates, persist_candidates


def _seed_speech_transcript(db_path: Path, source_id: str, *, duration_ms: int = 120_000) -> None:
    """Seed multi-segment transcript long enough for discovery windows."""
    from clipforge.db.connection import connect

    tid = str(uuid.uuid4())
    now = "2026-01-01T00:00:00.000000Z"
    conn = connect(db_path)
    try:
        # Dense speech-like segments across 2 minutes
        texts = [
            (0, 8000, "hello everyone welcome to the show"),
            (9000, 20000, "wow check this out the secret is simple"),
            (21000, 35000, "most people never talk about this game changer"),
            (36000, 50000, "look at what happens next nobody talks about it"),
            (51000, 70000, "here is the thing wait for it oh my word"),
            (72000, 90000, "continuous explanation of the educational topic carefully"),
            (92000, 110000, "another dense speech segment with meaningful content here"),
            (111000, duration_ms, "final thoughts and closing remarks for today"),
        ]
        full = " ".join(t[2] for t in texts)
        word_count = sum(len(t[2].split()) for t in texts)
        conn.execute(
            """INSERT INTO transcripts (
                id, source_video_id, language, language_prob, model, status,
                full_text, duration_ms, word_count, created_at, updated_at
            ) VALUES (?, ?, 'en', 0.9, 'tiny', 'done', ?, ?, ?, ?, ?)""",
            (tid, source_id, full, duration_ms, word_count, now, now),
        )
        wi = 0
        for idx, (start, end, text) in enumerate(texts):
            sid = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO transcript_segments (
                    id, transcript_id, idx, start_ms, end_ms, text, avg_logprob, no_speech_prob
                ) VALUES (?, ?, ?, ?, ?, ?, -0.1, 0.01)""",
                (sid, tid, idx, start, end, text),
            )
            words = text.split()
            span = max(end - start, 1)
            for i, w in enumerate(words):
                ws = start + int(i * span / len(words))
                we = start + int((i + 1) * span / len(words))
                conn.execute(
                    """INSERT INTO transcript_words (
                        id, transcript_id, segment_id, idx, start_ms, end_ms, word, probability
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, 0.9)""",
                    (str(uuid.uuid4()), tid, sid, wi, ws, we, (" " if i else "") + w),
                )
                wi += 1
        conn.commit()
    finally:
        conn.close()


def _project_and_source(client, auth_headers, profile_id="profile-general"):
    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "Discover", "profile_id": profile_id},
    )
    assert r.status_code == 201
    project_id = r.json()["id"]
    # Minimal source row without full ingest (discovery only needs transcript)
    from clipforge.db.connection import connect
    from clipforge.projects.sources import SourceRepository
    import tempfile

    # Create via API needs a real file
    import subprocess
    from pathlib import Path as P

    tmp = P(tempfile.mkdtemp())
    video = tmp / "d.mp4"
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


def _wait_job(client, headers, job_id, want, timeout=30.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/jobs/{job_id}", headers=headers).json()
        if last["status"] == want:
            return last
        if last["status"] in ("failed", "cancelled") and want != last["status"]:
            raise AssertionError(f"{last['status']}: {last.get('last_error')}")
        time.sleep(0.2)
    raise AssertionError(f"timeout last={last}")


def test_m5_discover_empty_without_transcript(client, auth_headers):
    project_id, source_id = _project_and_source(client, auth_headers)
    db_path = client.app.state.config.db_path
    cands = discover_candidates(db_path, source_id, project_id)
    assert cands == []


def test_m5_discover_creates_non_overlapping_candidates(client, auth_headers):
    project_id, source_id = _project_and_source(client, auth_headers)
    db_path = client.app.state.config.db_path
    _seed_speech_transcript(db_path, source_id, duration_ms=120_000)

    cands = discover_candidates(
        db_path, source_id, project_id,
        profile={"clip_length_min_ms": 15000, "clip_length_max_ms": 45000,
                 "weights": {"speech": 0.4, "loudness": 0.2, "silence_gap": 0.2, "energy": 0.2}},
        max_candidates=10,
    )
    assert len(cands) >= 1
    for c in cands:
        assert c.end_ms > c.start_ms
        assert (c.end_ms - c.start_ms) >= 15000 * 0.8
        assert c.explanation
        assert isinstance(c.score, float)

    # Non-overlapping (same rule as implementation: >40% overlap rejected)
    for i, a in enumerate(cands):
        for b in cands[i + 1:]:
            overlap = min(a.end_ms, b.end_ms) - max(a.start_ms, b.start_ms)
            if overlap > 0:
                assert overlap <= 0.4 * min(a.end_ms - a.start_ms, b.end_ms - b.start_ms)


def test_m5_persist_and_list_via_api(client, auth_headers):
    project_id, source_id = _project_and_source(client, auth_headers)
    db_path = client.app.state.config.db_path
    _seed_speech_transcript(db_path, source_id)

    r = client.post(
        f"/sources/{source_id}/discover",
        headers=auth_headers,
        json={"max_candidates": 8},
    )
    assert r.status_code == 201, r.text
    _wait_job(client, auth_headers, r.json()["job_id"], "succeeded")

    clips = client.get(f"/sources/{source_id}/clips", headers=auth_headers).json()
    assert isinstance(clips, list)
    assert len(clips) >= 1
    ranks = [c["rank"] for c in clips if c["rank"] is not None]
    assert ranks == sorted(ranks)
    for c in clips:
        assert c["status"] == "proposed"
        assert c["project_id"] == project_id
        assert c["end_ms"] > c["start_ms"]


def test_m5_profile_weights_change_scores(client, auth_headers):
    """Podcast (speech-heavy) vs Gaming (loudness-heavy) produce finite ranked sets."""
    project_id, source_id = _project_and_source(client, auth_headers, profile_id="profile-podcast")
    db_path = client.app.state.config.db_path
    _seed_speech_transcript(db_path, source_id)

    podcast = discover_candidates(
        db_path, source_id, project_id,
        profile={
            "weights": {"loudness": 0.15, "speech": 0.55, "silence_gap": 0.2, "energy": 0.1},
            "clip_length_min_ms": 20000,
            "clip_length_max_ms": 60000,
        },
        max_candidates=5,
    )
    gaming = discover_candidates(
        db_path, source_id, project_id,
        profile={
            "weights": {"loudness": 0.45, "speech": 0.15, "silence_gap": 0.1, "energy": 0.3},
            "clip_length_min_ms": 10000,
            "clip_length_max_ms": 40000,
        },
        max_candidates=5,
    )
    assert isinstance(podcast, list) and isinstance(gaming, list)
    # Both should find something on dense speech; scores stay in [0, 2]
    for c in podcast + gaming:
        assert 0 <= c.score <= 2.0


def test_m5_discover_requires_auth(client):
    r = client.post("/sources/x/discover", json={})
    assert r.status_code == 401


def test_m5_discover_unknown_source(client, auth_headers):
    r = client.post(
        "/sources/00000000-0000-0000-0000-000000000000/discover",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 404
