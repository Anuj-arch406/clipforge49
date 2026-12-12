"""M3 ingest stages: probe, proxy, audio extract with media_chunks persistence."""

from __future__ import annotations

import logging
import uuid
from pathlib import Path

from clipforge.jobs.models import StageResult
from clipforge.jobs.stages import Stage, StageContext, STAGE_REGISTRY
from clipforge.media.ffmpeg import (
    FFmpegError,
    extract_audio_chunk,
    make_proxy,
    probe,
)
from clipforge.media.fingerprint import fingerprint_file

logger = logging.getLogger(__name__)

CHUNK_MS = 10 * 60 * 1000
OVERLAP_MS = 2000


class ProbeStage(Stage):
    name = "probe"

    def run(self, ctx: StageContext) -> StageResult:
        path = Path(ctx.params["source_path"])
        if not path.is_file():
            return StageResult(
                units_done=0, units_total=1, progress=0,
                done=False, error=f"File missing: {path}", transient=False,
            )
        try:
            info = probe(path)
            fp = fingerprint_file(path)
        except FFmpegError as exc:
            return StageResult(
                units_done=0, units_total=1, progress=0,
                done=False, error=str(exc), transient=False,
            )

        checkpoint = {
            "duration_ms": info.duration_ms,
            "width": info.width,
            "height": info.height,
            "fps": info.fps,
            "video_codec": info.video_codec,
            "audio_streams": info.audio_streams,
            "size_bytes": info.size_bytes,
            "fingerprint": fp,
        }
        source_id = ctx.params.get("source_video_id")
        if source_id and ctx.db_path:
            try:
                from clipforge.db.connection import connect
                from clipforge.projects.sources import SourceRepository
                conn = connect(ctx.db_path)
                try:
                    SourceRepository(conn).update_from_probe(source_id, checkpoint)
                finally:
                    conn.close()
            except Exception:
                logger.exception("Failed to persist probe for %s", source_id)
        return StageResult(
            units_done=1, units_total=1, progress=1.0,
            checkpoint=checkpoint, done=True,
        )


class ProxyStage(Stage):
    name = "proxy"

    def run(self, ctx: StageContext) -> StageResult:
        src = Path(ctx.params["source_path"])
        project_id = ctx.params.get("project_id", "unknown")
        source_id = ctx.params.get("source_video_id", "unknown")
        out = ctx.data_dir / "projects" / project_id / source_id / "proxy.mp4"

        if out.exists() and out.stat().st_size > 0:
            self._set_proxy(ctx, source_id, out)
            return StageResult(
                units_done=1, units_total=1, progress=1.0,
                checkpoint={"proxy_path": str(out)}, done=True,
            )

        if ctx.is_cancelled():
            return StageResult(
                units_done=0, units_total=1, progress=0,
                done=False, error="cancelled", transient=False,
            )

        try:
            make_proxy(src, out)
        except FFmpegError as exc:
            return StageResult(
                units_done=0, units_total=1, progress=0,
                done=False, error=str(exc),
                transient="timeout" in str(exc).lower(),
            )

        self._set_proxy(ctx, source_id, out)
        return StageResult(
            units_done=1, units_total=1, progress=1.0,
            checkpoint={"proxy_path": str(out)}, done=True,
        )

    def _set_proxy(self, ctx: StageContext, source_id: str, out: Path) -> None:
        if not ctx.db_path or not source_id or source_id == "unknown":
            return
        try:
            from clipforge.db.connection import connect
            from clipforge.projects.sources import SourceRepository
            conn = connect(ctx.db_path)
            try:
                SourceRepository(conn).set_proxy_path(source_id, str(out))
            finally:
                conn.close()
        except Exception:
            logger.exception("Failed to persist proxy_path for %s", source_id)


