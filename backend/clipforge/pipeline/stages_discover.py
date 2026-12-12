"""M5 discovery stage."""
from __future__ import annotations
import json, logging
from clipforge.db.connection import connect
from clipforge.jobs.models import StageResult
from clipforge.jobs.stages import Stage, StageContext, STAGE_REGISTRY
from clipforge.pipeline.discovery import discover_candidates, persist_candidates
logger = logging.getLogger(__name__)

class DiscoverStage(Stage):
    name = "discover"
    def run(self, ctx: StageContext) -> StageResult:
        source_id, project_id = ctx.params.get("source_video_id"), ctx.params.get("project_id")
        if not source_id or not project_id:
            return StageResult(0, 1, 0, done=False, error="missing source_video_id or project_id", transient=False)
        max_c = int(ctx.params.get("max_candidates", 15))
        profile_id = ctx.params.get("profile_id")
        profile = {}
        if ctx.db_path and profile_id:
            try:
                conn = connect(ctx.db_path)
                try:
                    row = conn.execute("SELECT weights_json,clip_length_min_ms,clip_length_max_ms,signals_json FROM content_profiles WHERE id=?", (profile_id,)).fetchone()
                    if row:
                        profile = {"weights": json.loads(row["weights_json"] or "{}"), "clip_length_min_ms": row["clip_length_min_ms"],
                            "clip_length_max_ms": row["clip_length_max_ms"], "signals": json.loads(row["signals_json"] or "{}")}
                finally:
                    conn.close()
            except Exception:
                logger.exception("profile load failed")
        if ctx.is_cancelled():
            return StageResult(0, 1, 0, done=False, error="cancelled", transient=False)
        try:
            cands = discover_candidates(ctx.db_path, source_id, project_id, profile=profile, max_candidates=max_c)
            ids = persist_candidates(ctx.db_path, source_id, project_id, cands, profile_id=profile_id)
        except Exception as exc:
            return StageResult(0, 1, 0, done=False, error=str(exc), transient=False)
        return StageResult(1, 1, 1.0, checkpoint={"candidate_count": len(ids), "candidate_ids": ids}, done=True)

STAGE_REGISTRY[DiscoverStage.name] = DiscoverStage
