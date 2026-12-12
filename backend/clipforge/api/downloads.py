"""Download a video from a YouTube link into the local library (yt-dlp).

Only for videos the user owns or has permission to use: the request must
carry rights_confirmed=true. Download runs in a background thread; the UI
polls GET /downloads/{id}.
"""

from __future__ import annotations

import threading
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from clipforge.db.connection import connect
from clipforge.projects.repository import ProjectRepository
from clipforge.projects.sources import SourceRepository

ALLOWED_HOSTS = {"youtube.com", "www.youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com"}
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}


class YoutubeRequest(BaseModel):
    url: str = Field(min_length=5, max_length=2000)
    rights_confirmed: bool = False


def _valid_url(url: str) -> bool:
    try:
        u = urlparse(url.strip())
    except ValueError:
        return False
    return u.scheme in {"http", "https"} and (u.hostname or "").lower() in ALLOWED_HOSTS


def create_downloads_router(db_path: Path, data_dir: Path, auth_dep) -> APIRouter:
    router = APIRouter(tags=["downloads"], dependencies=[Depends(auth_dep)])
    jobs: dict[str, dict[str, Any]] = {}
    lock = threading.Lock()

    def _update(dl_id: str, **kw: Any) -> None:
        with lock:
            jobs[dl_id].update(kw)

    def _run(dl_id: str, project_id: str, url: str) -> None:
        try:
            import yt_dlp  # imported lazily so the rest of the app never depends on it

            out_dir = Path(data_dir) / "downloads" / dl_id
            out_dir.mkdir(parents=True, exist_ok=True)

            def hook(d: dict[str, Any]) -> None:
                if d.get("status") == "downloading":
                    total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
                    done = d.get("downloaded_bytes") or 0
                    if total:
                        _update(dl_id, progress=min(0.99, done / total))

            opts = {
                "format": "bv*[height<=1080]+ba/b[height<=1080]/b",
                "merge_output_format": "mp4",
                "outtmpl": str(out_dir / "%(title).80B [%(id)s].%(ext)s"),
                "restrictfilenames": True,
                "noplaylist": True,
                "quiet": True,
                "no_warnings": True,
                "retries": 5,
                "fragment_retries": 5,
                "extractor_args": {"youtube": {"player_client": ["android_vr", "ios", "tv", "web"]}},
                "progress_hooks": [hook],
            }
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])

            files = [p for p in out_dir.iterdir() if p.suffix.lower() in VIDEO_EXTS]
            if not files:
                raise RuntimeError("Download finished but no video file was found")
            video = max(files, key=lambda p: p.stat().st_size)

            conn = connect(db_path)
            try:
                source = SourceRepository(conn).add_source(
                    project_id=project_id, path=str(video), rights_confirmed=True
                )
            finally:
                conn.close()
            _update(dl_id, status="done", progress=1.0, source_id=source.id)
        except Exception as exc:  # noqa: BLE001 - report any failure to the UI
            msg = str(exc)
            if "429" in msg or "Too Many Requests" in msg:
                msg = ("YouTube is temporarily limiting downloads from your internet connection "
                       "(error 429). Wait 10-15 minutes and try again, or switch network.")
            _update(dl_id, status="failed", error=msg[:500])

    @router.post(
        "/projects/{project_id}/sources/youtube",
        status_code=status.HTTP_202_ACCEPTED,
    )
    def start_download(project_id: str, body: YoutubeRequest):
        if not body.rights_confirmed:
            raise HTTPException(400, "Confirm you own this video or have permission to use it")
        if not _valid_url(body.url):
            raise HTTPException(400, "Enter a valid youtube.com or youtu.be link")
        conn = connect(db_path)
        try:
            if not ProjectRepository(conn).get_project(project_id):
                raise HTTPException(404, "Project not found")
        finally:
            conn.close()
        dl_id = str(uuid.uuid4())
        with lock:
            jobs[dl_id] = {
                "id": dl_id,
                "project_id": project_id,
                "status": "downloading",
                "progress": 0.0,
                "source_id": None,
                "error": None,
            }
        threading.Thread(
            target=_run, args=(dl_id, project_id, body.url.strip()), daemon=True
        ).start()
        return {"id": dl_id}

    def _run_fast(dl_id: str, project_id: str, url: str) -> None:
        import shutil as _shutil
        import uuid as _uuid
        from datetime import datetime, timezone

        from clipforge.remote.youtube_fast import (
            NoCaptionsError,
            RateLimitedError,
            fetch_audio_and_transcribe_fallback,
            fetch_video_and_captions,
        )

        audio_tmp_dir = Path(data_dir) / "downloads" / f"{dl_id}_audio"
        try:
            _update(dl_id, progress=0.1)
            transcript_model = "youtube-captions"
            try:
                data = fetch_video_and_captions(url)
            except RateLimitedError:
                _update(dl_id, progress=0.15, note="Captions rate-limited (429); switching to audio-only Whisper...")
                transcript_model = "youtube-audio-whisper"
                data = fetch_audio_and_transcribe_fallback(
                    url,
                    audio_tmp_dir,
                    on_progress=lambda p, msg: _update(dl_id, progress=p, note=msg),
                )
            _update(dl_id, progress=0.92)
            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
            src_id, tid = str(_uuid.uuid4()), str(_uuid.uuid4())
            conn = connect(db_path)
            try:
                conn.execute(
                    "INSERT INTO source_videos (id,project_id,path,size_bytes,mtime_ns,fingerprint,duration_ms,"
                    "width,height,fps,video_codec,audio_streams_json,proxy_path,rights_confirmed_at,status,"
                    "last_error,created_at,updated_at) VALUES (?,?,?,0,NULL,?,?,NULL,NULL,NULL,NULL,'[]',NULL,?,"
                    "'ready',NULL,?,?)",
                    (src_id, project_id, f"youtube:{data['video_id']}", "yt:" + data["video_id"],
                     data["duration_ms"], now, now, now),
                )
                conn.execute(
                    "INSERT INTO remote_sources (source_video_id,url,video_id,title,duration_ms,caption_lang,created_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (src_id, url, data["video_id"], data["title"], data["duration_ms"], data["lang"], now),
                )
                full = " ".join(w["word"] for w in data["words"])
                conn.execute(
                    "INSERT INTO transcripts (id,source_video_id,language,language_prob,model,status,full_text,"
                    "duration_ms,word_count,created_at,updated_at) VALUES (?,?,?,NULL,?,'done',?,?,?,?,?)",
                    (tid, src_id, data["lang"], transcript_model, full, data["duration_ms"], len(data["words"]), now, now),
                )
                seg_ids = []
                for i, sg in enumerate(data["segments"]):
                    sid = str(_uuid.uuid4())
                    seg_ids.append(sid)
                    conn.execute(
                        "INSERT INTO transcript_segments (id,transcript_id,idx,start_ms,end_ms,text,avg_logprob,no_speech_prob)"
                        " VALUES (?,?,?,?,?,?,NULL,NULL)",
                        (sid, tid, i, sg["start_ms"], sg["end_ms"], sg["text"]),
                    )
                # attach each word to the segment whose start is closest below it
                import bisect

                starts = [sg["start_ms"] for sg in data["segments"]]
                rows = []
                for idx, w in enumerate(data["words"]):
                    k = max(bisect.bisect_right(starts, w["start_ms"]) - 1, 0)
                    rows.append((str(_uuid.uuid4()), tid, seg_ids[k], idx, w["start_ms"], w["end_ms"], w["word"], 1.0))
                conn.executemany(
                    "INSERT INTO transcript_words (id,transcript_id,segment_id,idx,start_ms,end_ms,word,probability)"
                    " VALUES (?,?,?,?,?,?,?,?)",
                    rows,
                )
                conn.commit()
            finally:
                conn.close()
            _update(dl_id, status="done", progress=1.0, source_id=src_id)
        except NoCaptionsError as exc:
            _update(dl_id, status="failed", error=f"NO_CAPTIONS: {exc}")
        except RateLimitedError:
            _update(dl_id, status="failed", error=(
                "RATE_LIMITED: YouTube is temporarily blocking caption downloads from your "
                "internet connection (error 429). Wait 10-15 minutes and try again, or use "
                "Download full video."))
        except Exception as exc:  # noqa: BLE001
            _update(dl_id, status="failed", error=str(exc)[:500])
        finally:
            if audio_tmp_dir.exists():
                _shutil.rmtree(audio_tmp_dir, ignore_errors=True)

    @router.post(
        "/projects/{project_id}/sources/youtube/fast",
        status_code=status.HTTP_202_ACCEPTED,
    )
    def start_fast(project_id: str, body: YoutubeRequest):
        if not body.rights_confirmed:
            raise HTTPException(400, "Confirm you own this video or have permission to use it")
        if not _valid_url(body.url):
            raise HTTPException(400, "Enter a valid youtube.com or youtu.be link")
        conn = connect(db_path)
        try:
            if not ProjectRepository(conn).get_project(project_id):
                raise HTTPException(404, "Project not found")
        finally:
            conn.close()
        dl_id = str(uuid.uuid4())
        with lock:
            jobs[dl_id] = {"id": dl_id, "project_id": project_id, "status": "downloading",
                           "progress": 0.0, "source_id": None, "error": None, "note": None}
        threading.Thread(target=_run_fast, args=(dl_id, project_id, body.url.strip()), daemon=True).start()
        return {"id": dl_id}

    @router.get("/downloads/{dl_id}")
    def get_download(dl_id: str):
        with lock:
            job = jobs.get(dl_id)
            if not job:
                raise HTTPException(404, "Download not found")
            return dict(job)

    return router
