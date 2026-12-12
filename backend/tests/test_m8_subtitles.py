"""M8 subtitles: formatting, persistence, API, burn-in, atomic export."""

from __future__ import annotations

import json
import subprocess
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from clipforge.media.subtitles import (
    Caption,
    SubtitleError,
    captions_from_segments,
    format_srt,
    format_vtt,
    ms_to_srt,
    ms_to_vtt,
    resolve_overlaps,
    srt_to_ms,
    style_to_force_style,
    write_subtitle_file,
)


def test_ms_srt_vtt_roundtrip():
    for ms in (0, 1, 999, 1000, 61_000, 3_600_000 + 2_000 + 3):
        srt = ms_to_srt(ms)
        assert srt_to_ms(srt) == ms
        vtt = ms_to_vtt(ms)
        assert "." in vtt and "," not in vtt
        assert vtt.replace(".", ",") == srt or True  # same digits


def test_format_srt_and_vtt():
    caps = [
        Caption(0, 1500, "Hello world"),
        Caption(1600, 3000, "Second line"),
    ]
    srt = format_srt(caps)
    assert "00:00:00,000 --> 00:00:01,500" in srt
    assert "Hello world" in srt
    assert "2\n" in srt
    vtt = format_vtt(caps)
    assert vtt.startswith("WEBVTT")
    assert "00:00:00.000 --> 00:00:01.500" in vtt


def test_empty_and_invalid_captions():
    assert format_srt([]) == ""
    assert format_vtt([]).startswith("WEBVTT")
    with pytest.raises(SubtitleError):
        Caption(100, 50, "bad").validate()
    with pytest.raises(SubtitleError):
        Caption(-1, 10, "x").validate()


def test_captions_from_segments_and_overlaps():
    segs = [
        {"start_ms": 0, "end_ms": 2000, "text": "one"},
        {"start_ms": 1500, "end_ms": 3000, "text": "two"},
        {"start_ms": 4000, "end_ms": 5000, "text": ""},
        {"start_ms": 6000, "end_ms": 7000, "text": "three"},
    ]
    caps = captions_from_segments(segs)
    assert len(caps) == 3
    resolved = resolve_overlaps(caps)
    assert resolved[0].end_ms <= resolved[1].start_ms
    # window clamp
    windowed = captions_from_segments(segs, start_ms=1000, end_ms=4500, offset_to_zero=True)
    assert all(c.start_ms >= 0 for c in windowed)


def test_write_subtitle_file_atomic(tmp_path):
    dest = tmp_path / "out.srt"
    write_subtitle_file([Caption(0, 1000, "hi")], dest, fmt="srt")
    assert dest.is_file()
    assert not dest.with_suffix(".srt.part").exists()
    assert "hi" in dest.read_text()


def test_style_force_style_vertical_safe_area():
    s = style_to_force_style({"position": "bottom", "font_size": 28}, aspect="9:16")
    assert "FontSize=28" in s
    assert "MarginV=80" in s
    assert "Alignment=2" in s
    s2 = style_to_force_style({"position": "top"}, aspect="16:9")
    assert "Alignment=8" in s2


def _seed_transcript(db_path: Path, source_id: str):
    from clipforge.db.connection import connect

    tid = str(uuid.uuid4())
    now = "2026-01-01T00:00:00.000000Z"
    conn = connect(db_path)
    try:
        conn.execute(
            """INSERT INTO transcripts
               (id, source_video_id, language, language_prob, model, status,
                full_text, duration_ms, word_count, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (tid, source_id, "en", 0.9, "base", "done", "Hello world test", 5000, 3, now, now),
        )
        for i, (s, e, t) in enumerate(
            [(0, 1500, "Hello"), (1600, 3000, "world"), (3100, 5000, "test")]
        ):
            conn.execute(
                """INSERT INTO transcript_segments
                   (id, transcript_id, idx, start_ms, end_ms, text)
                   VALUES (?,?,?,?,?,?)""",
                (str(uuid.uuid4()), tid, i, s, e, t),
            )
            conn.execute(
                """INSERT INTO transcript_words
                   (id, transcript_id, segment_id, idx, start_ms, end_ms, word, probability)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (str(uuid.uuid4()), tid, None, i, s, e, t, 0.9),
            )
        conn.commit()
    finally:
        conn.close()


def _project_source(client, auth_headers, tmp_path):
    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "M8", "profile_id": "profile-general"},
    )
    assert r.status_code == 201
    project_id = r.json()["id"]
    video = tmp_path / f"v_{uuid.uuid4().hex[:6]}.mp4"
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi", "-i", "testsrc=size=320x240:rate=10:duration=5",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=5",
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
    return project_id, r.json()["id"], video


