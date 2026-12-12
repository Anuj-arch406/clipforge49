"""Persistent worker loop: claim → run stages → checkpoint → recover."""

from __future__ import annotations

import json
import logging
import threading
import time
from pathlib import Path
from typing import Callable

from clipforge.db.connection import connect
from clipforge.jobs.repository import JobRepository
from clipforge.jobs.stages import StageContext, get_stage

logger = logging.getLogger(__name__)


class Worker:
    def __init__(
        self,
        *,
        db_path: Path,
        data_dir: Path,
        worker_id: str,
        lease_seconds: int = 30,
        poll_interval: float = 0.5,
        heartbeat_interval: float = 5.0,
    ):
        self.db_path = db_path
        self.data_dir = data_dir
        self.worker_id = worker_id
        self.lease_seconds = lease_seconds
        self.poll_interval = poll_interval
        self.heartbeat_interval = heartbeat_interval

        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._current_job_id: str | None = None
        self._cancel_requested: set[str] = set()
        self._lock = threading.Lock()

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="clipforge-worker", daemon=True)
        self._thread.start()
        logger.info("Worker %s started", self.worker_id)

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=timeout)
        logger.info("Worker %s stopped", self.worker_id)

    def request_cancel(self, job_id: str) -> None:
        with self._lock:
            self._cancel_requested.add(job_id)

    def is_running_here(self, job_id: str) -> bool:
        return self._current_job_id == job_id

    def is_cancel_requested(self, job_id: str) -> bool:
        with self._lock:
            return job_id in self._cancel_requested

    def clear_cancel(self, job_id: str) -> None:
        with self._lock:
            self._cancel_requested.discard(job_id)

    # ------------------------------------------------------------------
    # Recovery (called on every sidecar start)
    # ------------------------------------------------------------------

    def recover(self) -> list[str]:
        conn = connect(self.db_path)
        try:
            repo = JobRepository(conn)
            recovered = repo.recover_expired_leases()
            # Clean tmp leftovers
            tmp = self.data_dir / "tmp"
            if tmp.exists():
                for p in tmp.glob("**/*"):
                    if p.is_file() and p.suffix == ".part":
                        try:
                            p.unlink()
                        except OSError:
                            pass
            return recovered
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Main loop
    # ------------------------------------------------------------------

    def _loop(self) -> None:
        # Recover once at start
        try:
            recovered = self.recover()
            if recovered:
                logger.info("Recovered %d job(s) with expired leases", len(recovered))
        except Exception:
            logger.exception("Recovery failed")

        while not self._stop.is_set():
            try:
                claimed = self._claim_and_run()
                if not claimed:
                    self._stop.wait(self.poll_interval)
            except Exception:
                logger.exception("Worker loop error")
                self._stop.wait(1.0)

    def _claim_and_run(self) -> bool:
        conn = connect(self.db_path)
        try:
            repo = JobRepository(conn)
            job = repo.claim_next(self.worker_id, self.lease_seconds)
            if not job:
                return False

            self._current_job_id = job.id
            logger.info("Running job %s (kind=%s, attempt=%d)", job.id, job.kind, job.attempts)
            try:
                self._run_job(repo, job.id)
            finally:
                from clipforge.media.ffmpeg import set_cancel_check
                set_cancel_check(None)
            return True
        finally:
            self._current_job_id = None
            conn.close()

    def _run_job(self, repo: JobRepository, job_id: str) -> None:
        job = repo.get_job(job_id)
        if not job:
            return

        params = json.loads(job.params_json or "{}")
        last_heartbeat = time.monotonic()

        while not self._stop.is_set():
            # Heartbeat
            now = time.monotonic()
            if now - last_heartbeat >= self.heartbeat_interval:
                repo.renew_lease(job_id, self.worker_id, self.lease_seconds)
                last_heartbeat = now

            if self.is_cancel_requested(job_id):
                self._cleanup_partials(job_id, params)
                repo.mark_cancelled(job_id)
                self.clear_cancel(job_id)
                return

            stage = repo.get_next_pending_stage(job_id)
            if stage is None:
                # All stages done
                repo.mark_succeeded(job_id)
                return

            repo.start_stage(stage.id)
            repo.add_event(job_id, "info", f"Stage started: {stage.stage}")

            try:
                stage_impl = get_stage(stage.stage)
            except KeyError as exc:
                repo.fail_stage(stage.id, str(exc))
                repo.mark_failed(job_id, str(exc))
                return

            checkpoint = json.loads(stage.checkpoint_json or "{}")

            def cancel_check() -> bool:
                return self.is_cancel_requested(job_id) or self._stop.is_set()

            ctx = StageContext(
                job_id=job_id,
                stage_name=stage.stage,
                params=params,
                checkpoint=checkpoint,
                data_dir=self.data_dir,
                cancel_check=cancel_check,
                db_path=self.db_path,
            )

            from clipforge.media.ffmpeg import set_cancel_check
            set_cancel_check(cancel_check)
            try:
                result = stage_impl.run(ctx)
            except Exception as exc:
                if self.is_cancel_requested(job_id):
                    self._cleanup_partials(job_id, params)
                    repo.mark_cancelled(job_id)
                    self.clear_cancel(job_id)
                    return
                logger.exception("Stage %s crashed", stage.stage)
                result_error = str(exc)
                # Treat unexpected exceptions as transient
                repo.update_stage_progress(
                    stage.id,
                    units_done=stage.units_done,
                    units_total=stage.units_total,
                    progress=stage.progress,
                    checkpoint=checkpoint,
                )
                self._handle_stage_failure(
                    repo, job_id, stage.id, result_error, transient=True, job=job
                )
                return

            # Persist progress / checkpoint
            repo.update_stage_progress(
                stage.id,
                units_done=result.units_done,
                units_total=result.units_total,
                progress=result.progress,
                checkpoint=result.checkpoint,
            )

            if result.error and not result.done:
                # Cancellation is not a failure
                if result.error == "cancelled" or self.is_cancel_requested(job_id):
                    self._cleanup_partials(job_id, params)
                    repo.mark_cancelled(job_id)
                    self.clear_cancel(job_id)
                    return
                self._handle_stage_failure(
                    repo,
                    job_id,
                    stage.id,
                    result.error,
                    transient=result.transient,
                    job=job,
                )
                return

            if result.done:
                repo.complete_stage(stage.id)
                repo.add_event(job_id, "info", f"Stage done: {stage.stage}")
                # Continue to next stage
                continue

            # Stage returned intermediate progress without finishing.
            # For M0 test stages this should not happen (they finish in one call),
            # but we loop to be safe.
            time.sleep(0.05)

    def _handle_stage_failure(
        self,
        repo: JobRepository,
        job_id: str,
        stage_id: str,
        error: str,
        *,
        transient: bool,
        job,
    ) -> None:
        if not transient:
            repo.fail_stage(stage_id, error)
            repo.mark_failed(job_id, error)
            return

        # Transient: check attempts
        # Stage attempts were already incremented in start_stage
        stages = repo.get_stages(job_id)
        stage = next(s for s in stages if s.id == stage_id)
        if stage.attempts >= job.max_attempts:
            repo.fail_stage(stage_id, error)
            repo.mark_failed(job_id, f"max attempts exceeded: {error}")
            return

        # Reset stage to pending and requeue job with backoff
        repo.reset_stage_to_pending(stage_id)
        delay = min(2 ** stage.attempts, 60)
        repo.requeue(job_id, delay_seconds=delay, error=error)
        repo.add_event(
            job_id,
            "warn",
            f"Transient failure (attempt {stage.attempts}/{job.max_attempts}): {error}; retry in {delay}s",
        )

    def _cleanup_partials(self, job_id: str, params: dict) -> None:
        """Remove *.part files associated with the job."""
        # Generic cleanup of tmp and any counter/partial paths mentioned in params
        tmp = self.data_dir / "tmp"
        if tmp.exists():
            for p in tmp.rglob("*.part"):
                try:
                    p.unlink()
                except OSError:
                    pass
        counter = params.get("counter_file")
        if counter:
            # Do not delete the counter file itself (used by tests); only .part
            pass
