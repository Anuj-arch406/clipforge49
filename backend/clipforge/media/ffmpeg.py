"""FFmpeg / ffprobe wrappers. Arg lists only — never shell interpolation."""

from __future__ import annotations

import json
import logging
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


class FFmpegError(Exception):
    def __init__(self, message: str, *, returncode: int | None = None, stderr: str = ""):
        super().__init__(message)
        self.returncode = returncode
        self.stderr = stderr


_hook = threading.local()


def set_cancel_check(fn) -> None:
    """Register a callable (per thread) that returns True when work should stop."""
    _hook.fn = fn


def _run(args: list[str], *, timeout: float | None = 600) -> subprocess.CompletedProcess[str]:
    logger.debug("exec: %s", " ".join(args))
    try:
        proc = subprocess.Popen(
            args,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            errors="replace",
        )
    except FileNotFoundError as exc:
        raise FFmpegError(f"Executable not found: {args[0]}") from exc

    out: dict[str, str] = {}

    def _drain() -> None:
        o, e = proc.communicate()
        out["o"], out["e"] = o or "", e or ""

    t = threading.Thread(target=_drain, daemon=True)
    t.start()
    started = time.monotonic()
    check = getattr(_hook, "fn", None)
    while t.is_alive():
        t.join(0.3)
        if not t.is_alive():
            break
        if check is not None and check():
            proc.kill()
            t.join(5)
            raise FFmpegError("cancelled")
        if timeout is not None and time.monotonic() - started > timeout:
            proc.kill()
            t.join(5)
            raise FFmpegError(f"Timed out: {args[0]}")
    return subprocess.CompletedProcess(args, proc.returncode, out.get("o", ""), out.get("e", ""))


@dataclass
class ProbeResult:
    duration_ms: int
    width: int | None
    height: int | None
    fps: float | None
    video_codec: str | None
    audio_streams: list[dict[str, Any]]
    format_name: str | None
    size_bytes: int


def probe(path: Path) -> ProbeResult:
    """Run ffprobe and return structured media info."""
    path = Path(path)
    if not path.is_file():
        raise FFmpegError(f"Not a file: {path}")

    args = [
        "ffprobe",
        "-v", "error",
        "-show_format",
        "-show_streams",
        "-of", "json",
        str(path),
    ]
    proc = _run(args, timeout=60)
    if proc.returncode != 0:
        raise FFmpegError(
            f"ffprobe failed for {path.name}",
            returncode=proc.returncode,
            stderr=proc.stderr[-2000:],
        )

    data = json.loads(proc.stdout or "{}")
    fmt = data.get("format") or {}
    streams = data.get("streams") or []

    duration_s = float(fmt.get("duration") or 0)
    duration_ms = int(round(duration_s * 1000))
    size_bytes = int(fmt.get("size") or path.stat().st_size)

    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_streams = [s for s in streams if s.get("codec_type") == "audio"]

    width = height = None
    fps = None
    video_codec = None
    if video:
        width = int(video.get("width") or 0) or None
        height = int(video.get("height") or 0) or None
        video_codec = video.get("codec_name")
        rate = video.get("avg_frame_rate") or video.get("r_frame_rate") or "0/1"
        try:
            num, den = rate.split("/")
            fps = float(num) / float(den) if float(den) else None
        except (ValueError, ZeroDivisionError):
            fps = None

    return ProbeResult(
        duration_ms=duration_ms,
        width=width,
        height=height,
        fps=fps,
        video_codec=video_codec,
        audio_streams=[
            {
                "index": s.get("index"),
                "codec": s.get("codec_name"),
                "channels": s.get("channels"),
                "sample_rate": s.get("sample_rate"),
            }
            for s in audio_streams
        ],
        format_name=fmt.get("format_name"),
        size_bytes=size_bytes,
    )