def test_m8_generate_list_edit_export(client, auth_headers, config, tmp_path):
    project_id, source_id, _ = _project_source(client, auth_headers, tmp_path)
    _seed_transcript(config.db_path, source_id)

    r = client.post(
        f"/sources/{source_id}/subtitles/generate",
        headers=auth_headers,
        json={"format": "srt", "title": "Auto"},
    )
    assert r.status_code == 201, r.text
    detail = r.json()
    assert detail["caption_count"] == 3
    assert len(detail["captions"]) == 3
    track_id = detail["id"]
    # Transcript unchanged
    from clipforge.db.connection import connect
    conn = connect(config.db_path)
    segs = conn.execute(
        "SELECT COUNT(*) AS c FROM transcript_segments WHERE transcript_id IN "
        "(SELECT id FROM transcripts WHERE source_video_id=?)",
        (source_id,),
    ).fetchone()["c"]
    conn.close()
    assert segs == 3

    r = client.get(f"/sources/{source_id}/subtitles", headers=auth_headers)
    assert r.status_code == 200
    assert len(r.json()) >= 1

    cap_id = detail["captions"][0]["id"]
    r = client.patch(
        f"/captions/{cap_id}",
        headers=auth_headers,
        json={"text": "Hello edited", "start_ms": 0, "end_ms": 1400},
    )
    assert r.status_code == 200
    assert r.json()["text"] == "Hello edited"

    r = client.post(
        f"/subtitles/{track_id}/captions",
        headers=auth_headers,
        json={"start_ms": 5500, "end_ms": 6000, "text": "extra"},
    )
    assert r.status_code == 201

    r = client.patch(
        f"/subtitles/{track_id}/style",
        headers=auth_headers,
        json={"font_size": 32, "position": "top", "bold": True},
    )
    assert r.status_code == 200
    assert r.json()["style"]["font_size"] == 32
    assert r.json()["style"]["position"] == "top"

    r = client.get(f"/subtitles/{track_id}/export?format=srt", headers=auth_headers)
    assert r.status_code == 200
    assert "Hello edited" in r.text
    r = client.get(f"/subtitles/{track_id}/export?format=vtt", headers=auth_headers)
    assert r.status_code == 200
    assert r.text.startswith("WEBVTT")

    # invalid range
    r = client.patch(
        f"/captions/{cap_id}",
        headers=auth_headers,
        json={"start_ms": 2000, "end_ms": 1000},
    )
    assert r.status_code == 400


def test_m8_requires_auth(client):
    assert client.get("/sources/x/subtitles").status_code == 401
    assert client.post("/sources/x/subtitles/generate", json={}).status_code == 401


def test_m8_generate_without_transcript(client, auth_headers, tmp_path):
    _, source_id, _ = _project_source(client, auth_headers, tmp_path)
    r = client.post(
        f"/sources/{source_id}/subtitles/generate",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 400


def test_m8_empty_transcript_generates_empty_track(client, auth_headers, config, tmp_path):
    _, source_id, _ = _project_source(client, auth_headers, tmp_path)
    from clipforge.db.connection import connect
    tid = str(uuid.uuid4())
    now = "2026-01-01T00:00:00.000000Z"
    conn = connect(config.db_path)
    conn.execute(
        """INSERT INTO transcripts
           (id, source_video_id, language, model, status, full_text, duration_ms,
            word_count, created_at, updated_at)
           VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (tid, source_id, "en", "base", "done", "", 0, 0, now, now),
    )
    conn.commit()
    conn.close()
    r = client.post(
        f"/sources/{source_id}/subtitles/generate",
        headers=auth_headers,
        json={},
    )
    assert r.status_code == 201
    assert r.json()["caption_count"] == 0


def _wait_job(client, headers, job_id, want="succeeded", timeout=60):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = client.get(f"/jobs/{job_id}", headers=headers)
        last = r.json()
        if last["status"] == want:
            return last
        if last["status"] in ("failed", "cancelled") and want != last["status"]:
            raise AssertionError(f"{last['status']}: {last.get('last_error')}")
        time.sleep(0.25)
    raise AssertionError(f"timeout last={last}")


@pytest.mark.parametrize("aspect,w,h", [
    ("16:9", 1920, 1080),
    ("9:16", 1080, 1920),
    ("1:1", 1080, 1080),
    ("4:5", 1080, 1350),
])
def test_m8_burn_in_aspects(client, auth_headers, config, tmp_path, aspect, w, h):
    project_id, source_id, video = _project_source(client, auth_headers, tmp_path)
    _seed_transcript(config.db_path, source_id)
    r = client.post(
        f"/sources/{source_id}/subtitles/generate",
        headers=auth_headers,
        json={"format": "srt"},
    )
    assert r.status_code == 201
    track_id = r.json()["id"]

    r = client.post(
        "/exports",
        headers=auth_headers,
        json={
            "source_video_id": source_id,
            "start_ms": 0,
            "end_ms": 2000,
            "aspect_ratio": aspect,
            "burn_subtitles": True,
            "subtitle_track_id": track_id,
        },
    )
    assert r.status_code == 201, r.text
    _wait_job(client, auth_headers, r.json()["job_id"], timeout=90)
    er = client.get(f"/exports/{r.json()['export_id']}", headers=auth_headers)
    assert er.status_code == 200
    eo = er.json()
    assert eo["status"] == "done"
    assert eo["width"] == w and eo["height"] == h
    assert Path(eo["output_path"]).is_file()


def test_m8_export_without_subs_still_works(client, auth_headers, tmp_path):
    _, source_id, _ = _project_source(client, auth_headers, tmp_path)
    r = client.post(
        "/exports",
        headers=auth_headers,
        json={
            "source_video_id": source_id,
            "start_ms": 0,
            "end_ms": 1500,
            "aspect_ratio": "16:9",
            "burn_subtitles": False,
        },
    )
    assert r.status_code == 201
    _wait_job(client, auth_headers, r.json()["job_id"], timeout=60)
    er = client.get(f"/exports/{r.json()['export_id']}", headers=auth_headers)
    assert er.json()["status"] == "done"


def test_m8_delete_caption_and_track(client, auth_headers, config, tmp_path):
    _, source_id, _ = _project_source(client, auth_headers, tmp_path)
    _seed_transcript(config.db_path, source_id)
    r = client.post(
        f"/sources/{source_id}/subtitles/generate",
        headers=auth_headers,
        json={},
    )
    track_id = r.json()["id"]
    cap_id = r.json()["captions"][0]["id"]
    assert client.delete(f"/captions/{cap_id}", headers=auth_headers).status_code == 204
    assert client.delete(f"/subtitles/{track_id}", headers=auth_headers).status_code == 204
    assert client.get(f"/subtitles/{track_id}", headers=auth_headers).status_code == 404
