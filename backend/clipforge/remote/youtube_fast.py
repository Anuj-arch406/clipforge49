"""Fast YouTube clipping: read captions (no video download), fetch only clip sections.

Everything here is for videos the user owns or has permission to use.
"""

from __future__ import annotations

import html
import json
import logging
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Callable

logger = logging.getLogger(__name__)

PREFERRED_LANGS = ["en", "en-US", "en-GB", "en-IN"]
PAD_MS = 1500
_CAPTION_EXTS = ("json3", "srv3", "srv1", "vtt")
_ALT_PLAYER_CLIENTS = ("android_vr", "ios", "tv", "mweb")
_BROWSER_COOKIES = ("chrome", "edge", "brave", "firefox", "opera")
_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)


class NoCaptionsError(Exception):
    """The video has no usable captions."""


class RateLimitedError(Exception):
    """YouTube answered 429 Too Many Requests."""


def _lang_search_order(info: dict[str, Any]) -> list[tuple[str, dict]]:
    manual = info.get("subtitles") or {}
    auto = info.get("automatic_captions") or {}
    video_lang = info.get("language")

    order: list[tuple[str, dict]] = []
    for lang in PREFERRED_LANGS + ([video_lang] if video_lang else []):
        order.append((lang, manual))
    for lang in PREFERRED_LANGS + ([video_lang] if video_lang else []):
        order.append((lang, auto))
        order.append((f"{lang}-orig", auto))
    order += [(k, auto) for k in auto if k.endswith("-orig")]
    order += [(k, manual) for k in manual if k != "live_chat"]
    order += [(k, auto) for k in auto if k != "live_chat"]
    return order


def _pick_caption_track(info: dict[str, Any]) -> tuple[str, str]:
    """Return (lang, url) of the best json3 caption track (or compatible fallback)."""

    def pick_ext(entries, wanted_ext: str) -> str | None:
        for e in entries or []:
            if e.get("ext") == wanted_ext and e.get("url"):
                return e["url"]
        return None

    order = _lang_search_order(info)
    for lang, source in order:
        url = pick_ext(source.get(lang), "json3")
        if url:
            return lang, url
    for ext in ("srv3", "srv1", "vtt"):
        for lang, source in order:
            url = pick_ext(source.get(lang), ext)
            if url:
                return lang, url
    raise NoCaptionsError("This video has no captions I can read.")


def _pick_caption_candidates(info: dict[str, Any], limit: int = 8) -> list[tuple[str, str, str]]:
    """Return ordered list of unique (lang, ext, url) caption candidates."""
    seen: set[str] = set()
    candidates: list[tuple[str, str, str]] = []
    for lang, source in _lang_search_order(info):
        entries = source.get(lang) or []
        by_ext = {e.get("ext"): e.get("url") for e in entries if e.get("ext") in _CAPTION_EXTS and e.get("url")}
        for ext in _CAPTION_EXTS:
            u = by_ext.get(ext)
            if u and u not in seen:
                seen.add(u)
                candidates.append((lang, ext, u))
                if len(candidates) >= limit:
                    return candidates
    return candidates


