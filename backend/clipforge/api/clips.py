"""Clip candidates API (M5/M6)."""
from __future__ import annotations
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from clipforge.db.connection import connect
from clipforge.jobs.repository import JobRepository
from clipforge.projects.repository import ProjectRepository
from clipforge.projects.sources import SourceRepository

class StartDiscoverRequest(BaseModel):
    max_candidates: int = Field(default=15, ge=1, le=50)
    profile_id: str | None = None

class ClipCandidateOut(BaseModel):
    id: str; source_video_id: str; project_id: str; start_ms: int; end_ms: int; score: float
    rank: int | None; title: str | None; explanation: str | None; signals_json: str
    status: str; profile_id: str | None; created_at: str; updated_at: str

class UpdateClipRequest(BaseModel):
    status: str | None = None; start_ms: int | None = None; end_ms: int | None = None; title: str | None = None

def _row(r):
    d = dict(r)
    return ClipCandidateOut(id=d["id"], source_video_id=d["source_video_id"], project_id=d["project_id"],
        start_ms=d["start_ms"], end_ms=d["end_ms"], score=d["score"], rank=d["rank"], title=d["title"],
        explanation=d["explanation"], signals_json=d["signals_json"] or "{}", status=d["status"],
        profile_id=d["profile_id"], created_at=d["created_at"], updated_at=d["updated_at"])

def create_clips_router(db_path: Path, data_dir: Path, auth_dep) -> APIRouter:
    router = APIRouter(tags=["clips"], dependencies=[Depends(auth_dep)])
    def _conn(): return connect(db_path)

    @router.post("/sources/{source_id}/discover", status_code=status.HTTP_201_CREATED)
    def start_discover(source_id: str, body: StartDiscoverRequest | None = None):
        body = body or StartDiscoverRequest()
        conn = _conn()
        try:
            src = SourceRepository(conn).get(source_id)
            if not src: raise HTTPException(404, "Source not found")
            profile_id = body.profile_id
            if not profile_id:
                proj = ProjectRepository(conn).get_project(src.project_id)
                if proj: profile_id = proj.profile_id
            job = JobRepository(conn).create_job(kind="discover", stages=["discover"], project_id=src.project_id,
                params={"source_video_id": src.id, "project_id": src.project_id, "max_candidates": body.max_candidates, "profile_id": profile_id})
            return {"job_id": job.id, "profile_id": profile_id}
        finally:
            conn.close()

    @router.get("/sources/{source_id}/clips", response_model=list[ClipCandidateOut])
    def list_source_clips(source_id: str, status_filter: str | None = Query(default=None, alias="status")):
        conn = _conn()
        try:
            q, params = "SELECT * FROM clip_candidates WHERE source_video_id=?", [source_id]
            if status_filter: q += " AND status=?"; params.append(status_filter)
            q += " ORDER BY rank NULLS LAST, score DESC"
            return [_row(r) for r in conn.execute(q, params).fetchall()]
        finally:
            conn.close()

    @router.get("/projects/{project_id}/clips", response_model=list[ClipCandidateOut])
    def list_project_clips(project_id: str, status_filter: str | None = Query(default=None, alias="status")):
        conn = _conn()
        try:
            if not ProjectRepository(conn).get_project(project_id): raise HTTPException(404, "Project not found")
            q, params = "SELECT * FROM clip_candidates WHERE project_id=?", [project_id]
            if status_filter: q += " AND status=?"; params.append(status_filter)
            q += " ORDER BY rank NULLS LAST, score DESC"
            return [_row(r) for r in conn.execute(q, params).fetchall()]
        finally:
            conn.close()

    @router.get("/clips/{clip_id}", response_model=ClipCandidateOut)
    def get_clip(clip_id: str):
        conn = _conn()
        try:
            row = conn.execute("SELECT * FROM clip_candidates WHERE id=?", (clip_id,)).fetchone()
            if not row: raise HTTPException(404, "Clip not found")
            return _row(row)
        finally:
            conn.close()

    @router.patch("/clips/{clip_id}", response_model=ClipCandidateOut)
    def update_clip(clip_id: str, body: UpdateClipRequest):
        conn = _conn()
        try:
            row = conn.execute("SELECT * FROM clip_candidates WHERE id=?", (clip_id,)).fetchone()
            if not row: raise HTTPException(404, "Clip not found")
            allowed = {"proposed","accepted","rejected","favourite","exported"}
            updates, params = [], []
            if body.status is not None:
                if body.status not in allowed: raise HTTPException(400, f"Invalid status: {body.status}")
                updates.append("status=?"); params.append(body.status)
            if body.start_ms is not None: updates.append("start_ms=?"); params.append(body.start_ms)
            if body.end_ms is not None: updates.append("end_ms=?"); params.append(body.end_ms)
            if body.title is not None: updates.append("title=?"); params.append(body.title)
            if not updates: return _row(row)
            if body.start_ms is not None and body.end_ms is not None and body.end_ms <= body.start_ms:
                raise HTTPException(400, "end_ms must be greater than start_ms")
            updates.append("updated_at=?"); params.append(datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"))
            params.append(clip_id)
            conn.execute(f"UPDATE clip_candidates SET {', '.join(updates)} WHERE id=?", params)
            conn.commit()
            return _row(conn.execute("SELECT * FROM clip_candidates WHERE id=?", (clip_id,)).fetchone())
        finally:
            conn.close()
    return router
