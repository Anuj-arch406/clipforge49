"""M7/M8 export stage with optional subtitle burn-in."""
from __future__ import annotations
import json
import logging
import uuid
from datetime import datetime, timezone
from pathlib import Path

from clipforge.db.connection import connect
from clipforge.jobs.models import StageResult
from clipforge.jobs.stages import Stage, StageContext, STAGE_REGISTRY
from clipforge.media.ffmpeg import FFmpegError, cut_clip, write_srt, ASPECT_SIZES
from clipforge.media.subtitles import (
    format_srt,
    style_to_force_style,
    write_subtitle_file,
)

logger = logging.getLogger(__name__)


class ExportStage(Stage):
    name = "export"

    def run(self, ctx: StageContext) -> StageResult:
        source_id = ctx.params["source_video_id"]
        project_id = ctx.params["project_id"]
        start_ms, end_ms = int(ctx.params["start_ms"]), int(ctx.params["end_ms"])
        aspect = ctx.params.get("aspect_ratio", "16:9")
        burn = bool(ctx.params.get("burn_subtitles", False))
        track_id = ctx.params.get("subtitle_track_id")
        export_id = ctx.params.get("export_id") or str(uuid.uuid4())
        src_path = Path(ctx.params.get("source_path", ""))
        cut_start, cut_end = start_ms, end_ms
        remote = self._remote(ctx.db_path, source_id)
        if remote and not src_path.is_file():
            self._mark(ctx.db_path, export_id, status="rendering")
            try:
                from clipforge.remote.youtube_fast import download_section

                src_path, offset = download_section(
                    remote["url"], start_ms, end_ms,
                    ctx.data_dir / "projects" / project_id / source_id / "remote",
                )
                cut_start, cut_end = start_ms - offset, end_ms - offset
            except Exception as exc:  # noqa: BLE001
                msg = f"Could not download this part from YouTube: {exc}"[:500]
                self._mark(ctx.db_path, export_id, status="failed", error=msg)
                return StageResult(0, 1, 0, done=False, error=msg, transient=False)
        if not src_path.is_file():
            proxy = ctx.data_dir / "projects" / project_id / source_id / "proxy.mp4"
            if proxy.is_file():
                src_path = proxy
            else:
                return StageResult(0, 1, 0, done=False, error="Source and proxy missing", transient=False)
        out_dir = ctx.data_dir / "projects" / project_id / source_id / "exports"
        out_dir.mkdir(parents=True, exist_ok=True)
        out_path = out_dir / f"{export_id}_{aspect.replace(':','x')}.mp4"
        self._mark(ctx.db_path, export_id, status="rendering")
        srt_path = None
        force_style = None
        if burn and ctx.db_path:
            try:
                srt_path, force_style = self._prepare_subs(
                    ctx.db_path, source_id, track_id, out_dir / f"{export_id}.srt",
                    start_ms, end_ms, aspect,
                )
            except Exception:
                logger.exception("Subtitle prepare failed")
        if ctx.is_cancelled():
            self._mark(ctx.db_path, export_id, status="cancelled")
            return StageResult(0, 1, 0, done=False, error="cancelled", transient=False)
        try:
            cut_clip(
                src_path, out_path,
                start_ms=cut_start, end_ms=cut_end, aspect=aspect,
                burn_srt=srt_path, force_style=force_style,
            )
        except FFmpegError as exc:
            self._mark(ctx.db_path, export_id, status="failed", error=str(exc))
            return StageResult(0, 1, 0, done=False, error=str(exc), transient=False)
        w, h = ASPECT_SIZES.get(aspect, (1920, 1080))
        self._mark(ctx.db_path, export_id, status="done", output_path=str(out_path), width=w, height=h)
        return StageResult(
            1, 1, 1.0,
            checkpoint={"output_path": str(out_path), "export_id": export_id},
            done=True,
        )

    def _remote(self, db_path, source_id):
        if not db_path:
            return None
        conn = connect(db_path)
        try:
            row = conn.execute(
                "SELECT url FROM remote_sources WHERE source_video_id=?", (source_id,)
            ).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def _prepare_subs(self, db_path, source_id, track_id, dest, start_ms, end_ms, aspect):
        """Prefer editable track captions; fall back to transcript words."""
        conn = connect(db_path)
        force_style = None
        try:
            if track_id:
                row = conn.execute(
                    "SELECT style_json FROM subtitle_tracks WHERE id=?", (track_id,)
                ).fetchone()
                if row:
                    try:
                        style = json.loads(row["style_json"] or "{}")
                    except Exception:
                        style = {}
                    force_style = style_to_force_style(style, aspect=aspect)
                caps = [
                    dict(c)
                    for c in conn.execute(
                        """SELECT start_ms, end_ms, text FROM caption_entries
                           WHERE track_id=? ORDER BY idx""",
                        (track_id,),
                    ).fetchall()
                ]
                # Offset to clip-local time and clamp
                from clipforge.media.subtitles import Caption, captions_from_segments

                models = captions_from_segments(caps, start_ms=start_ms, end_ms=end_ms, offset_to_zero=True)
                if models:
                    write_subtitle_file(models, dest, fmt="srt")
                    return dest, force_style
            # Fallback: word-level SRT from transcript (M7 behavior)
            row = conn.execute(
                "SELECT id FROM transcripts WHERE source_video_id=? AND status='done'",
                (source_id,),
            ).fetchone()
            if not row:
                return None, None
            words = [
                dict(w)
                for w in conn.execute(
                    """SELECT start_ms, end_ms, word FROM transcript_words
                       WHERE transcript_id=? ORDER BY idx""",
                    (row["id"],),
                ).fetchall()
            ]
        finally:
            conn.close()
        if words:
            return write_srt(words, dest, start_ms=start_ms, end_ms=end_ms), force_style
        return None, None

    def _mark(self, db_path, export_id, *, status, output_path=None, error=None, width=None, height=None):
        if not db_path:
            return
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        finished = status in ("done", "failed", "cancelled")
        conn = connect(db_path)
        try:
            conn.execute(
                """UPDATE exports SET status=?, output_path=COALESCE(?,output_path), last_error=?,
                width=COALESCE(?,width), height=COALESCE(?,height), updated_at=?,
                finished_at=CASE WHEN ? THEN ? ELSE finished_at END WHERE id=?""",
                (
                    status, output_path, error, width, height, now,
                    finished, now if finished else None, export_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()


STAGE_REGISTRY[ExportStage.name] = ExportStage