def _even_words(text: str, start_ms: int, end_ms: int) -> list[dict]:
    toks = [t for t in text.split(" ") if t]
    if not toks:
        return []
    step = max((end_ms - start_ms) // max(len(toks), 1), 1)
    return [
        {"start_ms": start_ms + i * step, "end_ms": max(start_ms + (i + 1) * step, start_ms + i * step + 50), "word": tok}
        for i, tok in enumerate(toks)
    ]


def parse_json3(raw: str | bytes) -> tuple[list[dict], list[dict]]:
    """Parse YouTube json3 captions into (segments, words), times in ms."""
    data = json.loads(raw)
    segments: list[dict] = []
    words: list[dict] = []
    for ev in data.get("events") or []:
        segs = ev.get("segs")
        if not segs or "tStartMs" not in ev:
            continue
        start = int(ev["tStartMs"])
        dur = int(ev.get("dDurationMs") or 0)
        pieces = [(s.get("utf8", ""), int(s.get("tOffsetMs", 0))) for s in segs]
        text = re.sub(r"\s+", " ", "".join(p for p, _ in pieces)).strip()
        if not text:
            continue
        end = start + max(dur, 300)
        ev_words: list[dict] = []
        timed = len(pieces) > 1 and any(off for _, off in pieces)
        if timed:
            toks = [(p.strip(), off) for p, off in pieces if p.strip()]
            for i, (tok, off) in enumerate(toks):
                w_start = start + off
                w_end = start + toks[i + 1][1] if i + 1 < len(toks) else end
                ev_words.append({"start_ms": w_start, "end_ms": max(w_end, w_start + 50), "word": tok})
        else:
            ev_words = _even_words(text, start, end)
        segments.append({"start_ms": start, "end_ms": end, "text": text})
        words.extend(ev_words)
    if not words:
        raise NoCaptionsError("The captions were empty.")
    return segments, words


_VTT_TIME_RE = re.compile(
    r"(?:(\d{1,3}):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d{1,3}):)?(\d{2}):(\d{2})[.,](\d{3})"
)
_VTT_INLINE_TS_RE = re.compile(r"<(?:(\d{1,3}):)?(\d{2}):(\d{2})\.(\d{3})>")
_TAG_RE = re.compile(r"<[^>]+>")


def _hms_to_ms(h: str | None, m: str, s: str, ms: str) -> int:
    return ((int(h or 0) * 3600) + int(m) * 60 + int(s)) * 1000 + int(ms)


def parse_vtt(raw: str | bytes) -> tuple[list[dict], list[dict]]:
    """Parse WebVTT captions (supporting YouTube inline <HH:MM:SS.mmm> word timestamps)."""
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    blocks = re.split(r"\r?\n\r?\n+", text.lstrip("\ufeff"))
    segments: list[dict] = []
    words: list[dict] = []
    prev_norm = ""

    for blk in blocks:
        lines = [ln.strip() for ln in blk.splitlines() if ln.strip()]
        if not lines:
            continue
        ts_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), -1)
        if ts_idx < 0:
            continue
        m = _VTT_TIME_RE.search(lines[ts_idx])
        if not m:
            continue
        start = _hms_to_ms(m.group(1), m.group(2), m.group(3), m.group(4))
        end = max(_hms_to_ms(m.group(5), m.group(6), m.group(7), m.group(8)), start + 300)
        cue_raw = " ".join(lines[ts_idx + 1 :])
        clean_text = html.unescape(re.sub(r"\s+", " ", _TAG_RE.sub("", cue_raw))).strip()
        if not clean_text:
            continue
        # YouTube auto-VTT repeats the previous rolling line as prefix; skip pure duplicates
        if clean_text == prev_norm:
            continue
        prev_norm = clean_text

        inline_matches = list(_VTT_INLINE_TS_RE.finditer(cue_raw))
        ev_words: list[dict] = []
        if inline_matches:
            # First prefix before the first <ts>
            prefix = html.unescape(_TAG_RE.sub("", cue_raw[: inline_matches[0].start()])).strip()
            first_ts = _hms_to_ms(*inline_matches[0].groups())
            if prefix:
                ev_words.extend(_even_words(prefix, start, max(first_ts, start + 100)))
            for idx, im in enumerate(inline_matches):
                w_start = _hms_to_ms(*im.groups())
                seg_end_pos = inline_matches[idx + 1].start() if idx + 1 < len(inline_matches) else len(cue_raw)
                w_end = _hms_to_ms(*inline_matches[idx + 1].groups()) if idx + 1 < len(inline_matches) else end
                chunk = html.unescape(_TAG_RE.sub("", cue_raw[im.end() : seg_end_pos])).strip()
                if chunk:
                    ev_words.extend(_even_words(chunk, w_start, max(w_end, w_start + 50)))
        else:
            ev_words = _even_words(clean_text, start, end)

        segments.append({"start_ms": start, "end_ms": end, "text": clean_text})
        words.extend(ev_words)

    if not words:
        raise NoCaptionsError("The captions were empty.")
    return segments, words


