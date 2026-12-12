"""M4 transcription stage using persisted media_chunks."""
from __future__ import annotations
import logging, time, uuid
from datetime import datetime, timezone
from pathlib import Path
from clipforge.db.connection import connect
from clipforge.jobs.models import StageResult
from clipforge.jobs.stages import Stage, StageContext, STAGE_REGISTRY
from clipforge.media.transcribe import DEFAULT_MODEL, Segment, TranscriptResult, Word, merge_chunk_results, transcribe_audio

logger = logging.getLogger(__name__)

def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")

class TranscribeStage(Stage):
    name = "transcribe"

    def run(self, ctx: StageContext) -> StageResult:
        source_id = ctx.params.get("source_video_id")
        project_id = ctx.params.get("project_id", "unknown")
        model_size = ctx.params.get("model", DEFAULT_MODEL)
        language = ctx.params.get("language")
        if not source_id:
            return StageResult(0, 1, 0, done=False, error="missing source_video_id", transient=False)

        chunk_rows = []
        if ctx.db_path:
            try:
                conn = connect(ctx.db_path)
                try:
                    rows = conn.execute(
                        "SELECT idx, start_ms, end_ms, audio_path, status FROM media_chunks "
                        "WHERE source_video_id = ? AND status = 'done' ORDER BY idx", (source_id,)).fetchall()
                    chunk_rows = [dict(r) for r in rows]
                finally:
                    conn.close()
            except Exception:
                logger.exception("Failed to load media_chunks")

        if not chunk_rows:
            audio_dir = ctx.data_dir / "projects" / project_id / source_id / "audio"
            if not audio_dir.is_dir() or not any(audio_dir.glob("chunk_*.flac")):
                return StageResult(0, 1, 0, done=False, error="No audio chunks; run ingest first", transient=False)
            for f in sorted(audio_dir.glob("chunk_*.flac")):
                try:
                    idx = int(f.stem.split("_")[1])
                except Exception:
                    idx = len(chunk_rows)
                logger.warning("media_chunks empty; calculated offset for %s", f.name)
                start_ms = idx * (10 * 60 * 1000 - 2000)
                chunk_rows.append({"idx": idx, "start_ms": start_ms, "end_ms": start_ms + 10*60*1000, "audio_path": str(f), "status": "done"})

        from clipforge.media import transcribe as _tr
        _tr.configure(ctx.data_dir / "models",
                      status_cb=lambda text, frac: self._phase(ctx, text, frac),
                      cancel_cb=ctx.is_cancelled)

        units_total = len(chunk_rows)
        done_idx = int(ctx.checkpoint.get("units_done", 0))
        partial = list(ctx.checkpoint.get("partial_results", []))

        for i, row in enumerate(chunk_rows):
            if i < done_idx:
                continue
            if ctx.is_cancelled():
                return StageResult(i, units_total, i/max(units_total,1),
                    checkpoint={"units_done": i, "partial_results": partial}, done=False, error="cancelled", transient=False)
            audio_path = Path(row["audio_path"]) if row.get("audio_path") else None
            if not audio_path or not audio_path.is_file():
                return StageResult(i, units_total, i/max(units_total,1),
                    checkpoint={"units_done": i, "partial_results": partial}, done=False, error=f"Chunk missing: {audio_path}", transient=False)
            try:
                def _prog(frac, _i=i):
                    self._phase(ctx, "Transcribing", None)
                    self._report(ctx, _i + frac, units_total)
                result = transcribe_audio(audio_path, model_size=model_size, language=language,
                    offset_ms=int(row["start_ms"]), cancel_check=ctx.is_cancelled, on_progress=_prog)
                partial.append({
                    "offset_ms": int(row["start_ms"]), "language": result.language, "language_prob": result.language_prob,
                    "model": result.model, "full_text": result.full_text, "duration_ms": result.duration_ms,
                    "segments": [{"start_ms": s.start_ms, "end_ms": s.end_ms, "text": s.text,
                        "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob,
                        "words": [{"start_ms": w.start_ms, "end_ms": w.end_ms, "word": w.word, "probability": w.probability} for w in s.words]
                    } for s in result.segments],
                })
            except Exception as exc:
                logger.exception("Transcription failed on %s", audio_path)
                return StageResult(i, units_total, i/max(units_total,1),
                    checkpoint={"units_done": i, "partial_results": partial}, done=False, error=str(exc),
                    transient="timeout" in str(exc).lower() or "cuda" in str(exc).lower())
            ctx.checkpoint["units_done"] = i + 1
            ctx.checkpoint["partial_results"] = partial

        reconstructed = []
        for p in partial:
            segs = [Segment(start_ms=s["start_ms"], end_ms=s["end_ms"], text=s["text"],
                avg_logprob=s.get("avg_logprob"), no_speech_prob=s.get("no_speech_prob"),
                words=[Word(**w) for w in s.get("words", [])]) for s in p["segments"]]
            reconstructed.append((p["offset_ms"], TranscriptResult(p.get("language"), p.get("language_prob"), segs, p.get("full_text",""), p.get("duration_ms",0), p.get("model", model_size))))
        merged = merge_chunk_results(reconstructed)
        try:
            self._persist(ctx.db_path, source_id, merged)
        except Exception as exc:
            return StageResult(units_total, units_total, 1.0, checkpoint={"units_done": units_total, "partial_results": partial},
                done=False, error=f"persist failed: {exc}", transient=False)
        return StageResult(units_total, units_total, 1.0,
            checkpoint={"units_done": units_total, "language": merged.language, "word_count": sum(len(s.words) for s in merged.segments), "model": merged.model}, done=True)

    def _phase(self, ctx, text: str, frac) -> None:
        """Tell the Processing page what the stage is doing right now."""
        if not ctx.db_path:
            return
        now = time.monotonic()
        if text == getattr(self, "_last_phase", None) and now - getattr(self, "_last_phase_t", 0) < 1.0:
            return
        self._last_phase, self._last_phase_t = text, now
        try:
            import json as _json
            conn = connect(ctx.db_path)
            try:
                if frac is None:
                    conn.execute("UPDATE job_stages SET checkpoint_json = ? WHERE job_id = ? AND stage = ?",
                                 (_json.dumps({"phase": text}), ctx.job_id, ctx.stage_name))
                else:
                    conn.execute("UPDATE job_stages SET checkpoint_json = ?, progress = ? WHERE job_id = ? AND stage = ?",
                                 (_json.dumps({"phase": text}), min(float(frac), 0.99), ctx.job_id, ctx.stage_name))
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass

    def _report(self, ctx, done: float, total: int) -> None:
        """Write live progress so the Processing page shows a real bar."""
        if not ctx.db_path:
            return
        now = time.monotonic()
        if now - getattr(self, "_last_report", 0) < 1.0:
            return
        self._last_report = now
        try:
            conn = connect(ctx.db_path)
            try:
                conn.execute(
                    "UPDATE job_stages SET progress = ?, units_done = ?, units_total = ? "
                    "WHERE job_id = ? AND stage = ?",
                    (min(done / max(total, 1), 0.99), int(done), total, ctx.job_id, ctx.stage_name),
                )
                conn.commit()
            finally:
                conn.close()
        except Exception:
            pass

    def _persist(self, db_path, source_id, result):
        if not db_path:
            raise RuntimeError("db_path required")
        now = _utc_now()
        conn = connect(db_path)
        try:
            existing = conn.execute("SELECT id FROM transcripts WHERE source_video_id = ?", (source_id,)).fetchone()
            word_count = sum(len(s.words) for s in result.segments)
            if existing:
                tid = existing[0]
                conn.execute("""UPDATE transcripts SET language=?, language_prob=?, model=?, status='done',
                    full_text=?, duration_ms=?, word_count=?, last_error=NULL, updated_at=? WHERE id=?""",
                    (result.language, result.language_prob, result.model, result.full_text, result.duration_ms, word_count, now, tid))
                conn.execute("DELETE FROM transcript_words WHERE transcript_id=?", (tid,))
                conn.execute("DELETE FROM transcript_segments WHERE transcript_id=?", (tid,))
            else:
                tid = str(uuid.uuid4())
                conn.execute("""INSERT INTO transcripts (id, source_video_id, language, language_prob, model, status,
                    full_text, duration_ms, word_count, created_at, updated_at) VALUES (?,?,?,?,?,'done',?,?,?,?,?)""",
                    (tid, source_id, result.language, result.language_prob, result.model, result.full_text, result.duration_ms, word_count, now, now))
            word_idx = 0
            for seg_idx, seg in enumerate(result.segments):
                sid = str(uuid.uuid4())
                conn.execute("""INSERT INTO transcript_segments (id, transcript_id, idx, start_ms, end_ms, text, avg_logprob, no_speech_prob)
                    VALUES (?,?,?,?,?,?,?,?)""", (sid, tid, seg_idx, seg.start_ms, seg.end_ms, seg.text, seg.avg_logprob, seg.no_speech_prob))
                for w in seg.words:
                    conn.execute("""INSERT INTO transcript_words (id, transcript_id, segment_id, idx, start_ms, end_ms, word, probability)
                        VALUES (?,?,?,?,?,?,?,?)""", (str(uuid.uuid4()), tid, sid, word_idx, w.start_ms, w.end_ms, w.word, w.probability))
                    word_idx += 1
            conn.commit()
        finally:
            conn.close()

STAGE_REGISTRY[TranscribeStage.name] = TranscribeStage
