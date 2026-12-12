"""Millisecond-canonical time helpers. No float drift."""

from __future__ import annotations


def ms_to_hms(ms: int) -> str:
    """Format integer milliseconds as HH:MM:SS.mmm (or MM:SS.mmm if < 1 h)."""
    if ms < 0:
        raise ValueError("milliseconds must be non-negative")
    total_sec, millis = divmod(ms, 1000)
    hours, rem = divmod(total_sec, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"
    return f"{minutes:02d}:{seconds:02d}.{millis:03d}"


def hms_to_ms(value: str) -> int:
    """Parse HH:MM:SS.mmm / MM:SS.mmm / SS.mmm back to exact integer ms."""
    value = value.strip()
    if not value:
        raise ValueError("empty timecode")

    parts = value.split(":")
    if len(parts) == 3:
        h, m, s = parts
        hours = int(h)
        minutes = int(m)
    elif len(parts) == 2:
        hours = 0
        m, s = parts
        minutes = int(m)
    elif len(parts) == 1:
        hours = 0
        minutes = 0
        s = parts[0]
    else:
        raise ValueError(f"invalid timecode: {value!r}")

    if "." in s:
        sec_str, ms_str = s.split(".", 1)
        seconds = int(sec_str)
        # Pad / truncate to exactly 3 digits
        ms_str = (ms_str + "000")[:3]
        millis = int(ms_str)
    else:
        seconds = int(s)
        millis = 0

    if minutes < 0 or minutes > 59 or seconds < 0 or seconds > 59:
        raise ValueError(f"invalid timecode components: {value!r}")
    if hours < 0:
        raise ValueError(f"negative hours: {value!r}")

    return ((hours * 3600 + minutes * 60 + seconds) * 1000) + millis


def clamp_ms(ms: int, *, min_ms: int = 0, max_ms: int | None = None) -> int:
    """Clamp a millisecond value into [min_ms, max_ms]."""
    if ms < min_ms:
        return min_ms
    if max_ms is not None and ms > max_ms:
        return max_ms
    return ms
