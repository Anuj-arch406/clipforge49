"""Export API (M7)."""
from __future__ import annotations
import uuid
from datetime import datetime, timezone
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from clipforge.db.connection import connect
from clipforge.jobs.repository import JobRepository
from clipforge.projects.sources import SourceRepository

class StartExportRequest(BaseModel):
    candidate_id: str | None = None
    source_video_id: str
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    aspect_ratio: str = Field(default="16:9")
    burn_subtitles: bool = False
    subtitle_track_id: str | None = None

class ExportOut(BaseModel):
    id: str; candidate_id: str | None; source_video_id: str; project_id: str
    output_path: str | None; aspect_ratio: str; start_ms: int; end_ms: int
    width: int | None = None; height: int | None = None; status: str
    burn_subtitles: bool; last_error: str | None; created_at: str; updated_at: str; finished_at: str | None

def _to(row):
    d = dict(row)
    return ExportOut(id=d["id"], candidate_id=d["candidate_id"], source_video_id=d["source_video_id"],
        project_id=d["project_id"], output_path=d["output_path"], aspect_ratio=d["aspect_ratio"],
        start_ms=d["start_ms"], end_ms=d["end_ms"], width=d.get("width"), height=d.get("height"),
        status=d["status"], burn_subtitles=bool(d["burn_subtitles"]), last_error=d["last_error"],
        created_at=d["created_at"], updated_at=d["updated_at"], finished_at=d["finished_at"])

def create_exports_router(db_path: Path, data_dir: Path, auth_dep) -> APIRouter:
    router = APIRouter(tags=["exports"], dependencies=[Depends(auth_dep)])
    def _conn(): return connect(db_path)

    @router.post("/exports", status_code=status.HTTP_201_CREATED)
    def start_export(body: StartExportRequest):
        if body.end_ms <= body.start_ms: raise HTTPException(400, "end_ms must be greater than start_ms")
        if body.aspect_ratio not in ("16:9","9:16","1:1","4:5"): raise HTTPException(400, "Unsupported aspect_ratio")
        conn = _conn()
        try:
            src = SourceRepository(conn).get(body.source_video_id)
            if not src: raise HTTPException(404, "Source not found")
            export_id = str(uuid.uuid4())
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            conn.execute("""INSERT INTO exports (id,candidate_id,source_video_id,project_id,aspect_ratio,start_ms,end_ms,status,burn_subtitles,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,'pending',?,?,?)""",
                (export_id, body.candidate_id, body.source_video_id, src.project_id, body.aspect_ratio, body.start_ms, body.end_ms,
                 1 if body.burn_subtitles else 0, now, now))
            conn.commit()
            job = JobRepository(conn).create_job(kind="export", stages=["export"], project_id=src.project_id, params={
                "export_id": export_id, "candidate_id": body.candidate_id, "source_video_id": body.source_video_id,
                "project_id": src.project_id, "source_path": src.path, "start_ms": body.start_ms, "end_ms": body.end_ms,
                "aspect_ratio": body.aspect_ratio, "burn_subtitles": body.burn_subtitles,
                "subtitle_track_id": body.subtitle_track_id})
            return {"export_id": export_id, "job_id": job.id}
        finally:
            conn.close()

    @router.get("/exports/{export_id}", response_model=ExportOut)
    def get_export(export_id: str):
        conn = _conn()
        try:
            row = conn.execute("SELECT * FROM exports WHERE id=?", (export_id,)).fetchone()
            if not row: raise HTTPException(404, "Export not found")
            return _to(row)
        finally:
            conn.close()

    @router.get("/projects/{project_id}/exports", response_model=list[ExportOut])
    def list_exports(project_id: str):
        conn = _conn()
        try:
            return [_to(r) for r in conn.execute("SELECT * FROM exports WHERE project_id=? ORDER BY created_at DESC", (project_id,)).fetchall()]
        finally:
            conn.close()
    return router