def parse_srv3(raw: str | bytes) -> tuple[list[dict], list[dict]]:
    """Parse YouTube XML timedtext (srv3 `<p t=... d=...>` or srv1 `<text start=... dur=...>`)."""
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    root = ET.fromstring(text)
    segments: list[dict] = []
    words: list[dict] = []

    for node in root.iter():
        tag = node.tag.split("}")[-1].lower()
        if tag == "p" and "t" in node.attrib:
            start = int(float(node.attrib["t"]))
            dur = int(float(node.attrib.get("d", 300)))
            end = start + max(dur, 300)
            s_nodes = [c for c in node if c.tag.split("}")[-1].lower() == "s"]
            if s_nodes:
                pieces = [(html.unescape(c.text or ""), int(float(c.attrib.get("t", 0)))) for c in s_nodes]
                line_text = re.sub(r"\s+", " ", "".join(p for p, _ in pieces)).strip()
                if not line_text:
                    continue
                toks = [(p.strip(), off) for p, off in pieces if p.strip()]
                ev_words = []
                for i, (tok, off) in enumerate(toks):
                    w_start = start + off
                    w_end = start + toks[i + 1][1] if i + 1 < len(toks) else end
                    ev_words.append({"start_ms": w_start, "end_ms": max(w_end, w_start + 50), "word": tok})
            else:
                line_text = html.unescape(re.sub(r"\s+", " ", "".join(node.itertext()))).strip()
                if not line_text:
                    continue
                ev_words = _even_words(line_text, start, end)
            segments.append({"start_ms": start, "end_ms": end, "text": line_text})
            words.extend(ev_words)
        elif tag == "text" and "start" in node.attrib:
            start = int(round(float(node.attrib["start"]) * 1000))
            dur = int(round(float(node.attrib.get("dur", 0.5)) * 1000))
            end = start + max(dur, 300)
            line_text = html.unescape(re.sub(r"\s+", " ", "".join(node.itertext()))).strip()
            if not line_text:
                continue
            segments.append({"start_ms": start, "end_ms": end, "text": line_text})
            words.extend(_even_words(line_text, start, end))

    if not words:
        raise NoCaptionsError("The captions were empty.")
    return segments, words


def parse_caption_payload(raw: str | bytes, ext: str | None = None) -> tuple[list[dict], list[dict]]:
    """Auto-detect and parse json3, WebVTT, or XML timedtext captions."""
    sample = (raw[:200].decode("utf-8", errors="ignore") if isinstance(raw, bytes) else raw[:200]).lstrip("\ufeff \r\n\t")
    if ext == "json3" or sample.startswith("{"):
        return parse_json3(raw)
    if ext == "vtt" or sample.startswith("WEBVTT"):
        return parse_vtt(raw)
    if ext in {"srv3", "srv1"} or sample.startswith("<"):
        return parse_srv3(raw)
    return parse_json3(raw)


class _Collect:
    """yt-dlp logger that remembers warnings/errors (to spot a 429)."""

    def __init__(self) -> None:
        self.messages: list[str] = []

    def debug(self, msg: str) -> None:
        pass

    def info(self, msg: str) -> None:
        pass

    def warning(self, msg: str) -> None:
        self.messages.append(msg)

    def error(self, msg: str) -> None:
        self.messages.append(msg)

    def saw_429(self) -> bool:
        return any("429" in m or "Too Many Requests" in m for m in self.messages)


def _with_fmt(url: str, fmt: str) -> str:
    if "fmt=" in url:
        return re.sub(r"fmt=[^&]+", f"fmt={fmt}", url)
    sep = "&" if "?" in url else "?"
    return f"{url}{sep}fmt={fmt}"


