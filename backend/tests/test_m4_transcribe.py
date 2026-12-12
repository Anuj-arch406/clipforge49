"""M4 transcription: API, persistence, timestamps, mocked whisper (no model download)."""

from __future__ import annotations

import subprocess
import time
import uuid
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from clipforge.media.transcribe import (
    Segment,
    TranscriptResult,
    Word,
    merge_chunk_results,
)


def _make_video(path: Path, duration_s: float = 2.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=25:duration={duration_s}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration_s}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return path


def _wait_job(client, headers, job_id: str, want: str, timeout: float = 60.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = client.get(f"/jobs/{job_id}", headers=headers)
        assert r.status_code == 200
        last = r.json()
        if last["status"] == want:
            return last
        if last["status"] in ("failed", "cancelled") and want != last["status"]:
            raise AssertionError(f"Job ended as {last['status']}: {last.get('last_error')}")
        time.sleep(0.25)
    raise AssertionError(f"Timeout waiting for {want}; last={last}")


def _create_project_and_source(client, auth_headers, tmp_path, *, ingest: bool = False):
    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "M4 Test", "profile_id": "profile-general"},
    )
    assert r.status_code == 201
    project_id = r.json()["id"]
    video = _make_video(tmp_path / f"m4_{uuid.uuid4().hex[:8]}.mp4", 2.0)
    r = client.post(
        f"/projects/{project_id}/sources",
        headers=auth_headers,
        json={"path": str(video), "rights_confirmed": True},
    )
    assert r.status_code == 201
    source_id = r.json()["id"]
    if ingest:
        r = client.post(f"/sources/{source_id}/ingest", headers=auth_headers, json={})
        assert r.status_code == 201
        _wait_job(client, auth_headers, r.json()["job_id"], "succeeded", timeout=90)
    return project_id, source_id, video


