"""M3: probe, proxy, audio extract, ingest job pipeline."""

from __future__ import annotations

import subprocess
import time
from pathlib import Path

import pytest


def _make_test_video(path: Path, duration_s: float = 2.0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "ffmpeg", "-y",
        "-f", "lavfi", "-i", f"testsrc=size=320x240:rate=30:duration={duration_s}",
        "-f", "lavfi", "-i", f"sine=frequency=440:duration={duration_s}",
        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
        "-shortest",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert path.exists()
    return path


def _wait_job(client, headers, job_id: str, want: str, timeout: float = 90.0):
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
        time.sleep(0.3)
    raise AssertionError(f"Timeout waiting for {want}; last={last}")


@pytest.fixture
def test_video(tmp_path: Path) -> Path:
    return _make_test_video(tmp_path / "sample.mp4", duration_s=2.0)


@pytest.fixture
def project_id(client, auth_headers) -> str:
    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "Ingest Test", "profile_id": "profile-general"},
    )
    assert r.status_code == 201
    return r.json()["id"]


def test_m3_probe_helper(test_video: Path):
    from clipforge.media.ffmpeg import probe
    info = probe(test_video)
    assert info.duration_ms >= 1500
    assert info.width == 320
    assert info.height == 240
    assert info.video_codec is not None
    assert len(info.audio_streams) >= 1


def test_m3_add_source_and_ingest(client, auth_headers, project_id, test_video, tmp_data_dir):
    r = client.post(
        f"/projects/{project_id}/sources",
        headers=auth_headers,
        json={"path": str(test_video), "rights_confirmed": True},
    )
    assert r.status_code == 201
    source = r.json()
    assert source["rights_confirmed_at"] is not None
    source_id = source["id"]

    r = client.post(
        f"/sources/{source_id}/ingest",
        headers=auth_headers,
        json={"run_proxy": True, "run_audio": True},
    )
    assert r.status_code == 201
    body = r.json()
    job_id = body["job_id"]
    assert "probe" in body["stages"]

    final = _wait_job(client, auth_headers, job_id, "succeeded", timeout=90.0)
    assert final["status"] == "succeeded"

    stages = client.get(f"/jobs/{job_id}/stages", headers=auth_headers).json()
    assert all(s["status"] == "done" for s in stages)

    proxies = list(tmp_data_dir.glob("projects/**/proxy.mp4"))
    assert len(proxies) >= 1
    assert proxies[0].stat().st_size > 0

    flacs = list(tmp_data_dir.glob("projects/**/audio/*.flac"))
    assert len(flacs) >= 1


def test_m3_ingest_requires_rights(client, auth_headers, project_id, test_video):
    r = client.post(
        f"/projects/{project_id}/sources",
        headers=auth_headers,
        json={"path": str(test_video), "rights_confirmed": False},
    )
    source_id = r.json()["id"]
    r = client.post(f"/sources/{source_id}/ingest", headers=auth_headers, json={})
    assert r.status_code == 400
    assert "rights" in r.json()["detail"].lower()


def test_m3_reject_missing_file(client, auth_headers, project_id):
    r = client.post(
        f"/projects/{project_id}/sources",
        headers=auth_headers,
        json={"path": "/nonexistent/video.mp4", "rights_confirmed": True},
    )
    assert r.status_code == 400
