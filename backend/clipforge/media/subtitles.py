"""SRT / WebVTT generation and validation (M8). Integer-ms internal timing."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence


class SubtitleError(ValueError):
    """Invalid subtitle timing or text."""


@dataclass(frozen=True)
class Caption:
    start_ms: int
    end_ms: int
    text: str
    idx: int = 0

    def validate(self) -> None:
        if self.start_ms < 0:
            raise SubtitleError(f"start_ms must be >= 0, got {self.start_ms}")
        if self.end_ms <= self.start_ms:
            raise SubtitleError(
                f"end_ms ({self.end_ms}) must be greater than start_ms ({self.start_ms})"
            )
        if not isinstance(self.text, str):
            raise SubtitleError("text must be a string")


DEFAULT_STYLE: dict = {
    "font_family": "Arial",
    "font_size": 24,
    "text_color": "#FFFFFF",
    "background_color": "#000000",
    "background_opacity": 0.6,
    "bold": False,
    "outline": True,
    "shadow": True,
    "position": "bottom",  # top | center | bottom
}


def ms_to_srt(ms: int) -> str:
    """Integer ms → SRT timestamp HH:MM:SS,mmm."""
    if ms < 0:
        ms = 0
    h, rem = divmod(int(ms), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{milli:03d}"


def ms_to_vtt(ms: int) -> str:
    """Integer ms → WebVTT timestamp HH:MM:SS.mmm."""
    if ms < 0:
        ms = 0
    h, rem = divmod(int(ms), 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, milli = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}.{milli:03d}"


def srt_to_ms(ts: str) -> int:
    """Parse SRT timestamp to integer ms."""
    ts = ts.strip().replace(".", ",")
    m = re.match(r"^(\d+):(\d{2}):(\d{2}),(\d{1,3})$", ts)
    if not m:
        raise SubtitleError(f"invalid SRT timestamp: {ts!r}")
    h, mi, s, milli = (int(m.group(1)), int(m.group(2)), int(m.group(3)), int(m.group(4).ljust(3, "0")[:3]))
    return ((h * 60 + mi) * 60 + s) * 1000 + milli


def captions_from_segments(
    segments: Sequence[dict],
    *,
    start_ms: int = 0,
    end_ms: int | None = None,
    offset_to_zero: bool = False,
) -> list[Caption]:
    """
    Build caption list from transcript segments.
    Does not mutate the input. Skips empty text. Clamps to [start_ms, end_ms].
    Overlapping segments are kept as-is (caller may resolve); zero-length skipped.
    """
    out: list[Caption] = []
    for i, seg in enumerate(segments):
        text = (seg.get("text") or "").strip()
        if not text:
            continue
        s = int(seg["start_ms"])
        e = int(seg["end_ms"])
        if end_ms is not None and s >= end_ms:
            continue
        if e <= start_ms:
            continue
        s = max(s, start_ms)
        if end_ms is not None:
            e = min(e, end_ms)
        if e <= s:
            continue
        if offset_to_zero:
            s -= start_ms
            e -= start_ms
        out.append(Caption(start_ms=s, end_ms=e, text=text, idx=len(out)))
    return out


def resolve_overlaps(captions: Sequence[Caption]) -> list[Caption]:
    """Trim overlapping ends so each caption ends at or before the next start."""
    if not captions:
        return []
    ordered = sorted(captions, key=lambda c: (c.start_ms, c.end_ms))
    result: list[Caption] = []
    for c in ordered:
        if result and c.start_ms < result[-1].end_ms:
            prev = result[-1]
            # Shorten previous to non-overlap if still valid
            new_end = c.start_ms
            if new_end > prev.start_ms:
                result[-1] = Caption(
                    start_ms=prev.start_ms,
                    end_ms=new_end,
                    text=prev.text,
                    idx=prev.idx,
                )
            else:
                # Previous becomes invalid length — drop it
                result.pop()
        if c.end_ms > c.start_ms:
            result.append(
                Caption(start_ms=c.start_ms, end_ms=c.end_ms, text=c.text, idx=len(result))
            )
    return result


def format_srt(captions: Iterable[Caption]) -> str:
    lines: list[str] = []
    for i, c in enumerate(captions, 1):
        c.validate()
        text = c.text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text:
            continue
        lines.append(str(i))
        lines.append(f"{ms_to_srt(c.start_ms)} --> {ms_to_srt(c.end_ms)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


def format_vtt(captions: Iterable[Caption]) -> str:
    lines: list[str] = ["WEBVTT", ""]
    for c in captions:
        c.validate()
        text = c.text.replace("\r\n", "\n").replace("\r", "\n").strip()
        if not text:
            continue
        lines.append(f"{ms_to_vtt(c.start_ms)} --> {ms_to_vtt(c.end_ms)}")
        lines.append(text)
        lines.append("")
    return "\n".join(lines)


def write_subtitle_file(
    captions: Sequence[Caption],
    dest: Path,
    *,
    fmt: str = "srt",
) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    body = format_vtt(captions) if fmt == "vtt" else format_srt(captions)
    part = dest.with_suffix(dest.suffix + ".part")
    part.write_text(body, encoding="utf-8")
    part.replace(dest)
    return dest


def merge_style(overrides: dict | None) -> dict:
    style = dict(DEFAULT_STYLE)
    if overrides:
        for k, v in overrides.items():
            if k in DEFAULT_STYLE:
                style[k] = v
    return style


def style_to_force_style(style: dict | None, *, aspect: str = "16:9") -> str:
    """
    Build FFmpeg subtitles filter force_style string.
    Position maps to Alignment (ASS): 2=bottom-center, 8=top-center, 5=middle-center.
    Safe-area MarginV increases for vertical (9:16, 4:5).
    """
    s = merge_style(style)
    pos = str(s.get("position") or "bottom").lower()
    alignment = {"top": 8, "center": 5, "bottom": 2}.get(pos, 2)
    # Safe area: more bottom/top margin on vertical frames
    if aspect in ("9:16", "4:5"):
        margin_v = 80
        margin_l = 40
        margin_r = 40
    else:
        margin_v = 40
        margin_l = 20
        margin_r = 20
    if pos == "top":
        # keep margin for top as well
        pass
    font = str(s.get("font_family") or "Arial").replace("'", "")
    size = int(s.get("font_size") or 24)
    bold = -1 if s.get("bold") else 0
    primary = _hex_to_ass_color(str(s.get("text_color") or "#FFFFFF"))
    back = _hex_to_ass_color(
        str(s.get("background_color") or "#000000"),
        opacity=float(s.get("background_opacity") if s.get("background_opacity") is not None else 0.6),
    )
    outline = 2 if s.get("outline", True) else 0
    shadow = 1 if s.get("shadow", True) else 0
    # BorderStyle=3 = opaque box using BackColour
    parts = [
        f"FontName={font}",
        f"FontSize={size}",
        f"PrimaryColour={primary}",
        f"BackColour={back}",
        f"Bold={bold}",
        f"Outline={outline}",
        f"Shadow={shadow}",
        "BorderStyle=3",
        f"Alignment={alignment}",
        f"MarginV={margin_v}",
        f"MarginL={margin_l}",
        f"MarginR={margin_r}",
    ]
    return ",".join(parts)


def _hex_to_ass_color(hex_color: str, opacity: float = 0.0) -> str:
    """#RRGGBB → &HAABBGGRR (ASS). opacity 0=opaque, 1=transparent for alpha byte."""
    h = hex_color.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6:
        h = "FFFFFF"
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    alpha = max(0, min(255, int(round(opacity * 255))))
    return f"&H{alpha:02X}{b:02X}{g:02X}{r:02X}"


def escape_subtitles_path(path: Path | str) -> str:
    """Escape path for FFmpeg subtitles filter (colon and backslash)."""
    p = str(path).replace("\\", "/").replace(":", "\\:")
    p = p.replace("'", r"\'")
    return p
