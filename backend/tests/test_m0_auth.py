"""M0-B2: health is public; everything else requires the bearer token."""

from __future__ import annotations


def test_m0_b2_health_without_token(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] in ("ok", "degraded")
    assert "version" in body
    assert body["db"] in ("ok", "error")


def test_m0_b2_protected_routes_require_token(client, auth_headers):
    # No token
    r = client.get("/system/hardware")
    assert r.status_code == 401

    # Wrong token
    r = client.get(
        "/system/hardware",
        headers={"Authorization": "Bearer wrong-token"},
    )
    assert r.status_code == 401

    # Correct token
    r = client.get("/system/hardware", headers=auth_headers)
    assert r.status_code == 200
    assert "cpu_count" in r.json()


def test_m0_b2_jobs_require_token(client, auth_headers):
    r = client.get("/jobs")
    assert r.status_code == 401

    r = client.get("/jobs", headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == []
