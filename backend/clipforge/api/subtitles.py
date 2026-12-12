"""Subtitle tracks and caption editing API (M8)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from clipforge.db.connection import connect
from clipforge.media.subtitles import format_srt, format_vtt, write_subtitle_file
from clipforge.projects.sources import SourceRepository
from clipforge.subtitles.repository import SubtitleRepository


class GenerateRequest(BaseModel):
    format: str = Field(default="srt")
    language: str | None = None
    title: str | None = None
    style: dict[str, Any] | None = None
    resolve_overlaps: bool = True


class StyleUpdate(BaseModel):
    font_family: str | None = None
    font_size: int | None = Field(default=None, ge=8, le=96)
    text_color: str | None = None
    background_color: str | None = None
    background_opacity: float | None = Field(default=None, ge=0.0, le=1.0)
    bold: bool | None = None
    outline: bool | None = None
    shadow: bool | None = None
    position: str | None = None  # top | center | bottom


class CaptionCreate(BaseModel):
    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str = Field(min_length=0, max_length=500)
    idx: int | None = None


class CaptionUpdate(BaseModel):
    start_ms: int | None = Field(default=None, ge=0)
    end_ms: int | None = Field(default=None, gt=0)
    text: str | None = Field(default=None, max_length=500)


class TrackOut(BaseModel):
    id: str
    source_video_id: str
    candidate_id: str | None
    format: str
    path: str | None
    style: dict[str, Any]
    language: str | None
    status: str
    title: str | None
    caption_count: int = 0
    created_at: str
    updated_at: str


class CaptionOut(BaseModel):
    id: str
    track_id: str
    idx: int
    start_ms: int
    end_ms: int
    text: str
    created_at: str
    updated_at: str


class TrackDetail(TrackOut):
    captions: list[CaptionOut] = []


def _style(track) -> dict:
    try:
        return json.loads(track.style_json or "{}")
    except Exception:
        return {}


def _track_out(repo: SubtitleRepository, track) -> TrackOut:
    caps = repo.list_captions(track.id)
    return TrackOut(
        id=track.id,
        source_video_id=track.source_video_id,
        candidate_id=track.candidate_id,
        format=track.format,
        path=track.path,
        style=_style(track),
        language=track.language,
        status=track.status,
        title=track.title,
        caption_count=len(caps),
        created_at=track.created_at,
        updated_at=track.updated_at,
    )


def _cap_out(c) -> CaptionOut:
    return CaptionOut(
        id=c.id,
        track_id=c.track_id,
        idx=c.idx,
        start_ms=c.start_ms,
        end_ms=c.end_ms,
        text=c.text,
        created_at=c.created_at,
        updated_at=c.updated_at,
    )


def create_subtitles_router(db_path: Path, data_dir: Path, auth_dep) -> APIRouter:
    router = APIRouter(tags=["subtitles"], dependencies=[Depends(auth_dep)])

    def _conn():
        return connect(db_path)

    @router.get("/sources/{source_id}/subtitles", response_model=list[TrackOut])
    def list_tracks(source_id: str):
        conn = _conn()
        try:
            if not SourceRepository(conn).get(source_id):
                raise HTTPException(404, "Source not found")
            repo = SubtitleRepository(conn)
            return [_track_out(repo, t) for t in repo.list_tracks(source_id)]
        finally:
            conn.close()

    @router.post(
        "/sources/{source_id}/subtitles/generate",
        response_model=TrackDetail,
        status_code=status.HTTP_201_CREATED,
    )
    def generate(source_id: str, body: GenerateRequest | None = None):
        body = body or GenerateRequest()
        if body.format not in ("srt", "vtt"):
            raise HTTPException(400, "format must be srt or vtt")
        conn = _conn()
        try:
            if not SourceRepository(conn).get(source_id):
                raise HTTPException(404, "Source not found")
            repo = SubtitleRepository(conn)
            try:
                track, entries = repo.generate_from_transcript(
                    source_video_id=source_id,
                    language=body.language,
                    fmt=body.format,
                    style=body.style,
                    title=body.title,
                    resolve_overlap=body.resolve_overlaps,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            # Persist file under project data dir
            out_dir = data_dir / "projects" / (
                SourceRepository(conn).get(source_id).project_id  # type: ignore
            ) / source_id / "subtitles"
            out_dir.mkdir(parents=True, exist_ok=True)
            dest = out_dir / f"{track.id}.{body.format}"
            write_subtitle_file(
                repo.captions_as_models(track.id), dest, fmt=body.format
            )
            track = repo.update_track_meta(track.id, path=str(dest)) or track
            detail = TrackDetail(
                **_track_out(repo, track).model_dump(),
                captions=[_cap_out(e) for e in entries],
            )
            return detail
        finally:
            conn.close()

    @router.get("/subtitles/{track_id}", response_model=TrackDetail)
    def get_track(track_id: str):
        conn = _conn()
        try:
            repo = SubtitleRepository(conn)
            track = repo.get_track(track_id)
            if not track:
                raise HTTPException(404, "Subtitle track not found")
            caps = repo.list_captions(track_id)
            return TrackDetail(
                **_track_out(repo, track).model_dump(),
                captions=[_cap_out(c) for c in caps],
            )
        finally:
            conn.close()

    @router.delete("/subtitles/{track_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_track(track_id: str):
        conn = _conn()
        try:
            repo = SubtitleRepository(conn)
            if not repo.delete_track(track_id):
                raise HTTPException(404, "Subtitle track not found")
        finally:
            conn.close()

    @router.patch("/subtitles/{track_id}/style", response_model=TrackOut)
    def update_style(track_id: str, body: StyleUpdate):
        conn = _conn()
        try:
            repo = SubtitleRepository(conn)
            style = {k: v for k, v in body.model_dump().items() if v is not None}
            if body.position is not None and body.position not in (
                "top",
                "center",
                "bottom",
            ):
                raise HTTPException(400, "position must be top, center, or bottom")
            track = repo.update_track_style(track_id, style)
            if not track:
                raise HTTPException(404, "Subtitle track not found")
            return _track_out(repo, track)
        finally:
            conn.close()

    @router.get("/subtitles/{track_id}/captions", response_model=list[CaptionOut])
    def list_captions(track_id: str):
        conn = _conn()
        try:
            repo = SubtitleRepository(conn)
            if not repo.get_track(track_id):
                raise HTTPException(404, "Subtitle track not found")
            return [_cap_out(c) for c in repo.list_captions(track_id)]
        finally:
            conn.close()

    @router.post(
        "/subtitles/{track_id}/captions",
        response_model=CaptionOut,
        status_code=status.HTTP_201_CREATED,
    )
    def add_caption(track_id: str, body: CaptionCreate):
        if body.end_ms <= body.start_ms:
            raise HTTPException(400, "end_ms must be greater than start_ms")
        conn = _conn()
        try:
            repo = SubtitleRepository(conn)
            if not repo.get_track(track_id):
                raise HTTPException(404, "Subtitle track not found")
            try:
                entry = repo.add_caption(
                    track_id,
                    start_ms=body.start_ms,
                    end_ms=body.end_ms,
                    text=body.text,
                    idx=body.idx,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            return _cap_out(entry)
        finally:
            conn.close()

    @router.patch("/captions/{caption_id}", response_model=CaptionOut)
    def update_caption(caption_id: str, body: CaptionUpdate):
        conn = _conn()
        try:
            repo = SubtitleRepository(conn)
            try:
                entry = repo.update_caption(
                    caption_id,
                    start_ms=body.start_ms,
                    end_ms=body.end_ms,
                    text=body.text,
                )
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
            if not entry:
                raise HTTPException(404, "Caption not found")
            return _cap_out(entry)
        finally:
            conn.close()

    @router.delete("/captions/{caption_id}", status_code=status.HTTP_204_NO_CONTENT)
    def delete_caption(caption_id: str):
        conn = _conn()
        try:
            repo = SubtitleRepository(conn)
            if not repo.delete_caption(caption_id):
                raise HTTPException(404, "Caption not found")
        finally:
            conn.close()

    @router.get("/subtitles/{track_id}/export")
    def export_file(
        track_id: str,
        format: str = Query(default="srt", pattern="^(srt|vtt)$"),
    ):
        conn = _conn()
        try:
            repo = SubtitleRepository(conn)
            track = repo.get_track(track_id)
            if not track:
                raise HTTPException(404, "Subtitle track not found")
            caps = repo.captions_as_models(track_id)
            body = format_vtt(caps) if format == "vtt" else format_srt(caps)
            media = "text/vtt" if format == "vtt" else "application/x-subrip"
            filename = f"{track_id}.{format}"
            return Response(
                content=body,
                media_type=media,
                headers={
                    "Content-Disposition": f'attachment; filename="{filename}"',
                },
            )
        finally:
            conn.close()

    return router
