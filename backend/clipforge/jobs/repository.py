"""SQLite repository for jobs, stages and events."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from clipforge.jobs.models import Job, JobEvent, JobStage


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def _parse_ts(ts: str) -> datetime:
    # Accept both with and without trailing Z / fractional
    if ts.endswith("Z"):
        ts = ts[:-1] + "+00:00"
    return datetime.fromisoformat(ts)


class JobRepository:
    def __init__(self, conn: sqlite3.Connection):
        self.conn = conn

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------

    def create_job(
        self,
        *,
        kind: str,
        stages: list[str],
        project_id: str | None = None,
        priority: int = 0,
        max_attempts: int = 3,
        params: dict[str, Any] | None = None,
        run_after: str | None = None,
    ) -> Job:
        job_id = str(uuid.uuid4())
        now = _utc_now()
        run_after = run_after or now
        params_json = json.dumps(params or {})

        self.conn.execute(
            """
            INSERT INTO jobs (
                id, project_id, kind, status, priority, attempts, max_attempts,
                run_after, lease_owner, lease_expires_at, last_error, params_json,
                created_at, updated_at, finished_at
            ) VALUES (?, ?, ?, 'queued', ?, 0, ?, ?, NULL, NULL, NULL, ?, ?, ?, NULL)
            """,
            (job_id, project_id, kind, priority, max_attempts, run_after, params_json, now, now),
        )

        for ordinal, stage_name in enumerate(stages):
            stage_id = str(uuid.uuid4())
            self.conn.execute(
                """
                INSERT INTO job_stages (
                    id, job_id, stage, ordinal, status, progress,
                    units_done, units_total, attempts, checkpoint_json,
                    error, started_at, finished_at
                ) VALUES (?, ?, ?, ?, 'pending', 0.0, 0, 0, 0, '{}', NULL, NULL, NULL)
                """,
                (stage_id, job_id, stage_name, ordinal),
            )

        self.add_event(job_id, "info", f"Job created: kind={kind}")
        self.conn.commit()
        return self.get_job(job_id)  # type: ignore[return-value]

    def get_job(self, job_id: str) -> Job | None:
        row = self.conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
        return self._row_to_job(row) if row else None

    def list_jobs(self, *, status: str | None = None, limit: int = 100) -> list[Job]:
        if status:
            rows = self.conn.execute(
                "SELECT * FROM jobs WHERE status = ? ORDER BY created_at DESC LIMIT ?",
                (status, limit),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM jobs ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [self._row_to_job(r) for r in rows]

    def claim_next(self, worker_id: str, lease_seconds: int = 30) -> Job | None:
        """Atomically claim the highest-priority queued job whose run_after has passed."""
        now = datetime.now(timezone.utc)
        now_str = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        expires = (now + timedelta(seconds=lease_seconds)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )

        # SQLite does not support UPDATE ... RETURNING with a subquery in older versions
        # reliably across all builds; we use a transaction + select-for-update style.
        cur = self.conn.execute(
            """
            SELECT id FROM jobs
            WHERE status = 'queued' AND run_after <= ?
            ORDER BY priority DESC, created_at
            LIMIT 1
            """,
            (now_str,),
        )
        row = cur.fetchone()
        if not row:
            return None

        job_id = row[0]
        cur = self.conn.execute(
            """
            UPDATE jobs
            SET status = 'running',
                lease_owner = ?,
                lease_expires_at = ?,
                attempts = attempts + 1,
                updated_at = ?
            WHERE id = ? AND status = 'queued'
            """,
            (worker_id, expires, now_str, job_id),
        )
        if cur.rowcount != 1:
            # Lost the race
            self.conn.rollback()
            return None

        self.conn.commit()
        job = self.get_job(job_id)
        if job:
            self.add_event(job_id, "info", f"Claimed by {worker_id}")
        return job

    def renew_lease(self, job_id: str, worker_id: str, lease_seconds: int = 30) -> bool:
        now = datetime.now(timezone.utc)
        expires = (now + timedelta(seconds=lease_seconds)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        now_str = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        cur = self.conn.execute(
            """
            UPDATE jobs
            SET lease_expires_at = ?, updated_at = ?
            WHERE id = ? AND lease_owner = ? AND status = 'running'
            """,
            (expires, now_str, job_id, worker_id),
        )
        self.conn.commit()
        return cur.rowcount == 1

    def mark_succeeded(self, job_id: str) -> None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE jobs
            SET status = 'succeeded', finished_at = ?, updated_at = ?,
                lease_owner = NULL, lease_expires_at = NULL
            WHERE id = ?
            """,
            (now, now, job_id),
        )
        self.add_event(job_id, "info", "Job succeeded")
        self.conn.commit()

    def mark_failed(self, job_id: str, error: str) -> None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE jobs
            SET status = 'failed', last_error = ?, finished_at = ?, updated_at = ?,
                lease_owner = NULL, lease_expires_at = NULL
            WHERE id = ?
            """,
            (error, now, now, job_id),
        )
        self.add_event(job_id, "error", f"Job failed: {error}")
        self.conn.commit()

    def mark_cancelled(self, job_id: str) -> None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE jobs
            SET status = 'cancelled', finished_at = ?, updated_at = ?,
                lease_owner = NULL, lease_expires_at = NULL
            WHERE id = ?
            """,
            (now, now, job_id),
        )
        self.add_event(job_id, "info", "Job cancelled")
        self.conn.commit()

    def requeue(self, job_id: str, *, delay_seconds: int = 0, error: str | None = None) -> None:
        now = datetime.now(timezone.utc)
        run_after = (now + timedelta(seconds=delay_seconds)).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        now_str = now.strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        self.conn.execute(
            """
            UPDATE jobs
            SET status = 'queued',
                run_after = ?,
                lease_owner = NULL,
                lease_expires_at = NULL,
                last_error = COALESCE(?, last_error),
                updated_at = ?
            WHERE id = ?
            """,
            (run_after, error, now_str, job_id),
        )
        self.add_event(job_id, "info", f"Requeued (delay={delay_seconds}s)")
        self.conn.commit()

    def recover_expired_leases(self) -> list[str]:
        """Return jobs whose lease has expired from running → queued.

        Stages that were 'running' are set back to 'pending' (checkpoint kept).
        """
        now_str = _utc_now()
        rows = self.conn.execute(
            """
            SELECT id FROM jobs
            WHERE status = 'running'
              AND lease_expires_at IS NOT NULL
              AND lease_expires_at < ?
            """,
            (now_str,),
        ).fetchall()
        recovered: list[str] = []
        for row in rows:
            job_id = row[0]
            self.conn.execute(
                """
                UPDATE jobs
                SET status = 'queued',
                    lease_owner = NULL,
                    lease_expires_at = NULL,
                    updated_at = ?
                WHERE id = ?
                """,
                (now_str, job_id),
            )
            self.conn.execute(
                """
                UPDATE job_stages
                SET status = 'pending'
                WHERE job_id = ? AND status = 'running'
                """,
                (job_id,),
            )
            self.add_event(job_id, "warn", "Lease expired — recovered and requeued")
            recovered.append(job_id)
        if recovered:
            self.conn.commit()
        return recovered

    # ------------------------------------------------------------------
    # Stages
    # ------------------------------------------------------------------

    def get_stages(self, job_id: str) -> list[JobStage]:
        rows = self.conn.execute(
            "SELECT * FROM job_stages WHERE job_id = ? ORDER BY ordinal",
            (job_id,),
        ).fetchall()
        return [self._row_to_stage(r) for r in rows]

    def get_next_pending_stage(self, job_id: str) -> JobStage | None:
        row = self.conn.execute(
            """
            SELECT * FROM job_stages
            WHERE job_id = ? AND status = 'pending'
            ORDER BY ordinal LIMIT 1
            """,
            (job_id,),
        ).fetchone()
        return self._row_to_stage(row) if row else None

    def start_stage(self, stage_id: str) -> None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE job_stages
            SET status = 'running', started_at = COALESCE(started_at, ?),
                attempts = attempts + 1
            WHERE id = ?
            """,
            (now, stage_id),
        )
        self.conn.commit()

    def update_stage_progress(
        self,
        stage_id: str,
        *,
        units_done: int,
        units_total: int,
        progress: float,
        checkpoint: dict[str, Any],
    ) -> None:
        self.conn.execute(
            """
            UPDATE job_stages
            SET units_done = ?, units_total = ?, progress = ?,
                checkpoint_json = ?
            WHERE id = ?
            """,
            (units_done, units_total, progress, json.dumps(checkpoint), stage_id),
        )
        self.conn.commit()

    def complete_stage(self, stage_id: str) -> None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE job_stages
            SET status = 'done', progress = 1.0, finished_at = ?
            WHERE id = ?
            """,
            (now, stage_id),
        )
        self.conn.commit()

    def fail_stage(self, stage_id: str, error: str) -> None:
        now = _utc_now()
        self.conn.execute(
            """
            UPDATE job_stages
            SET status = 'failed', error = ?, finished_at = ?
            WHERE id = ?
            """,
            (error, now, stage_id),
        )
        self.conn.commit()

    def reset_stage_to_pending(self, stage_id: str) -> None:
        """Used on transient failure before requeue."""
        self.conn.execute(
            """
            UPDATE job_stages
            SET status = 'pending', error = NULL
            WHERE id = ?
            """,
            (stage_id,),
        )
        self.conn.commit()

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def add_event(
        self,
        job_id: str,
        level: str,
        message: str,
        data: dict[str, Any] | None = None,
    ) -> None:
        event_id = str(uuid.uuid4())
        self.conn.execute(
            """
            INSERT INTO job_events (id, job_id, ts, level, message, data_json)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                event_id,
                job_id,
                _utc_now(),
                level,
                message,
                json.dumps(data or {}),
            ),
        )
        # Caller is responsible for commit in most cases; we commit here for safety
        # on standalone event writes.
        self.conn.commit()

    def get_events(self, job_id: str, limit: int = 200) -> list[JobEvent]:
        rows = self.conn.execute(
            """
            SELECT * FROM job_events
            WHERE job_id = ?
            ORDER BY ts DESC LIMIT ?
            """,
            (job_id, limit),
        ).fetchall()
        return [self._row_to_event(r) for r in rows]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _row_to_job(row: sqlite3.Row) -> Job:
        return Job(
            id=row["id"],
            project_id=row["project_id"],
            kind=row["kind"],
            status=row["status"],
            priority=row["priority"],
            attempts=row["attempts"],
            max_attempts=row["max_attempts"],
            run_after=row["run_after"],
            lease_owner=row["lease_owner"],
            lease_expires_at=row["lease_expires_at"],
            last_error=row["last_error"],
            params_json=row["params_json"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            finished_at=row["finished_at"],
        )

    @staticmethod
    def _row_to_stage(row: sqlite3.Row) -> JobStage:
        return JobStage(
            id=row["id"],
            job_id=row["job_id"],
            stage=row["stage"],
            ordinal=row["ordinal"],
            status=row["status"],
            progress=row["progress"],
            units_done=row["units_done"],
            units_total=row["units_total"],
            attempts=row["attempts"],
            checkpoint_json=row["checkpoint_json"],
            error=row["error"],
            started_at=row["started_at"],
            finished_at=row["finished_at"],
        )

    @staticmethod
    def _row_to_event(row: sqlite3.Row) -> JobEvent:
        return JobEvent(
            id=row["id"],
            job_id=row["job_id"],
            ts=row["ts"],
            level=row["level"],
            message=row["message"],
            data_json=row["data_json"],
        )
