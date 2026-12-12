"""Job management endpoints."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from clipforge.db.connection import connect
from clipforge.jobs.repository import JobRepository
from clipforge.jobs.worker import Worker


class CreateJobRequest(BaseModel):
    kind: str
    stages: list[str] = Field(min_length=1)
    project_id: str | None = None
    priority: int = 0
    max_attempts: int = 3
    params: dict[str, Any] = Field(default_factory=dict)


class JobResponse(BaseModel):
    id: str
    project_id: str | None
    kind: str
    status: str
    priority: int
    attempts: int
    max_attempts: int
    run_after: str
    lease_owner: str | None
    lease_expires_at: str | None
    last_error: str | None
    params_json: str
    created_at: str
    updated_at: str
    finished_at: str | None


class StageResponse(BaseModel):
    id: str
    job_id: str
    stage: str
    ordinal: int
    status: str
    progress: float
    units_done: int
    units_total: int
    attempts: int
    checkpoint_json: str
    error: str | None
    started_at: str | None
    finished_at: str | None


def create_jobs_router(db_path: Path, worker: Worker, auth_dep) -> APIRouter:
    router = APIRouter(prefix="/jobs", tags=["jobs"], dependencies=[Depends(auth_dep)])

    def _repo():
        conn = connect(db_path)
        return JobRepository(conn), conn

    @router.post("", response_model=JobResponse, status_code=status.HTTP_201_CREATED)
    def create_job(body: CreateJobRequest):
        repo, conn = _repo()
        try:
            job = repo.create_job(
                kind=body.kind,
                stages=body.stages,
                project_id=body.project_id,
                priority=body.priority,
                max_attempts=body.max_attempts,
                params=body.params,
            )
            return JobResponse(**job.__dict__)
        finally:
            conn.close()

    @router.get("", response_model=list[JobResponse])
    def list_jobs(status_filter: str | None = None, limit: int = 50):
        repo, conn = _repo()
        try:
            jobs = repo.list_jobs(status=status_filter, limit=limit)
            return [JobResponse(**j.__dict__) for j in jobs]
        finally:
            conn.close()

    @router.get("/{job_id}", response_model=JobResponse)
    def get_job(job_id: str):
        repo, conn = _repo()
        try:
            job = repo.get_job(job_id)
            if not job:
                raise HTTPException(status_code=404, detail="Job not found")
            return JobResponse(**job.__dict__)
        finally:
            conn.close()

    @router.get("/{job_id}/stages", response_model=list[StageResponse])
    def get_stages(job_id: str):
        repo, conn = _repo()
        try:
            job = repo.get_job(job_id)
            if not job:
                raise HTTPException(status_code=404, detail="Job not found")
            stages = repo.get_stages(job_id)
            return [StageResponse(**s.__dict__) for s in stages]
        finally:
            conn.close()

    @router.post("/{job_id}/cancel", response_model=JobResponse)
    def cancel_job(job_id: str):
        repo, conn = _repo()
        try:
            job = repo.get_job(job_id)
            if not job:
                raise HTTPException(status_code=404, detail="Job not found")
            if job.status in ("succeeded", "failed", "cancelled"):
                return JobResponse(**job.__dict__)
            # Queued, or "running" but no worker is actually on it (stale after
            # a restart / crash): cancel immediately. Otherwise ask the worker,
            # which stops ffmpeg within a second.
            # Always show "cancelled" right away; the worker stops in the background.
            if worker.is_running_here(job_id):
                worker.request_cancel(job_id)
            repo.mark_cancelled(job_id)
            job = repo.get_job(job_id)
            return JobResponse(**job.__dict__)  # type: ignore[union-attr]
        finally:
            conn.close()

    @router.delete("/{job_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_job(job_id: str):
        repo, conn = _repo()
        try:
            job = repo.get_job(job_id)
            if not job:
                raise HTTPException(status_code=404, detail="Job not found")
            if job.status not in ("succeeded", "failed", "cancelled"):
                if worker.is_running_here(job_id):
                    worker.request_cancel(job_id)
                    raise HTTPException(status_code=409, detail="Job is stopping; try again in a moment")
                repo.mark_cancelled(job_id)
            conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
            conn.commit()
        finally:
            conn.close()

    return router