class AudioExtractStage(Stage):
    name = "audio_extract"

    def run(self, ctx: StageContext) -> StageResult:
        src = Path(ctx.params["source_path"])
        project_id = ctx.params.get("project_id", "unknown")
        source_id = ctx.params.get("source_video_id", "unknown")
        duration_ms = int(ctx.params.get("duration_ms") or ctx.checkpoint.get("duration_ms") or 0)

        if not duration_ms and ctx.checkpoint.get("duration_ms"):
            duration_ms = int(ctx.checkpoint["duration_ms"])
        if not duration_ms:
            try:
                duration_ms = probe(src).duration_ms
            except FFmpegError as exc:
                return StageResult(
                    units_done=0, units_total=1, progress=0,
                    done=False, error=str(exc), transient=False,
                )

        audio_dir = ctx.data_dir / "projects" / project_id / source_id / "audio"
        audio_dir.mkdir(parents=True, exist_ok=True)

        chunks: list[tuple[int, int, int]] = []
        start = 0
        idx = 0
        while start < duration_ms:
            end = min(start + CHUNK_MS, duration_ms)
            chunks.append((idx, start, end))
            if end >= duration_ms:
                break
            start = end - OVERLAP_MS
            idx += 1

        units_total = len(chunks) or 1
        done_idx = int(ctx.checkpoint.get("units_done", 0))
        paths = list(ctx.checkpoint.get("chunk_paths", []))

        for i, start_ms, end_ms in chunks[done_idx:]:
            if ctx.is_cancelled():
                return StageResult(
                    units_done=i, units_total=units_total,
                    progress=i / units_total,
                    checkpoint={"units_done": i, "chunk_paths": paths, "duration_ms": duration_ms},
                    done=False, error="cancelled", transient=False,
                )

            dest = audio_dir / f"chunk_{i:04d}.flac"
            if dest.exists() and dest.stat().st_size > 0:
                paths.append(str(dest))
                self._upsert_chunk(ctx.db_path, source_id, i, start_ms, end_ms, str(dest), "done")
                continue

            try:
                extract_audio_chunk(
                    src, dest,
                    start_ms=start_ms,
                    duration_ms=end_ms - start_ms,
                )
                paths.append(str(dest))
                self._upsert_chunk(ctx.db_path, source_id, i, start_ms, end_ms, str(dest), "done")
            except FFmpegError as exc:
                self._upsert_chunk(ctx.db_path, source_id, i, start_ms, end_ms, None, "failed")
                return StageResult(
                    units_done=i, units_total=units_total,
                    progress=i / units_total,
                    checkpoint={"units_done": i, "chunk_paths": paths, "duration_ms": duration_ms},
                    done=False, error=str(exc),
                    transient="timeout" in str(exc).lower(),
                )

        return StageResult(
            units_done=units_total, units_total=units_total, progress=1.0,
            checkpoint={
                "units_done": units_total,
                "chunk_paths": paths,
                "duration_ms": duration_ms,
            },
            done=True,
        )

    def _upsert_chunk(
        self,
        db_path: Path | None,
        source_id: str,
        idx: int,
        start_ms: int,
        end_ms: int,
        audio_path: str | None,
        status: str,
    ) -> None:
        if not db_path:
            return
        try:
            from clipforge.db.connection import connect
            conn = connect(db_path)
            try:
                existing = conn.execute(
                    "SELECT id FROM media_chunks WHERE source_video_id = ? AND idx = ?",
                    (source_id, idx),
                ).fetchone()
                if existing:
                    conn.execute(
                        """UPDATE media_chunks SET start_ms = ?, end_ms = ?,
                           audio_path = COALESCE(?, audio_path), status = ?
                         WHERE id = ?""",
                        (start_ms, end_ms, audio_path, status, existing[0]),
                    )
                else:
                    conn.execute(
                        """INSERT INTO media_chunks (
                            id, source_video_id, idx, start_ms, end_ms, audio_path, status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (str(uuid.uuid4()), source_id, idx, start_ms, end_ms, audio_path, status),
                    )
                conn.commit()
            finally:
                conn.close()
        except Exception:
            logger.exception("Failed to persist media_chunk idx=%s source=%s", idx, source_id)


STAGE_REGISTRY[ProbeStage.name] = ProbeStage
STAGE_REGISTRY[ProxyStage.name] = ProxyStage
STAGE_REGISTRY[AudioExtractStage.name] = AudioExtractStage
