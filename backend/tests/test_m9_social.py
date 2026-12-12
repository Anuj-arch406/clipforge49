"""Social accounts + scheduler (no network: publishers are faked / mocked)."""

import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from clipforge.db.connection import connect
from clipforge.projects.sources import SourceRepository
from clipforge.social import instagram, youtube
from clipforge.social.scheduler import Scheduler, now_iso
from clipforge.social.youtube import SocialError


def _iso(delta_minutes: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(minutes=delta_minutes)).isoformat()


@pytest.fixture
def ready(client, auth_headers, config, tmp_path):
    """A done export + a connected (fake) YouTube account."""
    pid = client.post("/projects", json={"title": "p"}, headers=auth_headers).json()["id"]
    video = tmp_path / "clip.mp4"
    video.write_bytes(b"x" * 100)
    conn = connect(config.db_path)
    try:
        src = SourceRepository(conn).add_source(project_id=pid, path=str(video), rights_confirmed=True)
        now = now_iso()
        conn.execute(
            "INSERT INTO exports (id,source_video_id,project_id,output_path,aspect_ratio,start_ms,end_ms,"
            "status,burn_subtitles,created_at,updated_at) VALUES ('e1',?,?,?,'9:16',0,1000,'done',0,?,?)",
            (src.id, pid, str(video), now, now),
        )
        conn.execute(
            "INSERT INTO social_accounts (id,platform,display_name,external_id,token_json,created_at,updated_at)"
            " VALUES ('a1','youtube','My Channel','UC1',?,?,?)",
            (json.dumps({"refresh_token": "r"}), now, now),
        )
        conn.commit()
    finally:
        conn.close()
    return {"export_id": "e1", "account_id": "a1", "video": video}


def _post(client, auth_headers, ready, when):
    return client.post(
        "/posts",
        json={"export_id": ready["export_id"], "account_id": ready["account_id"],
              "title": "Hello", "scheduled_at": when},
        headers=auth_headers,
    )


def test_exports_listed_for_posting(client, auth_headers, ready):
    rows = client.get("/social/exports", headers=auth_headers).json()
    assert [r["id"] for r in rows] == ["e1"]
    assert client.get("/social/accounts", headers=auth_headers).json()[0]["display_name"] == "My Channel"


def test_create_post_validations(client, auth_headers, ready):
    assert _post(client, auth_headers, ready, "2030-01-01T10:00:00").status_code == 400  # no tz
    assert _post(client, auth_headers, ready, "nonsense").status_code == 400
    bad = dict(ready, export_id="missing")
    assert _post(client, auth_headers, bad, _iso(5)).status_code == 404
    ok = _post(client, auth_headers, ready, _iso(5))
    assert ok.status_code == 201
    assert client.get("/posts", headers=auth_headers).json()[0]["status"] == "pending"


def test_scheduler_publishes_due_posts_only(client, auth_headers, ready, config):
    due = _post(client, auth_headers, ready, _iso(-1)).json()["id"]
    later = _post(client, auth_headers, ready, _iso(60)).json()["id"]
    calls = []

    def fake(account, post, video):
        calls.append(post["id"])
        return "https://youtube.com/watch?v=abc"

    sched = Scheduler(config.db_path, publishers={"youtube": fake})
    assert sched.tick() == 1
    posts = {p["id"]: p for p in client.get("/posts", headers=auth_headers).json()}
    assert posts[due]["status"] == "published"
    assert posts[due]["result_url"].endswith("abc")
    assert posts[later]["status"] == "pending"
    assert calls == [due]
    assert sched.tick() == 0  # nothing published twice


def test_failed_post_can_retry_or_cancel(client, auth_headers, ready, config):
    pid = _post(client, auth_headers, ready, _iso(-1)).json()["id"]

    def boom(account, post, video):
        raise SocialError("quota exceeded")

    Scheduler(config.db_path, publishers={"youtube": boom}).tick()
    post = client.get("/posts", headers=auth_headers).json()[0]
    assert post["status"] == "failed" and "quota" in post["last_error"]
    assert client.post(f"/posts/{pid}/cancel", headers=auth_headers).status_code == 200
    assert client.post(f"/posts/{pid}/cancel", headers=auth_headers).status_code == 409


def test_missing_export_file_fails_cleanly(client, auth_headers, ready, config):
    _post(client, auth_headers, ready, _iso(-1))
    ready["video"].unlink()
    sched = Scheduler(config.db_path)  # real publishers, file is gone
    sched.tick()
    post = client.get("/posts", headers=auth_headers).json()[0]
    assert post["status"] == "failed"


def test_youtube_connect_needs_keys(client, auth_headers):
    assert client.post("/social/youtube/connect", headers=auth_headers).status_code == 400
    cfg = client.get("/social/youtube/config", headers=auth_headers).json()
    assert cfg["configured"] is False and cfg["redirect_uri"].startswith("http://127.0.0.1:")