def _fetch_direct_caption(candidates: list[tuple[str, str, str]]) -> tuple[str, list[dict], list[dict], bool] | None:
    """Try fetching signed caption URLs directly via httpx across formats without re-running extract_info."""
    try:
        import httpx
    except ImportError:
        return None

    saw_429 = False
    headers = {"User-Agent": _USER_AGENT, "Accept-Language": "en-US,en;q=0.9"}
    with httpx.Client(timeout=15.0, follow_redirects=True, headers=headers) as client:
        for lang, ext, url in candidates:
            if not url.startswith(("http://", "https://")):
                continue
            for try_ext in (ext, "vtt", "srv3", "json3"):
                try_url = url if try_ext == ext else _with_fmt(url, try_ext)
                try:
                    resp = client.get(try_url)
                    if resp.status_code == 429:
                        saw_429 = True
                        continue
                    if resp.status_code == 200 and resp.content.strip():
                        segs, words = parse_caption_payload(resp.content, ext=try_ext)
                        return lang, segs, words, saw_429
                except Exception:  # noqa: BLE001
                    continue
    return ("", [], [], saw_429) if saw_429 else None


def _extract_video_id(url: str) -> str | None:
    m = re.search(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})", url)
    return m.group(1) if m else None


def _fetch_innertube_get_transcript(video_id: str) -> tuple[str, list[dict], list[dict]] | None:
    """Fetch transcript via YouTube's InnerTube /youtubei/v1/get_transcript (separate quota from timedtext)."""
    try:
        import httpx
    except ImportError:
        return None

    headers = {
        "User-Agent": _USER_AGENT,
        "Accept-Language": "en-US,en;q=0.9",
        "Origin": "https://www.youtube.com",
        "Referer": f"https://www.youtube.com/watch?v={video_id}",
    }
    try:
        with httpx.Client(timeout=15.0, follow_redirects=True, headers=headers) as client:
            watch = client.get(f"https://www.youtube.com/watch?v={video_id}&hl=en")
            if watch.status_code != 200:
                return None
            page = watch.text
            key_m = re.search(r'"INNERTUBE_API_KEY"\s*:\s*"([^"]+)"', page)
            params_m = re.search(r'"getTranscriptEndpoint"\s*:\s*\{\s*"params"\s*:\s*"([^"]+)"', page)
            ver_m = re.search(r'"INNERTUBE_CLIENT_VERSION"\s*:\s*"([^"]+)"', page)
            if not key_m or not params_m:
                return None

            payload = {
                "context": {
                    "client": {
                        "hl": "en",
                        "gl": "US",
                        "clientName": "WEB",
                        "clientVersion": ver_m.group(1) if ver_m else "2.20250101.00.00",
                    }
                },
                "params": params_m.group(1),
            }
            tr_resp = client.post(
                f"https://www.youtube.com/youtubei/v1/get_transcript?key={key_m.group(1)}",
                json=payload,
            )
            if tr_resp.status_code != 200:
                return None
            data = tr_resp.json()

            # Walk transcriptSegmentRenderer nodes cleanly
            segments: list[dict] = []
            words: list[dict] = []

            def walk(obj: Any) -> None:
                if isinstance(obj, dict):
                    seg = obj.get("transcriptSegmentRenderer")
                    if isinstance(seg, dict):
                        s_ms = int(seg.get("startMs", 0))
                        e_ms = max(int(seg.get("endMs", s_ms + 1000)), s_ms + 300)
                        runs = ((seg.get("snippet") or {}).get("runs")) or []
                        txt = re.sub(r"\s+", " ", "".join(r.get("text", "") for r in runs)).strip()
                        if txt:
                            segments.append({"start_ms": s_ms, "end_ms": e_ms, "text": txt})
                            words.extend(_even_words(txt, s_ms, e_ms))
                        return
                    for v in obj.values():
                        walk(v)
                elif isinstance(obj, list):
                    for item in obj:
                        walk(item)

            walk(data)
            if words:
                return "en", segments, words
    except Exception:  # noqa: BLE001
        logger.debug("InnerTube get_transcript failed for %s", video_id, exc_info=True)
    return None


