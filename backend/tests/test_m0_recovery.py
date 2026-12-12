"""M0-B4: crash recovery resumes from checkpoint."""

from __future__ import annotations

import time
from pathlib import Path

from clipforge.db.connection import connect
from clipforge.db.migrate import migrate
from clipforge.jobs.repository import JobRepository
from clipforge.jobs.worker import Worker


def test_m0_b4_crash_recovery_resumes_from_checkpoint(tmp_path: Path):
    data = tmp_path / "recovery-data"
    data.mkdir()
    db_path = data / "app.db"
    migrate(db_path)

    counter = data / "units_done.txt"
    counter.write_text("0")

    # Create job with 6 units
    conn = connect(db_path)
    repo = JobRepository(conn)
    job = repo.create_job(
        kind="test",
        stages=["test_counting"],
        params={
            "units": 6,
            "sleep_ms": 80,
            "counter_file": str(counter),
        },
        max_attempts=3,
    )
    conn.close()

    # Start a worker, let it process a couple of units, then kill it
    worker = Worker(
        db_path=db_path,
        data_dir=data,
        worker_id="recovery-worker",
        lease_seconds=2,  # short lease
        poll_interval=0.2,
        heartbeat_interval=0.5,
    )
    worker.start()

    # Wait until some progress has been made
    deadline = time.time() + 8.0
    progress_seen = 0
    while time.time() < deadline:
        if counter.exists():
            try:
                progress_seen = int(counter.read_text().strip() or "0")
            except ValueError:
                progress_seen = 0
            if progress_seen >= 2:
                break
        time.sleep(0.1)

    assert progress_seen >= 2, "Worker did not make progress before simulated crash"

    # Simulate crash: stop worker without graceful stage completion
    worker.stop(timeout=1.0)

    # Force lease expiry by backdating lease_expires_at
    conn = connect(db_path)
    repo = JobRepository(conn)
    conn.execute(
        """
        UPDATE jobs
        SET lease_expires_at = '2000-01-01T00:00:00.000000Z',
            status = 'running'
        WHERE id = ?
        """,
        (job.id,),
    )
    # Also mark the stage as running so recovery resets it to pending
    conn.execute(
        """
        UPDATE job_stages SET status = 'running'
        WHERE job_id = ? AND status != 'done'
        """,
        (job.id,),
    )
    conn.commit()
    conn.close()

    units_before_resume = int(counter.read_text().strip())

    # New worker recovers and finishes
    worker2 = Worker(
        db_path=db_path,
        data_dir=data,
        worker_id="recovery-worker-2",
        lease_seconds=5,
        poll_interval=0.2,
        heartbeat_interval=1.0,
    )
    worker2.start()

    deadline = time.time() + 20.0
    final_status = None
    while time.time() < deadline:
        conn = connect(db_path)
        repo = JobRepository(conn)
        j = repo.get_job(job.id)
        conn.close()
        if j and j.status in ("succeeded", "failed", "cancelled"):
            final_status = j.status
            break
        time.sleep(0.2)

    worker2.stop(timeout=3.0)

    assert final_status == "succeeded", f"Expected succeeded, got {final_status}"

    units_after = int(counter.read_text().strip())
    # Total units processed across both workers must equal 6.
    # Because of checkpoint, we must NOT have re-done the early units
    # more than once in a way that exceeds 6 (counter increments per unit).
    assert units_after == 6, (
        f"Expected exactly 6 unit increments (no redo of completed work), "
        f"got {units_after} (before resume: {units_before_resume})"
    )
