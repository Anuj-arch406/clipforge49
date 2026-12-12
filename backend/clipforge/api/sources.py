"""Source video ingest API (M3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from clipforge.db.connection import connect
from clipforge.jobs.repository import JobRepository
from clipforge.media.ffmpeg import estimate_audio_bytes, estimate_proxy_bytes, probe, FFmpegError
from clipforge.projects.repository import ProjectRepository
from clipforge.projects.sources import SourceRepository
from clipforge.system.hardware import disk_preflight


class AddSourceRequest(BaseModel):
    path: str = Field(min_length=1)
    rights_confirmed: bool = False


class SourceResponse(BaseModel):
    id: str
    project_id: str
    path: str
    size_bytes: int
    duration_ms: int | None
    width: int | None
    height: int | None
    fps: float | None
    video_codec: str | None
    proxy_path: str | None
    rights_confirmed_at: str | None
    status: str
    last_error: str | None
    created_at: str
    updated_at: str


class StartIngestRequest(BaseModel):
    run_proxy: bool = True
    run_audio: bool = True


def create_sources_router(db_path: Path, data_dir: Path, auth_dep, cancel_hook=None) -> APIRouter:
    router = APIRouter(tags=["sources"], dependencies=[Depends(auth_dep)])

    def _conn():
        return connect(db_path)

    @router.get("/projects/{project_id}/sources", response_model=list[SourceResponse])
    def list_sources(project_id: str):
        conn = _conn()
        try:
            if not ProjectRepository(conn).get_project(project_id):
                raise HTTPException(404, "Project not found")
            sources = SourceRepository(conn).list_for_project(project_id)
            return [_to_resp(s) for s in sources]
        finally:
            conn.close()

    @router.post(
        "/projects/{project_id}/sources",
        response_model=SourceResponse,
        status_code=status.HTTP_201_CREATED,
    )
    def add_source(project_id: str, body: AddSourceRequest):
        conn = _conn()
        try:
            if not ProjectRepository(conn).get_project(project_id):
                raise HTTPException(404, "Project not found")
            path = Path(body.path)
            if not path.is_file():
                raise HTTPException(400, f"File not found: {body.path}")
            # Basic extension allow-list
            allowed = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".ts", ".mts"}
            if path.suffix.lower() not in allowed:
                raise HTTPException(400, f"Unsupported extension: {path.suffix}")

            try:
                source = SourceRepository(conn).add_source(
                    project_id=project_id,
                    path=str(path),
                    rights_confirmed=body.rights_confirmed,
                )
            except FileNotFoundError as exc:
                raise HTTPException(400, str(exc)) from exc
            return _to_resp(source)
        finally:
            conn.close()

    @router.get("/sources/{source_id}", response_model=SourceResponse)
    def get_source(source_id: str):
        conn = _conn()
        try:
            source = SourceRepository(conn).get(source_id)
            if not source:
                raise HTTPException(404, "Source not found")
            return _to_resp(source)
        finally:
            conn.close()

    @router.delete("/sources/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_source(source_id: str):
        """Remove a video from the library (never deletes the original file)."""
        import shutil

        conn = _conn()
        try:
            source = SourceRepository(conn).get(source_id)
            if not source:
                raise HTTPException(404, "Source not found")
            jobs = JobRepository(conn)
            for j in jobs.list_jobs(limit=500):
                if j.status in ("queued", "running") and source_id in (j.params_json or ""):
                    jobs.mark_cancelled(j.id)
                    if cancel_hook:
                        cancel_hook(j.id)
            conn.execute("DELETE FROM source_videos WHERE id = ?", (source_id,))
            conn.commit()
            shutil.rmtree(data_dir / "projects" / source.project_id / source_id, ignore_errors=True)
        finally:
            conn.close()

    @router.post("/sources/{source_id}/confirm-rights", response_model=SourceResponse)
    def confirm_rights(source_id: str):
        conn = _conn()
        try:
            source = SourceRepository(conn).confirm_rights(source_id)
            if not source:
                raise HTTPException(404, "Source not found")
            return _to_resp(source)
        finally:
            conn.close()

    @router.post("/sources/{source_id}/ingest", status_code=status.HTTP_201_CREATED)
    def start_ingest(source_id: str, body: StartIngestRequest | None = None):
        body = body or StartIngestRequest()
        conn = _conn()
        try:
            src_repo = SourceRepository(conn)
            source = src_repo.get(source_id)
            if not source:
                raise HTTPException(404, "Source not found")
            if not source.rights_confirmed_at:
                raise HTTPException(400, "Rights not confirmed")

            # Quick probe for duration estimate (preflight)
            try:
                info = probe(Path(source.path))
            except FFmpegError as exc:
                raise HTTPException(400, f"Probe failed: {exc}") from exc

            # Disk preflight
            needed = 0
            if body.run_proxy:
                needed += estimate_proxy_bytes(info.duration_ms)
            if body.run_audio:
                needed += estimate_audio_bytes(info.duration_ms)
            needed = int(needed * 1.2)  # margin
            ok, msg = disk_preflight(data_dir, needed)
            if not ok:
                raise HTTPException(400, msg)

            stages = ["probe"]
            if body.run_proxy:
                stages.append("proxy")
            if body.run_audio:
                stages.append("audio_extract")

            job_repo = JobRepository(conn)
            job = job_repo.create_job(
                kind="ingest",
                stages=stages,
                project_id=source.project_id,
                params={
                    "source_path": source.path,
                    "source_video_id": source.id,
                    "project_id": source.project_id,
                    "duration_ms": info.duration_ms,
                },
            )
            src_repo.set_status(source.id, "processing")
            return {
                "job_id": job.id,
                "stages": stages,
                "duration_ms": info.duration_ms,
                "estimated_disk_bytes": needed,
            }
        finally:
            conn.close()

    return router


def _to_resp(s) -> SourceResponse:
    return SourceResponse(
        id=s.id,
        project_id=s.project_id,
        path=s.path,
        size_bytes=s.size_bytes,
        duration_ms=s.duration_ms,
        width=s.width,
        height=s.height,
        fps=s.fps,
        video_codec=s.video_codec,
        proxy_path=s.proxy_path,
        rights_confirmed_at=s.rights_confirmed_at,
        status=s.status,
        last_error=s.last_error,
        created_at=s.created_at,
        updated_at=s.updated_at,
    )