def _extract_info_resilient(yt_dlp_mod, url: str, base_opts: dict[str, Any], log: _Collect) -> dict[str, Any]:
    """Run extract_info with default client first, falling back to mobile/TV clients if 429 occurs."""
    client_profiles: list[dict[str, Any]] = [{}]
    for pc in _ALT_PLAYER_CLIENTS:
        client_profiles.append({"extractor_args": {"youtube": {"player_client": [pc]}}})

    last_exc: Exception | None = None
    saw_429 = False
    for extra in client_profiles:
        try:
            with yt_dlp_mod.YoutubeDL({**base_opts, **extra, "skip_download": True}) as ydl:
                info = ydl.extract_info(url, download=False)
            if info:
                return info
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if "429" in str(exc) or "Too Many Requests" in str(exc):
                saw_429 = True
                log.messages.append("429")
                continue
            raise
    if saw_429 or log.saw_429():
        raise RateLimitedError(str(last_exc or "YouTube answered 429"))
    if last_exc is not None:
        raise last_exc
    raise RuntimeError("Could not read that video")


def fetch_video_and_captions(
    url: str, work_dir: Path | None = None, retries: int = 3, sleep=None
) -> dict[str, Any]:
    """Return metadata + parsed captions without downloading the video.

    Tries direct caption URLs (json3/vtt/srv3), yt-dlp subtitle downloader,
    alternative YouTube InnerTube player clients (android_vr/ios/tv/mweb),
    InnerTube get_transcript, and local browser cookies before reporting 429.
    """
    import tempfile
    import time

    import yt_dlp

    sleep = sleep or time.sleep
    log = _Collect()
    base: dict[str, Any] = {"quiet": True, "no_warnings": True, "noplaylist": True, "logger": log}

    info = _extract_info_resilient(yt_dlp, url, base, log)
    if not info or info.get("_type") == "playlist":
        raise RuntimeError("Could not read that video")

    lang, cap_url = _pick_caption_track(info)
    candidates = _pick_caption_candidates(info)
    is_real_http = cap_url.startswith(("http://", "https://"))

    # Fast path on real URLs: fetch candidate caption URL directly across formats before spinning yt-dlp again
    if is_real_http:
        direct = _fetch_direct_caption(candidates)
        if direct and direct[1]:
            d_lang, d_segs, d_words, _ = direct
            return {
                "video_id": info["id"],
                "title": info.get("title") or info["id"],
                "duration_ms": int((info.get("duration") or 0) * 1000) or d_segs[-1]["end_ms"],
                "lang": d_lang or lang,
                "segments": d_segs,
                "words": d_words,
            }
        if direct and direct[3]:
            log.messages.append("429")

    tmp = Path(work_dir) if work_dir else Path(tempfile.mkdtemp(prefix="cf_caps_"))
    tmp.mkdir(parents=True, exist_ok=True)
    raw: bytes | None = None
    found_ext = "json3"

    def _try_ydl_subtitles(cur_info: dict[str, Any], cur_lang: str, extra_opts: dict[str, Any] | None = None) -> bytes | None:
        nonlocal found_ext
        for old in tmp.glob(f"{cur_info.get('id', '*')}.*"):
            old.unlink(missing_ok=True)
        opts: dict[str, Any] = {
            **base,
            **(extra_opts or {}),
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": [cur_lang],
            "subtitlesformat": "json3/vtt/srv3/best",
            "outtmpl": str(tmp / "%(id)s.%(ext)s"),
            "sleep_interval_subtitles": 1,
            "retries": 3,
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.process_ie_result(dict(cur_info), download=True)
        except Exception as exc:  # noqa: BLE001
            if "429" in str(exc) or "Too Many Requests" in str(exc):
                log.messages.append("429")
            else:
                raise
        for ext in _CAPTION_EXTS:
            files = sorted(tmp.glob(f"*.{ext}"))
            if files:
                found_ext = ext
                return files[0].read_bytes()
        return None

    if is_real_http:
        # Real YouTube flow: try fast bypass paths BEFORE waiting through backoff sleeps
        raw = _try_ydl_subtitles(info, lang)
    else:
        for attempt in range(retries):
            raw = _try_ydl_subtitles(info, lang)
            if raw is not None:
                break
            if attempt < retries - 1:
                sleep(4 * (3 ** attempt))  # 4s, 12s

    # Resilient real-network fallbacks when yt-dlp default web client hits 429
    if raw is None and is_real_http:
        vid = info.get("id") or _extract_video_id(url)
        if vid:
            it_res = _fetch_innertube_get_transcript(vid)
            if it_res:
                it_lang, it_segs, it_words = it_res
                return {
                    "video_id": vid,
                    "title": info.get("title") or vid,
                    "duration_ms": int((info.get("duration") or 0) * 1000) or it_segs[-1]["end_ms"],
                    "lang": it_lang,
                    "segments": it_segs,
                    "words": it_words,
                }

        for pc in _ALT_PLAYER_CLIENTS:
            try:
                with yt_dlp.YoutubeDL(
                    {**base, "skip_download": True, "extractor_args": {"youtube": {"player_client": [pc]}}}
                ) as ydl:
                    alt_info = ydl.extract_info(url, download=False)
                if alt_info:
                    alt_cands = _pick_caption_candidates(alt_info)
                    direct2 = _fetch_direct_caption(alt_cands)
                    if direct2 and direct2[1]:
                        d_lang, d_segs, d_words, _ = direct2
                        return {
                            "video_id": alt_info["id"],
                            "title": alt_info.get("title") or alt_info["id"],
                            "duration_ms": int((alt_info.get("duration") or 0) * 1000) or d_segs[-1]["end_ms"],
                            "lang": d_lang,
                            "segments": d_segs,
                            "words": d_words,
                        }
                    alt_lang, _ = _pick_caption_track(alt_info)
                    raw = _try_ydl_subtitles(
                        alt_info,
                        alt_lang,
                        {"extractor_args": {"youtube": {"player_client": [pc]}}},
                    )
                    if raw is not None:
                        info = alt_info
                        lang = alt_lang
                        break
            except Exception:  # noqa: BLE001
                continue

        # Last-resort caption attempt using user's desktop browser cookies (helps bypass IP 429 checks)
        if raw is None:
            for browser in _BROWSER_COOKIES:
                try:
                    raw = _try_ydl_subtitles(info, lang, {"cookiesfrombrowser": (browser,)})
                    if raw is not None:
                        break
                except Exception:  # noqa: BLE001
                    continue

        if raw is None and retries > 1:
            sleep(4)
            raw = _try_ydl_subtitles(info, lang)

    if raw is None:
        if log.saw_429():
            raise RateLimitedError("YouTube is limiting caption downloads (429)")
        raise NoCaptionsError("Could not download this video's captions.")

    segments, words = parse_caption_payload(raw, ext=found_ext)
    return {
        "video_id": info["id"],
        "title": info.get("title") or info["id"],
        "duration_ms": int((info.get("duration") or 0) * 1000) or segments[-1]["end_ms"],
        "lang": lang,
        "segments": segments,
        "words": words,
    }


def fetch_audio_and_transcribe_fallback(
    url: str,
    work_dir: Path,
    *,
    on_progress: Callable[[float, str], None] | None = None,
) -> dict[str, Any]:
    """Fallback when YouTube timedtext/captions return 429 across all endpoints:
    download ONLY the tiny audio stream (~10-25x smaller than video) and transcribe
    locally using the bundled faster-whisper model while keeping Fast Clip range-exports."""
    import yt_dlp

    from clipforge.media.transcribe import transcribe_audio

    work_dir = Path(work_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    if on_progress:
        on_progress(0.18, "Captions 429 blocked — downloading audio-only for offline speech AI...")

    last_exc: Exception | None = None
    info: dict[str, Any] | None = None
    audio_file: Path | None = None
    client_profiles: list[list[str] | None] = [["android_vr", "ios"], ["tv"], ["web"], None]

    for pc in client_profiles:
        opts: dict[str, Any] = {
            "format": "worstaudio[ext=m4a]/worstaudio/ba[abr<=96]/ba",
            "outtmpl": str(work_dir / "%(id)s.%(ext)s"),
            "noplaylist": True,
            "quiet": True,
            "no_warnings": True,
            "retries": 4,
            "fragment_retries": 4,
        }
        if pc is not None:
            opts["extractor_args"] = {"youtube": {"player_client": pc}}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
            found = [p for p in work_dir.iterdir() if p.is_file() and p.stat().st_size > 0]
            if found:
                audio_file = max(found, key=lambda p: p.stat().st_size)
                break
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue

    if not info or not audio_file:
        raise RateLimitedError(
            f"YouTube blocked both captions and audio-only stream: {last_exc}"
        ) from last_exc

    if on_progress:
        on_progress(0.45, "Transcribing speech locally...")

    tr = transcribe_audio(
        audio_file,
        model_size="base",
        on_progress=(lambda p: on_progress(0.45 + 0.45 * p, "Transcribing speech locally..."))
        if on_progress
        else None,
    )
    segments = [{"start_ms": s.start_ms, "end_ms": s.end_ms, "text": s.text} for s in tr.segments if s.text]
    words = [
        {"start_ms": w.start_ms, "end_ms": w.end_ms, "word": w.word.strip()}
        for s in tr.segments
        for w in s.words
        if w.word.strip()
    ]
    if not words and segments:
        for s in segments:
            words.extend(_even_words(s["text"], s["start_ms"], s["end_ms"]))
    if not words:
        raise NoCaptionsError("No spoken dialogue could be extracted from audio.")

    return {
        "video_id": info["id"],
        "title": info.get("title") or info["id"],
        "duration_ms": int((info.get("duration") or 0) * 1000) or tr.duration_ms or segments[-1]["end_ms"],
        "lang": tr.language or "en",
        "segments": segments,
        "words": words,
    }


def section_bounds(start_ms: int, end_ms: int) -> tuple[int, int]:
    """Whole-second section with padding, so cuts have keyframe room."""
    s = max(0, start_ms - PAD_MS)
    s = (s // 1000) * 1000
    e = end_ms + PAD_MS
    return s, e


def download_section(url: str, start_ms: int, end_ms: int, dest_dir: Path) -> tuple[Path, int]:
    """Download only [start-pad, end+pad]. Returns (file, section_start_ms)."""
    import yt_dlp
    from yt_dlp.utils import download_range_func

    s_ms, e_ms = section_bounds(start_ms, end_ms)
    dest_dir.mkdir(parents=True, exist_ok=True)
    target = dest_dir / f"section_{s_ms}_{e_ms}.mp4"
    if target.is_file() and target.stat().st_size > 0:
        return target, s_ms

    base_opts = {
        "format": "bv*[height<=1080]+ba/b[height<=1080]/b",
        "merge_output_format": "mp4",
        "outtmpl": str(dest_dir / f"section_{s_ms}_{e_ms}.%(ext)s"),
        "download_ranges": download_range_func(None, [(s_ms / 1000.0, e_ms / 1000.0)]),
        "force_keyframes_at_cuts": True,
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "retries": 5,
        "fragment_retries": 5,
    }
    last_exc: Exception | None = None
    for pc in (["android_vr", "ios"], ["tv"], None):
        opts = dict(base_opts)
        if pc is not None:
            opts["extractor_args"] = {"youtube": {"player_client": pc}}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                ydl.download([url])
            if target.is_file():
                return target, s_ms
            found = sorted(dest_dir.glob(f"section_{s_ms}_{e_ms}.*"))
            found = [p for p in found if p.suffix.lower() in {".mp4", ".mkv", ".webm"}]
            if found:
                return found[0], s_ms
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            continue
    raise RuntimeError(f"YouTube section download produced no file: {last_exc}")