def test_oauth_callback_rejects_unknown_state(client):
    r = client.get("/oauth/youtube/callback?code=x&state=bogus")
    assert r.status_code == 400


def test_instagram_connect_rejects_bad_token(client, auth_headers, monkeypatch):
    def fail(*a, **k):
        raise SocialError("Checking Instagram account failed (400): bad token")

    monkeypatch.setattr(instagram, "verify_account", fail)
    r = client.post("/social/instagram/connect",
                    json={"ig_user_id": "123456", "access_token": "x" * 20}, headers=auth_headers)
    assert r.status_code == 400 and "bad token" in r.text


# ---- connector units with a mocked HTTP transport -------------------------

def test_youtube_upload_flow(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"abc")
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, str(req.url).split("?")[0]))
        if req.method == "POST":
            return httpx.Response(200, headers={"Location": "https://upload.example/session"})
        return httpx.Response(200, json={"id": "VID123"})

    c = httpx.Client(transport=httpx.MockTransport(handler))
    url = youtube.upload_video("tok", video, "T", "D", "unlisted", client=c)
    assert url == "https://www.youtube.com/watch?v=VID123"
    assert [m for m, _ in seen] == ["POST", "PUT"]


def test_youtube_upload_error_message(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"abc")
    c = httpx.Client(transport=httpx.MockTransport(
        lambda r: httpx.Response(403, json={"error": {"message": "quotaExceeded"}})))
    with pytest.raises(SocialError, match="quotaExceeded"):
        youtube.upload_video("tok", video, "T", "D", client=c)


def test_instagram_publish_flow(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"abc")

    def handler(req: httpx.Request) -> httpx.Response:
        u = str(req.url)
        if u.endswith("/media") and req.method == "POST":
            return httpx.Response(200, json={"id": "C1", "uri": "https://rupload.example/x"})
        if "rupload.example" in u:
            return httpx.Response(200, json={"success": True})
        if u.endswith("/media_publish"):
            return httpx.Response(200, json={"id": "M1"})
        if "/C1" in u:
            return httpx.Response(200, json={"status_code": "FINISHED"})
        if "/M1" in u:
            return httpx.Response(200, json={"permalink": "https://instagram.com/reel/abc"})
        return httpx.Response(404, json={"error": {"message": "unexpected " + u}})

    c = httpx.Client(transport=httpx.MockTransport(handler))
    link = instagram.publish_reel("123", "tok", video, "cap", client=c, poll_seconds=0)
    assert link == "https://instagram.com/reel/abc"


# ---- YouTube-native scheduling (works with the PC off) ---------------------

def test_native_schedule_validation(client, auth_headers, ready, config):
    base = {"export_id": "e1", "account_id": "a1", "title": "T", "native_schedule": True}
    soon = client.post("/posts", json=dict(base, scheduled_at=_iso(2)), headers=auth_headers)
    assert soon.status_code == 400 and "10 minutes" in soon.text
    conn = connect(config.db_path)
    now = now_iso()
    conn.execute("INSERT INTO social_accounts (id,platform,display_name,external_id,token_json,created_at,updated_at)"
                 " VALUES ('ig1','instagram','me','1','{}',?,?)", (now, now))
    conn.commit(); conn.close()
    ig = client.post("/posts", json=dict(base, account_id="ig1", scheduled_at=_iso(120)), headers=auth_headers)
    assert ig.status_code == 400 and "YouTube" in ig.text


def test_native_post_uploads_immediately_with_publish_at(client, auth_headers, ready, config):
    r = client.post("/posts", json={"export_id": "e1", "account_id": "a1", "title": "T",
                                    "scheduled_at": _iso(180), "native_schedule": True},
                    headers=auth_headers)
    assert r.status_code == 201
    seen = {}

    def fake(account, post, video):
        seen.update(post)
        return "https://youtube.com/watch?v=zzz"

    assert Scheduler(config.db_path, publishers={"youtube": fake}).tick() == 1
    post = client.get("/posts", headers=auth_headers).json()[0]
    assert post["status"] == "published" and post["native_schedule"] == 1
    assert seen["native_schedule"] == 1


def test_non_native_future_post_waits(client, auth_headers, ready, config):
    _post(client, auth_headers, ready, _iso(180))
    assert Scheduler(config.db_path, publishers={"youtube": lambda *a: "x"}).tick() == 0


def test_youtube_upload_sends_publish_at(tmp_path):
    video = tmp_path / "v.mp4"
    video.write_bytes(b"abc")
    bodies = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            bodies.append(json.loads(req.content))
            return httpx.Response(200, headers={"Location": "https://upload.example/s"})
        return httpx.Response(200, json={"id": "V9"})

    c = httpx.Client(transport=httpx.MockTransport(handler))
    youtube.upload_video("tok", video, "T", "D", "public", client=c, publish_at="2030-01-01T10:00:00Z")
    assert bodies[0]["status"]["privacyStatus"] == "private"
    assert bodies[0]["status"]["publishAt"] == "2030-01-01T10:00:00Z"