def _seed_transcript(db_path: Path, source_id: str, *, with_words: bool = True) -> str:
    """Insert a deterministic transcript without running whisper."""
    from clipforge.db.connection import connect

    tid = str(uuid.uuid4())
    now = "2026-01-01T00:00:00.000000Z"
    conn = connect(db_path)
    try:
        conn.execute(
            """INSERT INTO transcripts (
                id, source_video_id, language, language_prob, model, status,
                full_text, duration_ms, word_count, created_at, updated_at
            ) VALUES (?, ?, 'en', 0.95, 'tiny', 'done', ?, 5000, ?, ?, ?)""",
            (tid, source_id, "hello world wow check this out", 4 if with_words else 0, now, now),
        )
        segs = [
            (0, 0, 1500, "hello world"),
            (1, 1600, 3200, "wow check this"),
            (2, 3300, 5000, "out"),
        ]
        for idx, start, end, text in segs:
            sid = str(uuid.uuid4())
            conn.execute(
                """INSERT INTO transcript_segments (
                    id, transcript_id, idx, start_ms, end_ms, text, avg_logprob, no_speech_prob
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (sid, tid, idx, start, end, text, -0.2, 0.01),
            )
            if with_words:
                for wi, (ws, we, w) in enumerate(
                    [(start, start + 400, " hello"), (start + 400, end, " world")]
                    if idx == 0
                    else [(start, end, " " + text.split()[0])]
                ):
                    conn.execute(
                        """INSERT INTO transcript_words (
                            id, transcript_id, segment_id, idx, start_ms, end_ms, word, probability
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                        (str(uuid.uuid4()), tid, sid, idx * 10 + wi, ws, we, w, 0.9),
                    )
        conn.commit()
        return tid
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# Unit: merge / timestamps (no network, no model)
# ---------------------------------------------------------------------------

def test_m4_merge_chunk_results_dedupes_overlap():
    """Overlap regions keep later chunk's words after last_end."""
    a = TranscriptResult(
        language="en", language_prob=0.9,
        segments=[
            Segment(0, 2000, "hello there", words=[
                Word(0, 500, "hello", 0.9), Word(500, 2000, " there", 0.8),
            ]),
        ],
        full_text="hello there", duration_ms=2000, model="tiny",
    )
    b = TranscriptResult(
        language="en", language_prob=0.9,
        segments=[
            Segment(1500, 3500, "there friends", words=[
                Word(1500, 2200, "there", 0.7), Word(2200, 3500, " friends", 0.9),
            ]),
        ],
        full_text="there friends", duration_ms=2000, model="tiny",
    )
    merged = merge_chunk_results([(0, a), (1500, b)])
    assert merged.language == "en"
    assert all(s.end_ms > s.start_ms for s in merged.segments)
    # No segment entirely inside previous end
    ends = [s.end_ms for s in merged.segments]
    assert ends == sorted(ends)
    assert "hello" in merged.full_text.lower() or any("hello" in s.text.lower() for s in merged.segments)


def test_m4_merge_empty_input():
    merged = merge_chunk_results([])
    assert merged.segments == []
    assert merged.full_text == ""
    assert merged.duration_ms == 0


# ---------------------------------------------------------------------------
# API: auth + validation
# ---------------------------------------------------------------------------

def test_m4_transcribe_requires_auth(client):
    r = client.post("/sources/any-id/transcribe", json={})
    assert r.status_code == 401


def test_m4_get_transcript_requires_auth(client):
    r = client.get("/sources/any-id/transcript")
    assert r.status_code == 401


def test_m4_transcribe_unknown_source(client, auth_headers):
    r = client.post(
        "/sources/00000000-0000-0000-0000-000000000000/transcribe",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 404


def test_m4_transcribe_requires_audio_chunks(client, auth_headers, tmp_path):
    """Source without ingest must be rejected."""
    _, source_id, _ = _create_project_and_source(client, auth_headers, tmp_path, ingest=False)
    r = client.post(f"/sources/{source_id}/transcribe", headers=auth_headers, json={})
    assert r.status_code == 400
    assert "audio" in r.json()["detail"].lower() or "ingest" in r.json()["detail"].lower()


def test_m4_get_transcript_404_when_missing(client, auth_headers, tmp_path):
    _, source_id, _ = _create_project_and_source(client, auth_headers, tmp_path, ingest=False)
    r = client.get(f"/sources/{source_id}/transcript", headers=auth_headers)
    assert r.status_code == 404


# ---------------------------------------------------------------------------
# Persistence + retrieval (seeded DB, no model)
# ---------------------------------------------------------------------------

def test_m4_transcript_persistence_and_retrieval(client, auth_headers, tmp_path):
    _, source_id, _ = _create_project_and_source(client, auth_headers, tmp_path, ingest=False)
    db_path = client.app.state.config.db_path
    tid = _seed_transcript(db_path, source_id)

    r = client.get(f"/sources/{source_id}/transcript", headers=auth_headers)
    assert r.status_code == 200
    tr = r.json()
    assert tr["id"] == tid
    assert tr["status"] == "done"
    assert tr["source_video_id"] == source_id
    assert tr["language"] == "en"
    assert tr["word_count"] >= 1
    assert len(tr["segments"]) >= 1
    for seg in tr["segments"]:
        assert seg["end_ms"] >= seg["start_ms"]
        assert isinstance(seg["text"], str)
    assert len(tr["words"]) >= 1
    for w in tr["words"]:
        assert w["end_ms"] >= w["start_ms"]
        assert isinstance(w["word"], str)


def test_m4_transcript_search(client, auth_headers, tmp_path):
    _, source_id, _ = _create_project_and_source(client, auth_headers, tmp_path, ingest=False)
    _seed_transcript(client.app.state.config.db_path, source_id)

    r = client.get(
        f"/sources/{source_id}/transcript/search",
        headers=auth_headers,
        params={"q": "check"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["query"] == "check"
    assert len(body["matches"]) >= 1
    assert any("check" in m["text"].lower() for m in body["matches"])


def test_m4_transcript_search_no_match(client, auth_headers, tmp_path):
    _, source_id, _ = _create_project_and_source(client, auth_headers, tmp_path, ingest=False)
    _seed_transcript(client.app.state.config.db_path, source_id)
    r = client.get(
        f"/sources/{source_id}/transcript/search",
        headers=auth_headers,
        params={"q": "zzzznotfound"},
    )
    assert r.status_code == 200
    assert body_matches_empty(r.json())


def body_matches_empty(body: dict) -> bool:
    return body.get("matches") == []


# ---------------------------------------------------------------------------
# Stage with mocked whisper (deterministic, no download)
# ---------------------------------------------------------------------------

def _fake_transcribe(audio_path, *, model_size="tiny", language=None, offset_ms=0, cancel_check=None, on_progress=None):
    """Deterministic transcript relative to offset_ms."""
    return TranscriptResult(
        language="en",
        language_prob=0.99,
        segments=[
            Segment(
                start_ms=offset_ms + 100,
                end_ms=offset_ms + 900,
                text="mocked speech",
                words=[
                    Word(offset_ms + 100, offset_ms + 400, "mocked", 0.95),
                    Word(offset_ms + 400, offset_ms + 900, " speech", 0.9),
                ],
            ),
        ],
        full_text="mocked speech",
        duration_ms=900,
        model=model_size,
    )


def test_m4_transcribe_job_with_mocked_whisper(client, auth_headers, tmp_path):
    """Full job path using ingest audio + mocked transcribe_audio (no model download)."""
    _, source_id, _ = _create_project_and_source(client, auth_headers, tmp_path, ingest=True)

    with patch("clipforge.pipeline.stages_transcribe.transcribe_audio", side_effect=_fake_transcribe):
        r = client.post(
            f"/sources/{source_id}/transcribe",
            headers=auth_headers,
            json={"model": "tiny"},
        )
        assert r.status_code == 201, r.text
        job_id = r.json()["job_id"]
        assert r.json()["model"] == "tiny"
        job = _wait_job(client, auth_headers, job_id, "succeeded", timeout=30)

    assert job["status"] == "succeeded"
    r = client.get(f"/sources/{source_id}/transcript", headers=auth_headers)
    assert r.status_code == 200
    tr = r.json()
    assert tr["status"] == "done"
    assert tr["word_count"] >= 1
    assert any("mocked" in (s["text"] or "").lower() for s in tr["segments"]) or "mocked" in (tr.get("full_text") or "").lower()
    # Integer ms timestamps
    for w in tr["words"]:
        assert isinstance(w["start_ms"], int)
        assert isinstance(w["end_ms"], int)
        assert w["end_ms"] >= w["start_ms"]


def test_m4_transcribe_stage_idempotent_persist(client, auth_headers, tmp_path):
    """Re-running stage overwrites transcript without duplicate source rows."""
    from clipforge.db.connection import connect

    _, source_id, _ = _create_project_and_source(client, auth_headers, tmp_path, ingest=True)
    db_path = client.app.state.config.db_path

    with patch("clipforge.pipeline.stages_transcribe.transcribe_audio", side_effect=_fake_transcribe):
        for _ in range(2):
            r = client.post(
                f"/sources/{source_id}/transcribe",
                headers=auth_headers,
                json={"model": "tiny"},
            )
            assert r.status_code == 201
            _wait_job(client, auth_headers, r.json()["job_id"], "succeeded", timeout=30)

    conn = connect(db_path)
    try:
        n = conn.execute(
            "SELECT COUNT(*) FROM transcripts WHERE source_video_id = ?",
            (source_id,),
        ).fetchone()[0]
        assert n == 1
    finally:
        conn.close()


def test_m4_model_load_failure_surfaces(client, auth_headers, tmp_path):
    """If transcribe_audio raises, job fails with error (no silent success)."""
    _, source_id, _ = _create_project_and_source(client, auth_headers, tmp_path, ingest=True)

    def boom(*args, **kwargs):
        raise RuntimeError("Could not load any Whisper model: mocked failure")

    with patch("clipforge.pipeline.stages_transcribe.transcribe_audio", side_effect=boom):
        r = client.post(
            f"/sources/{source_id}/transcribe",
            headers=auth_headers,
            json={"model": "tiny"},
        )
        assert r.status_code == 201
        job = _wait_job(client, auth_headers, r.json()["job_id"], "failed", timeout=30)

    assert job["status"] == "failed"
    assert job.get("last_error")
    assert "model" in job["last_error"].lower() or "whisper" in job["last_error"].lower() or "load" in job["last_error"].lower()
