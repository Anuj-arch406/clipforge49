"""M5 rule-based clip discovery."""
from __future__ import annotations
import json, logging, re, uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from clipforge.db.connection import connect

logger = logging.getLogger(__name__)
HOOK_PATTERNS = [r"\b(wait|wow|omg|oh my|no way|what the|look at|check this|here'?s the thing)\b",
    r"\b(the secret|the reason|most people|nobody talks|game changer)\b", r"\b(laughs?|laughter|haha|lol)\b"]
EMPHASIS_RE = re.compile("|".join(HOOK_PATTERNS), re.IGNORECASE)

@dataclass
class Candidate:
    start_ms: int; end_ms: int; score: float; title: str; explanation: str
    signals: dict[str, Any] = field(default_factory=dict)

def _load_words(conn, source_id):
    row = conn.execute("SELECT id FROM transcripts WHERE source_video_id=? AND status='done'", (source_id,)).fetchone()
    if not row: return []
    return [dict(w) for w in conn.execute("SELECT start_ms,end_ms,word,probability FROM transcript_words WHERE transcript_id=? ORDER BY idx", (row["id"],)).fetchall()]

def _load_segments(conn, source_id):
    row = conn.execute("SELECT id FROM transcripts WHERE source_video_id=? AND status='done'", (source_id,)).fetchone()
    if not row: return []
    return [dict(s) for s in conn.execute("SELECT start_ms,end_ms,text FROM transcript_segments WHERE transcript_id=? ORDER BY idx", (row["id"],)).fetchall()]

def discover_candidates(db_path, source_id, project_id, *, profile=None, max_candidates=20, min_ms=None, max_ms=None):
    profile = profile or {}
    weights = profile.get("weights") or {"loudness":0.3,"speech":0.3,"silence_gap":0.2,"energy":0.2}
    min_ms = min_ms or profile.get("clip_length_min_ms", 15000)
    max_ms = max_ms or profile.get("clip_length_max_ms", 60000)
    conn = connect(db_path)
    try:
        words, segments = _load_words(conn, source_id), _load_segments(conn, source_id)
        if not segments:
            return []
        from bisect import bisect_left, bisect_right
        duration = max(s["end_ms"] for s in segments)
        step = max(min_ms // 2, 5000)
        w_starts = [w["start_ms"] for w in words]
        w_ends = [w["end_ms"] for w in words]
        s_starts = [s["start_ms"] for s in segments]
        s_ends = [s["end_ms"] for s in segments]
        # gap boundaries >= 800ms: (end of segment i, start of segment i+1)
        gap_ends = sorted(segments[i]["end_ms"] for i in range(len(segments) - 1)
                          if segments[i + 1]["start_ms"] - segments[i]["end_ms"] >= 800)
        gap_starts = sorted(segments[i + 1]["start_ms"] for i in range(len(segments) - 1)
                            if segments[i + 1]["start_ms"] - segments[i]["end_ms"] >= 800)

        def near(sorted_vals, t, tol=500):
            i = bisect_right(sorted_vals, t - tol)
            return i < len(sorted_vals) and sorted_vals[i] < t + tol

        raw = []
        t = 0
        while t + min_ms <= duration:
            end = min(t + max_ms, duration)
            lo = bisect_right(s_ends, end - 1500)
            if lo < len(segments) and abs(segments[lo]["end_ms"] - end) < 1500:
                end = segments[lo]["end_ms"]
            if end - t < min_ms * 0.8:
                t += step; continue
            i0, j0 = bisect_left(w_starts, t), bisect_right(w_ends, end)
            dens = max(0, j0 - i0) / max((end-t)/1000.0, 0.001)
            speech = min(dens/3.5, 1.0)
            a = bisect_right(s_ends, t)
            b = bisect_left(s_starts, end)
            wtext = " ".join(s["text"] for s in segments[a:b])
            hooks = len(EMPHASIS_RE.findall(wtext))
            emph = min(hooks/2.0, 1.0)
            silence = 0.8 if (near(gap_ends, t) or near(gap_starts, t)) else 0.0
            energy = min((end-t)/45000.0, 1.0)
            score = weights.get("speech",0.3)*speech + weights.get("loudness",0.2)*emph + weights.get("silence_gap",0.2)*silence + weights.get("energy",0.2)*energy + 0.1*emph
            reasons = []
            if dens > 2: reasons.append(f"dense speech ({dens:.1f} wps)")
            if hooks: reasons.append(f"{hooks} emphasis/hook marker(s)")
            if silence: reasons.append("clean silence cut-in")
            if not reasons: reasons.append("continuous speech segment")
            c0, c1 = bisect_left(s_starts, t), bisect_left(s_starts, t + 5000)
            titles = [s["text"][:60] for s in segments[c0:c1] if s["text"]]
            raw.append(Candidate(t, end, round(score,4), (titles[0] if titles else f"Clip @ {t//1000}s")[:80], "; ".join(reasons),
                {"speech_density": round(dens,3), "hook_hits": hooks, "silence_cut": silence>0, "duration_ms": end-t}))
            t += step
        raw.sort(key=lambda c: c.score, reverse=True)
        selected = []
        for c in raw:
            if any(min(c.end_ms,s.end_ms)-max(c.start_ms,s.start_ms) > 0.4*min(c.end_ms-c.start_ms,s.end_ms-s.start_ms) for s in selected):
                continue
            selected.append(c)
            if len(selected) >= max_candidates: break
        return selected
    finally:
        conn.close()

def persist_candidates(db_path, source_id, project_id, candidates, profile_id=None):
    now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    conn = connect(db_path)
    try:
        conn.execute("DELETE FROM clip_candidates WHERE source_video_id=? AND status='proposed'", (source_id,))
        ids = []
        for rank, c in enumerate(candidates, 1):
            cid = str(uuid.uuid4())
            conn.execute("""INSERT INTO clip_candidates (id,source_video_id,project_id,start_ms,end_ms,score,rank,title,explanation,signals_json,status,profile_id,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,'proposed',?,?,?)""",
                (cid, source_id, project_id, c.start_ms, c.end_ms, c.score, rank, c.title, c.explanation, json.dumps(c.signals), profile_id, now, now))
            ids.append(cid)
        conn.commit()
        return ids
    finally:
        conn.close()
