"""M7 export: aspects, dimensions, jobs, atomic writes, validation."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
import uuid
from pathlib import Path
from unittest.mock import patch

import pytest

from clipforge.media.ffmpeg import ASPECT_SIZES, FFmpegError, cut_clip


def _ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _make_video(path: Path, duration_s: float = 3.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=size=640x360:rate=25:duration={duration_s}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration_s}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    return path


def _ffprobe_dims(path: Path) -> tuple[int, int, float]:
    cmd = [
        "ffprobe", "-v", "quiet", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout)
    v = next(s for s in data["streams"] if s["codec_type"] == "video")
    dur = float(data["format"].get("duration", 0))
    return int(v["width"]), int(v["height"]), dur


def _wait_job(client, headers, job_id, want, timeout=90.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/jobs/{job_id}", headers=headers).json()
        if last["status"] == want:
            return last
        if last["status"] in ("failed", "cancelled") and want != last["status"]:
            raise AssertionError(f"{last['status']}: {last.get('last_error')}")
        time.sleep(0.3)
    raise AssertionError(f"timeout last={last}")


def _source_ready(client, auth_headers, tmp_path, *, ingest: bool = True):
    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "Export", "profile_id": "profile-general"},
    )
    project_id = r.json()["id"]
    video = _make_video(tmp_path / f"e_{uuid.uuid4().hex[:6]}.mp4")
    r = client.post(
        f"/projects/{project_id}/sources",
        headers=auth_headers,
        json={"path": str(video), "rights_confirmed": True},
    )
    source_id = r.json()["id"]
    if ingest:
        r = client.post(f"/sources/{source_id}/ingest", headers=auth_headers, json={})
        _wait_job(client, auth_headers, r.json()["job_id"], "succeeded", timeout=90)
    return source_id, project_id, video


# ---------------------------------------------------------------------------
# API validation
# ---------------------------------------------------------------------------

def test_m7_export_requires_auth(client):
    r = client.post(
        "/exports",
        json={
            "source_video_id": "x",
            "start_ms": 0,
            "end_ms": 1000,
            "aspect_ratio": "16:9",
        },
    )
    assert r.status_code == 401


def test_m7_export_invalid_timestamps(client, auth_headers, tmp_path):
    source_id, _, _ = _source_ready(client, auth_headers, tmp_path, ingest=False)
    r = client.post(
        "/exports",
        headers=auth_headers,
        json={
            "source_video_id": source_id,
            "start_ms": 5000,
            "end_ms": 1000,
            "aspect_ratio": "16:9",
        },
    )
    assert r.status_code == 400


def test_m7_export_unsupported_aspect(client, auth_headers, tmp_path):
    source_id, _, _ = _source_ready(client, auth_headers, tmp_path, ingest=False)
    r = client.post(
        "/exports",
        headers=auth_headers,
        json={
            "source_video_id": source_id,
            "start_ms": 0,
            "end_ms": 1000,
            "aspect_ratio": "21:9",
        },
    )
    assert r.status_code == 400


def test_m7_export_missing_source(client, auth_headers):
    r = client.post(
        "/exports",
        headers=auth_headers,
        json={
            "source_video_id": "00000000-0000-0000-0000-000000000000",
            "start_ms": 0,
            "end_ms": 1000,
            "aspect_ratio": "16:9",
        },
    )
    assert r.status_code == 404


def test_m7_export_job_created_and_status(client, auth_headers, tmp_path):
    source_id, project_id, _ = _source_ready(client, auth_headers, tmp_path, ingest=True)
    r = client.post(
        "/exports",
        headers=auth_headers,
        json={
            "source_video_id": source_id,
            "start_ms": 200,
            "end_ms": 1500,
            "aspect_ratio": "16:9",
        },
    )
    assert r.status_code == 201, r.text
    export_id = r.json()["export_id"]
    job_id = r.json()["job_id"]
    assert export_id and job_id

    # Pending or progressing then done
    _wait_job(client, auth_headers, job_id, "succeeded", timeout=90)
    exp = client.get(f"/exports/{export_id}", headers=auth_headers).json()
    assert exp["status"] == "done"
    assert exp["project_id"] == project_id
    assert exp["output_path"]
    assert Path(exp["output_path"]).is_file()
    assert Path(exp["output_path"]).stat().st_size > 0
    # No leftover .part
    assert not Path(exp["output_path"] + ".part").exists()


@pytest.mark.parametrize("aspect,ew,eh", [
    ("16:9", 1920, 1080),
    ("9:16", 1080, 1920),
    ("1:1", 1080, 1080),
    ("4:5", 1080, 1350),
])
def test_m7_export_aspect_dimensions(client, auth_headers, tmp_path, aspect, ew, eh):
    if not _ffmpeg_available():
        pytest.skip("ffmpeg/ffprobe not available")
    source_id, _, _ = _source_ready(client, auth_headers, tmp_path, ingest=True)
    r = client.post(
        "/exports",
        headers=auth_headers,
        json={
            "source_video_id": source_id,
            "start_ms": 300,
            "end_ms": 2000,
            "aspect_ratio": aspect,
        },
    )
    assert r.status_code == 201
    export_id = r.json()["export_id"]
    _wait_job(client, auth_headers, r.json()["job_id"], "succeeded", timeout=90)
    exp = client.get(f"/exports/{export_id}", headers=auth_headers).json()
    assert exp["status"] == "done"
    w, h, dur = _ffprobe_dims(Path(exp["output_path"]))
    assert w == ew and h == eh
    assert 1.0 <= dur <= 2.5


def test_m7_cut_clip_atomic_part_on_failure(tmp_path):
    """Failed encode must not leave a final dest; .part cleaned."""
    if not _ffmpeg_available():
        pytest.skip("ffmpeg not available")
    src = _make_video(tmp_path / "src.mp4", 1.0)
    dest = tmp_path / "out.mp4"

    def bad_run(args, timeout=None):
        # Create a .part then fail
        part = dest.with_suffix(dest.suffix + ".part")
        part.write_bytes(b"corrupt")
        from subprocess import CompletedProcess
        return CompletedProcess(args, returncode=1, stdout="", stderr="fail")

    with patch("clipforge.media.ffmpeg._run", side_effect=bad_run):
        with pytest.raises(FFmpegError):
            cut_clip(src, dest, start_ms=0, end_ms=500, aspect="16:9")

    assert not dest.exists()
    assert not dest.with_suffix(dest.suffix + ".part").exists()


def test_m7_cut_clip_real_ffmpeg_unit(tmp_path):
    """Direct cut_clip integration when ffmpeg is present."""
    if not _ffmpeg_available():
        pytest.skip("ffmpeg/ffprobe not available")
    src = _make_video(tmp_path / "src.mp4", 2.0)
    dest = tmp_path / "clip.mp4"
    cut_clip(src, dest, start_ms=200, end_ms=1200, aspect="1:1")
    assert dest.is_file() and dest.stat().st_size > 0
    assert not Path(str(dest) + ".part").exists()
    w, h, dur = _ffprobe_dims(dest)
    assert (w, h) == ASPECT_SIZES["1:1"]
    assert 0.7 <= dur <= 1.3


def test_m7_list_exports(client, auth_headers, tmp_path):
    source_id, project_id, _ = _source_ready(client, auth_headers, tmp_path, ingest=True)
    r = client.post(
        "/exports",
        headers=auth_headers,
        json={
            "source_video_id": source_id,
            "start_ms": 0,
            "end_ms": 1000,
            "aspect_ratio": "16:9",
        },
    )
    assert r.status_code == 201
    _wait_job(client, auth_headers, r.json()["job_id"], "succeeded", timeout=90)
    items = client.get(f"/projects/{project_id}/exports", headers=auth_headers).json()
    assert isinstance(items, list)
    assert any(e["source_video_id"] == source_id for e in items)


def test_m7_get_export_404(client, auth_headers):
    r = client.get(
        "/exports/00000000-0000-0000-0000-000000000000",
        headers=auth_headers,
    )
    assert r.status_code == 404
