"""M2: content profiles, project CRUD, settings persistence."""

from __future__ import annotations


def test_m2_builtin_profiles_seeded(client, auth_headers):
    r = client.get("/profiles", headers=auth_headers)
    assert r.status_code == 200
    profiles = r.json()
    assert len(profiles) >= 7
    names = {p["name"] for p in profiles}
    for expected in (
        "General",
        "Gaming",
        "Podcast",
        "Interview",
        "Education",
        "Reaction",
        "Entertainment",
    ):
        assert expected in names
    assert all(p["builtin"] for p in profiles)


def test_m2_create_list_get_project(client, auth_headers):
    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "My Podcast Ep 1", "profile_id": "profile-podcast"},
    )
    assert r.status_code == 201
    project = r.json()
    assert project["title"] == "My Podcast Ep 1"
    assert project["profile_id"] == "profile-podcast"
    assert project["status"] == "active"
    project_id = project["id"]

    r = client.get("/projects", headers=auth_headers)
    assert r.status_code == 200
    ids = [p["id"] for p in r.json()]
    assert project_id in ids

    r = client.get(f"/projects/{project_id}", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["title"] == "My Podcast Ep 1"


def test_m2_update_and_soft_delete(client, auth_headers):
    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "Temp"},
    )
    project_id = r.json()["id"]

    r = client.patch(
        f"/projects/{project_id}",
        headers=auth_headers,
        json={"title": "Renamed", "profile_id": "profile-gaming"},
    )
    assert r.status_code == 200
    assert r.json()["title"] == "Renamed"
    assert r.json()["profile_id"] == "profile-gaming"

    r = client.delete(f"/projects/{project_id}", headers=auth_headers)
    assert r.status_code == 204

    r = client.get(f"/projects/{project_id}", headers=auth_headers)
    assert r.status_code == 404

    r = client.get("/projects", headers=auth_headers)
    assert project_id not in [p["id"] for p in r.json()]


def test_m2_unknown_profile_rejected(client, auth_headers):
    r = client.post(
        "/projects",
        headers=auth_headers,
        json={"title": "X", "profile_id": "does-not-exist"},
    )
    assert r.status_code == 400


def test_m2_settings_persistence(client, auth_headers):
    r = client.put(
        "/settings/ui.theme",
        headers=auth_headers,
        json={"value": {"accent": "crimson", "density": "comfortable"}},
    )
    assert r.status_code == 200
    assert r.json()["value"]["accent"] == "crimson"

    r = client.get("/settings/ui.theme", headers=auth_headers)
    assert r.status_code == 200
    assert r.json()["value"]["density"] == "comfortable"

    r = client.get("/settings", headers=auth_headers)
    assert r.status_code == 200
    assert "ui.theme" in r.json()


def test_m2_projects_require_auth(client):
    assert client.get("/projects").status_code == 401
    assert client.get("/profiles").status_code == 401
    assert client.get("/settings").status_code == 401
