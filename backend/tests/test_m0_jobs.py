"""M0-B3, B5, B6, B7: job lifecycle, retries, cancel, atomic claim."""

from __future__ import annotations

import time
from pathlib import Path

import pytest


def _wait_for_status(client, auth_headers, job_id: str, status: str, timeout: float = 15.0):
    deadline = time.time() + timeout
    last = None
    while time.time() < deadline:
        r = client.get(f"/jobs/{job_id}", headers=auth_headers)
        assert r.status_code == 200
        last = r.json()
        if last["status"] == status:
            return last
        time.sleep(0.15)
    raise AssertionError(f"Job {job_id} did not reach status={status!r}; last={last}")


def test_m0_b3_job_runs_to_success(client, auth_headers, tmp_data_dir: Path):
    counter = tmp_data_dir / "counter.txt"
    r = client.post(
        "/jobs",
        headers=auth_headers,
        json={
            "kind": "test",
            "stages": ["test_counting"],
            "params": {
                "units": 4,
                "sleep_ms": 20,
                "counter_file": str(counter),
            },
            "max_attempts": 3,
        },
    )
    assert r.status_code == 201
    job = r.json()
    job_id = job["id"]
    assert job["status"] == "queued"

    final = _wait_for_status(client, auth_headers, job_id, "succeeded")
    assert final["status"] == "succeeded"

    stages = client.get(f"/jobs/{job_id}/stages", headers=auth_headers).json()
    assert len(stages) == 1
    assert stages[0]["status"] == "done"
    assert stages[0]["units_done"] == 4
    assert stages[0]["units_total"] == 4
    assert stages[0]["progress"] == pytest.approx(1.0)

    # Counter should equal units
    assert counter.exists()
    assert int(counter.read_text().strip()) == 4


def test_m0_b5_transient_retry_then_success(client, auth_headers, tmp_data_dir: Path):
    r = client.post(
        "/jobs",
        headers=auth_headers,
        json={
            "kind": "test",
            "stages": ["test_counting"],
            "params": {
                "units": 2,
                "fail_times": 2,
                "sleep_ms": 10,
            },
            "max_attempts": 5,
        },
    )
    assert r.status_code == 201
    job_id = r.json()["id"]

    final = _wait_for_status(client, auth_headers, job_id, "succeeded", timeout=30.0)
    assert final["status"] == "succeeded"
    # attempts on the job includes the successful claim
    assert final["attempts"] >= 1

    stages = client.get(f"/jobs/{job_id}/stages", headers=auth_headers).json()
    assert stages[0]["status"] == "done"
    # Stage attempts should reflect the transient failures + success
    assert stages[0]["attempts"] >= 2


def test_m0_b5_deterministic_failure_no_retry(client, auth_headers):
    r = client.post(
        "/jobs",
        headers=auth_headers,
        json={
            "kind": "test",
            "stages": ["test_counting"],
            "params": {
                "units": 3,
                "fail_deterministic": True,
            },
            "max_attempts": 5,
        },
    )
    assert r.status_code == 201
    job_id = r.json()["id"]

    final = _wait_for_status(client, auth_headers, job_id, "failed", timeout=10.0)
    assert final["status"] == "failed"
    assert "deterministic" in (final["last_error"] or "").lower()
    # Should fail fast — only one attempt
    assert final["attempts"] == 1


def test_m0_b5_max_attempts_exceeded(client, auth_headers):
    r = client.post(
        "/jobs",
        headers=auth_headers,
        json={
            "kind": "test",
            "stages": ["test_counting"],
            "params": {
                "units": 1,
                "fail_times": 10,  # always transient-fail
                "sleep_ms": 5,
            },
            "max_attempts": 2,
        },
    )
    assert r.status_code == 201
    job_id = r.json()["id"]

    final = _wait_for_status(client, auth_headers, job_id, "failed", timeout=30.0)
    assert final["status"] == "failed"
    assert "max attempts" in (final["last_error"] or "").lower() or "transient" in (
        final["last_error"] or ""
    ).lower()


def test_m0_b6_cancel_running_job(client, auth_headers, tmp_data_dir: Path):
    counter = tmp_data_dir / "cancel_counter.txt"
    r = client.post(
        "/jobs",
        headers=auth_headers,
        json={
            "kind": "test",
            "stages": ["test_counting"],
            "params": {
                "units": 50,
                "sleep_ms": 100,
                "counter_file": str(counter),
            },
        },
    )
    assert r.status_code == 201
    job_id = r.json()["id"]

    # Wait until it is running
    _wait_for_status(client, auth_headers, job_id, "running", timeout=5.0)

    # Cancel
    r = client.post(f"/jobs/{job_id}/cancel", headers=auth_headers)
    assert r.status_code == 200

    final = _wait_for_status(client, auth_headers, job_id, "cancelled", timeout=10.0)
    assert final["status"] == "cancelled"


def test_m0_b7_atomic_claim(tmp_path: Path, test_token: str):
    """Two repositories cannot both successfully claim the same job."""
    from clipforge.config import Config
    from clipforge.db.connection import connect
    from clipforge.db.migrate import migrate
    from clipforge.jobs.repository import JobRepository

    data = tmp_path / "claim-data"
    data.mkdir()
    db_path = data / "app.db"
    migrate(db_path)

    conn1 = connect(db_path)
    conn2 = connect(db_path)
    try:
        repo1 = JobRepository(conn1)
        repo2 = JobRepository(conn2)

        job = repo1.create_job(kind="test", stages=["test_noop"])
        assert job.status == "queued"

        claimed1 = repo1.claim_next("worker-a", lease_seconds=30)
        claimed2 = repo2.claim_next("worker-b", lease_seconds=30)

        assert claimed1 is not None
        assert claimed1.id == job.id
        assert claimed2 is None  # second claim must fail
    finally:
        conn1.close()
        conn2.close()
