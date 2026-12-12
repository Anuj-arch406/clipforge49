"""Transcript API (M4)."""
from __future__ import annotations
from pathlib import Path
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from clipforge.db.connection import connect
from clipforge.jobs.repository import JobRepository
from clipforge.projects.sources import SourceRepository

class StartTranscribeRequest(BaseModel):
    model: str = Field(default="base")
    language: str | None = None

class SegmentOut(BaseModel):
    id: str; idx: int; start_ms: int; end_ms: int; text: str

class WordOut(BaseModel):
    idx: int; start_ms: int; end_ms: int; word: str; probability: float | None

class TranscriptDetail(BaseModel):
    id: str; source_video_id: str; language: str | None; language_prob: float | None
    model: str; status: str; full_text: str | None; duration_ms: int | None
    word_count: int; last_error: str | None; created_at: str; updated_at: str
    segments: list[SegmentOut] = []; words: list[WordOut] = []

def create_transcripts_router(db_path: Path, data_dir: Path, auth_dep) -> APIRouter:
    router = APIRouter(tags=["transcripts"], dependencies=[Depends(auth_dep)])
    def _conn(): return connect(db_path)

    @router.post("/sources/{source_id}/transcribe", status_code=status.HTTP_201_CREATED)
    def start_transcribe(source_id: str, body: StartTranscribeRequest | None = None):
        body = body or StartTranscribeRequest()
        conn = _conn()
        try:
            src = SourceRepository(conn).get(source_id)
            if not src: raise HTTPException(404, "Source not found")
            audio_dir = Path(data_dir) / "projects" / src.project_id / src.id / "audio"
            chunks = list(audio_dir.glob("chunk_*.flac")) if audio_dir.is_dir() else []
            db_chunks = conn.execute("SELECT 1 FROM media_chunks WHERE source_video_id=? AND status='done' LIMIT 1", (source_id,)).fetchone()
            if not chunks and not db_chunks:
                raise HTTPException(400, "No audio chunks; complete ingest first")
            job = JobRepository(conn).create_job(kind="transcribe", stages=["transcribe"], project_id=src.project_id,
                params={"source_video_id": src.id, "project_id": src.project_id, "model": body.model, "language": body.language})
            return {"job_id": job.id, "model": body.model, "language": body.language}
        finally:
            conn.close()

    @router.get("/sources/{source_id}/transcript", response_model=TranscriptDetail)
    def get_transcript(source_id: str, include_words: bool = Query(default=True), include_segments: bool = Query(default=True)):
        conn = _conn()
        try:
            row = conn.execute("SELECT * FROM transcripts WHERE source_video_id=?", (source_id,)).fetchone()
            if not row: raise HTTPException(404, "Transcript not found")
            d = dict(row)
            detail = TranscriptDetail(id=d["id"], source_video_id=d["source_video_id"], language=d["language"],
                language_prob=d["language_prob"], model=d["model"], status=d["status"], full_text=d["full_text"],
                duration_ms=d["duration_ms"], word_count=d["word_count"], last_error=d["last_error"],
                created_at=d["created_at"], updated_at=d["updated_at"])
            if include_segments:
                detail.segments = [SegmentOut(**dict(s)) for s in conn.execute(
                    "SELECT id,idx,start_ms,end_ms,text FROM transcript_segments WHERE transcript_id=? ORDER BY idx", (d["id"],)).fetchall()]
            if include_words:
                detail.words = [WordOut(**dict(w)) for w in conn.execute(
                    "SELECT idx,start_ms,end_ms,word,probability FROM transcript_words WHERE transcript_id=? ORDER BY idx", (d["id"],)).fetchall()]
            return detail
        finally:
            conn.close()

    @router.get("/sources/{source_id}/transcript/search")
    def search_transcript(source_id: str, q: str = Query(min_length=1), limit: int = Query(default=50, le=200)):
        conn = _conn()
        try:
            row = conn.execute("SELECT id FROM transcripts WHERE source_video_id=?", (source_id,)).fetchone()
            if not row: raise HTTPException(404, "Transcript not found")
            segs = conn.execute("SELECT id,idx,start_ms,end_ms,text FROM transcript_segments WHERE transcript_id=? AND text LIKE ? COLLATE NOCASE ORDER BY start_ms LIMIT ?",
                (row["id"], f"%{q}%", limit)).fetchall()
            return {"query": q, "matches": [{"segment_id": s["id"], "idx": s["idx"], "start_ms": s["start_ms"], "end_ms": s["end_ms"], "text": s["text"]} for s in segs]}
        finally:
            conn.close()
    return router
