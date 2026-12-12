"""Cancel / remove stuck jobs, cancellable ffmpeg, source removal."""

import threading
import time

import pytest

from clipforge.media import ffmpeg
from clipforge.db.connection import connect
from clipforge.jobs.repository import JobRepository


def test_run_kills_process_when_cancelled():
    ffmpeg.set_cancel_check(lambda: True)
    try:
        t0 = time.time()
        with pytest.raises(ffmpeg.FFmpegError, match="cancelled"):
            ffmpeg._run(["python3", "-c", "import time; time.sleep(30)"], timeout=60)
        assert time.time() - t0 < 5
    finally:
        ffmpeg.set_cancel_check(None)


def test_run_still_returns_output():
    p = ffmpeg._run(["python3", "-c", "print('hi')"])
    assert p.returncode == 0 and p.stdout.strip() == "hi"


def _mk_job(config, status):
    conn = connect(config.db_path)
    repo = JobRepository(conn)
    job = repo.create_job(kind="ingest", stages=["probe"], params={})
    conn.execute("UPDATE jobs SET status=? WHERE id=?", (status, job.id))
    conn.commit()
    conn.close()
    return job.id


def test_cancel_stale_running_job_is_immediate(client, auth_headers, config):
    jid = _mk_job(config, "running")  # no worker is on it
    r = client.post(f"/jobs/{jid}/cancel", headers=auth_headers)
    assert r.status_code == 200 and r.json()["status"] == "cancelled"


def test_delete_job(client, auth_headers, config):
    jid = _mk_job(config, "running")
    assert client.delete(f"/jobs/{jid}", headers=auth_headers).status_code == 204
    assert client.get(f"/jobs/{jid}", headers=auth_headers).status_code == 404
    assert client.delete(f"/jobs/{jid}", headers=auth_headers).status_code == 404


def test_delete_source_removes_row_keeps_file(client, auth_headers, tmp_path):
    from tests.test_m3_ingest import _make_test_video  # type: ignore
    vid = _make_test_video(tmp_path / "v.mp4")
    pid = client.post("/projects", json={"title": "p"}, headers=auth_headers).json()["id"]
    sid = client.post(f"/projects/{pid}/sources", json={"path": str(vid), "rights_confirmed": True},
                      headers=auth_headers).json()["id"]
    assert client.delete(f"/sources/{sid}", headers=auth_headers).status_code == 204
    assert client.get(f"/sources/{sid}", headers=auth_headers).status_code == 404
    assert vid.exists()


def test_cancel_running_job_marks_cancelled_immediately(client, auth_headers, config, app):
    jid = _mk_job(config, "running")
    app.state.worker._current_job_id = jid  # pretend the worker is busy on it
    try:
        r = client.post(f"/jobs/{jid}/cancel", headers=auth_headers)
        assert r.json()["status"] == "cancelled"
        assert app.state.worker.is_cancel_requested(jid)
    finally:
        app.state.worker._current_job_id = None
        app.state.worker.clear_cancel(jid)


def test_model_already_local_needs_no_download(tmp_path):
    from clipforge.media import transcribe as tr
    d = tmp_path / "models" / "base"
    d.mkdir(parents=True)
    (d / "model.bin").write_bytes(b"x")
    tr.configure(tmp_path / "models")
    try:
        assert tr._ensure_local("base") == str(d)
    finally:
        tr.configure(None)


def test_model_download_failure_is_clear(tmp_path, monkeypatch):
    from clipforge.media import transcribe as tr
    import huggingface_hub
    def boom(*a, **k):
        raise OSError("offline")
    monkeypatch.setattr(huggingface_hub, "snapshot_download", boom)
    seen = []
    tr.configure(tmp_path / "models", status_cb=lambda t, f: seen.append(t))
    try:
        with pytest.raises(RuntimeError, match="internet"):
            tr._ensure_local("base")
        assert any("Downloading" in t for t in seen)
    finally:
        tr.configure(None)


def test_bundled_model_preferred(tmp_path, monkeypatch):
    import sys
    from clipforge.media import transcribe as tr
    d = tmp_path / "models" / "base"
    d.mkdir(parents=True)
    (d / "model.bin").write_bytes(b"x")
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    tr.configure(tmp_path / "elsewhere")
    try:
        assert tr._ensure_local("base") == str(d)
    finally:
        tr.configure(None)