def make_proxy(
    src: Path,
    dest: Path,
    *,
    height: int = 540,
    video_bitrate: str = "1500k",
) -> Path:
    """Create a low-res proxy MP4 (libx264, yuv420p, faststart)."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")

    args = [
        "ffmpeg", "-y",
        "-i", str(src),
        "-vf", f"scale=-2:{height}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-b:v", video_bitrate,
        "-c:a", "aac",
        "-b:a", "128k",
        "-movflags", "+faststart",
        "-pix_fmt", "yuv420p",
        "-f", "mp4",
        str(part),
    ]
    proc = _run(args, timeout=3600)
    if proc.returncode != 0 or not part.exists():
        if part.exists():
            part.unlink(missing_ok=True)
        raise FFmpegError(
            f"proxy encode failed for {src.name}",
            returncode=proc.returncode,
            stderr=(proc.stderr or "")[-2000:],
        )
    part.replace(dest)
    return dest


def extract_audio_chunk(
    src: Path,
    dest: Path,
    *,
    start_ms: int,
    duration_ms: int,
) -> Path:
    """Extract mono 16 kHz FLAC chunk. Atomic via .part."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")

    start_s = start_ms / 1000.0
    dur_s = duration_ms / 1000.0

    args = [
        "ffmpeg", "-y",
        "-ss", f"{start_s:.3f}",
        "-t", f"{dur_s:.3f}",
        "-i", str(src),
        "-vn",
        "-ac", "1",
        "-ar", "16000",
        "-c:a", "flac",
        "-f", "flac",
        str(part),
    ]
    proc = _run(args, timeout=600)
    if proc.returncode != 0 or not part.exists():
        if part.exists():
            part.unlink(missing_ok=True)
        raise FFmpegError(
            f"audio extract failed ({start_ms}-{start_ms + duration_ms}ms)",
            returncode=proc.returncode,
            stderr=(proc.stderr or "")[-2000:],
        )
    part.replace(dest)
    return dest


def estimate_proxy_bytes(duration_ms: int, *, bitrate_kbps: int = 1500) -> int:
    """Rough proxy size estimate for preflight."""
    return int((duration_ms / 1000.0) * bitrate_kbps * 1000 / 8)


def estimate_audio_bytes(duration_ms: int) -> int:
    """Rough FLAC mono 16kHz size (~100–200 kbps effective)."""
    return int((duration_ms / 1000.0) * 160000 / 8)


ASPECT_SIZES = {
    "16:9": (1920, 1080),
    "9:16": (1080, 1920),
    "1:1": (1080, 1080),
    "4:5": (1080, 1350),
}


def cut_clip(
    src: Path,
    dest: Path,
    *,
    start_ms: int,
    end_ms: int,
    aspect: str = "16:9",
    burn_srt: Path | None = None,
    force_style: str | None = None,
    video_bitrate: str = "4M",
) -> Path:
    """Cut segment, crop to aspect, optional burned subs. Atomic .part."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_suffix(dest.suffix + ".part")
    if part.exists():
        part.unlink(missing_ok=True)
    start_s = start_ms / 1000.0
    dur_s = max((end_ms - start_ms) / 1000.0, 0.1)
    w, h = ASPECT_SIZES.get(aspect, ASPECT_SIZES["16:9"])
    vf = f"scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h}"
    if burn_srt and Path(burn_srt).is_file():
        from clipforge.media.subtitles import escape_subtitles_path
        srt_path = escape_subtitles_path(burn_srt)
        if force_style:
            vf += f",subtitles='{srt_path}':force_style='{force_style}'"
        else:
            vf += f",subtitles='{srt_path}'"
    args = [
        "ffmpeg", "-y",
        "-ss", f"{start_s:.3f}", "-t", f"{dur_s:.3f}",
        "-i", str(src), "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-b:v", video_bitrate,
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart", "-pix_fmt", "yuv420p", "-f", "mp4", str(part),
    ]
    proc = _run(args, timeout=1800)
    if proc.returncode != 0 or not part.exists():
        if part.exists():
            part.unlink(missing_ok=True)
        raise FFmpegError(
            f"clip export failed ({start_ms}-{end_ms}ms aspect={aspect})",
            returncode=proc.returncode, stderr=(proc.stderr or "")[-2000:],
        )
    part.replace(dest)
    return dest


def write_srt(words: list[dict], dest: Path, *, start_ms: int = 0, end_ms: int | None = None, max_chars: int = 42) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    idx = 1
    buf: list[dict] = []

    def flush():
        nonlocal idx, buf
        if not buf:
            return
        t0 = buf[0]["start_ms"] - start_ms
        t1 = buf[-1]["end_ms"] - start_ms
        text = "".join(w["word"] for w in buf).strip()
        if text:
            lines.append(str(idx))
            lines.append(f"{_srt_ts(t0)} --> {_srt_ts(t1)}")
            lines.append(text)
            lines.append("")
            idx += 1
        buf = []

    for w in words:
        if w["end_ms"] < start_ms:
            continue
        if end_ms is not None and w["start_ms"] > end_ms:
            break
        if not buf:
            buf = [w]
        else:
            candidate = "".join(x["word"] for x in buf) + w["word"]
            if len(candidate) > max_chars or (w["start_ms"] - buf[-1]["end_ms"]) > 800:
                flush()
                buf = [w]
            else:
                buf.append(w)
    flush()
    part = dest.with_suffix(dest.suffix + ".part")
    part.write_text("\n".join(lines), encoding="utf-8")
    part.replace(dest)
    return dest


def _srt_ts(ms: int) -> str:
    if ms < 0:
        ms = 0
    h, rem = divmod(ms, 3600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"
