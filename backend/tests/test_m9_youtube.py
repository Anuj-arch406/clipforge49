"""YouTube link import: validation only (no network)."""


def _project(client, auth_headers):
    r = client.post("/projects", json={"title": "yt"}, headers=auth_headers)
    assert r.status_code in (200, 201), r.text
    return r.json()["id"]


def test_youtube_requires_rights(client, auth_headers):
    pid = _project(client, auth_headers)
    r = client.post(
        f"/projects/{pid}/sources/youtube",
        json={"url": "https://youtu.be/abcdefghijk", "rights_confirmed": False},
        headers=auth_headers,
    )
    assert r.status_code == 400


def test_youtube_rejects_other_hosts(client, auth_headers):
    pid = _project(client, auth_headers)
    r = client.post(
        f"/projects/{pid}/sources/youtube",
        json={"url": "https://evil.example.com/watch?v=1", "rights_confirmed": True},
        headers=auth_headers,
    )
    assert r.status_code == 400


def test_youtube_unknown_project(client, auth_headers):
    r = client.post(
        "/projects/nope/sources/youtube",
        json={"url": "https://youtu.be/abcdefghijk", "rights_confirmed": True},
        headers=auth_headers,
    )
    assert r.status_code == 404


def test_download_not_found(client, auth_headers):
    assert client.get("/downloads/missing", headers=auth_headers).status_code == 404
