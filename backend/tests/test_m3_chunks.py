"""M3: media_chunks persistence."""
from __future__ import annotations
import subprocess, time
from pathlib import Path

def _vid(path, dur=2.5):
    path.parent.mkdir(parents=True, exist_ok=True)
    assert subprocess.run(["ffmpeg","-y","-f","lavfi","-i",f"testsrc=size=320x240:rate=25:duration={dur}",
        "-f","lavfi","-i",f"sine=frequency=440:duration={dur}","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest",str(path)],
        capture_output=True, timeout=60).returncode == 0
    return path

def _wait(client, h, jid, want, timeout=90):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        last = client.get(f"/jobs/{jid}", headers=h).json()
        if last["status"] == want: return last
        if last["status"] in ("failed","cancelled") and want != last["status"]:
            raise AssertionError(f"{last['status']}: {last.get('last_error')}")
        time.sleep(0.3)
    raise AssertionError(f"timeout {last}")

def test_media_chunks_persisted(client, auth_headers, tmp_path):
    r = client.post("/projects", headers=auth_headers, json={"title":"C","profile_id":"profile-general"})
    pid = r.json()["id"]
    v = _vid(tmp_path/"c.mp4")
    sid = client.post(f"/projects/{pid}/sources", headers=auth_headers, json={"path":str(v),"rights_confirmed":True}).json()["id"]
    jid = client.post(f"/sources/{sid}/ingest", headers=auth_headers, json={}).json()["job_id"]
    _wait(client, auth_headers, jid, "succeeded")
    from clipforge.db.connection import connect
    conn = connect(client.app.state.config.db_path)
    rows = conn.execute("SELECT idx,start_ms,end_ms,audio_path,status FROM media_chunks WHERE source_video_id=? ORDER BY idx",(sid,)).fetchall()
    conn.close()
    assert len(rows) >= 1
    for row in rows:
        assert row["status"]=="done" and row["end_ms"]>row["start_ms"]
        assert row["audio_path"] and Path(row["audio_path"]).is_file()
    assert rows[0]["start_ms"]==0
