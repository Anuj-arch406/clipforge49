"""Fast YouTube clipping: caption parsing, remote source pipeline, section export."""

import json
import time

import pytest

from clipforge.db.connection import connect
from clipforge.remote import youtube_fast as yf


def _json3():
    return json.dumps({"events": [
        {"tStartMs": 0, "dDurationMs": 4000, "segs": [
            {"utf8": "so", "tOffsetMs": 0}, {"utf8": " this", "tOffsetMs": 400},
            {"utf8": " is", "tOffsetMs": 800}, {"utf8": " wow", "tOffsetMs": 1200}]},
        {"tStartMs": 4000, "dDurationMs": 500, "aAppend": 1, "segs": [{"utf8": "\n"}]},
        {"tStartMs": 20000, "dDurationMs": 4000, "segs": [{"utf8": "a whole manual caption line here"}]},
    ]})


def test_parse_json3_words_and_segments():
    segs, words = yf.parse_json3(_json3())
    assert [s["text"] for s in segs] == ["so this is wow", "a whole manual caption line here"]
    assert [w["word"] for w in words[:4]] == ["so", "this", "is", "wow"]
    assert words[1]["start_ms"] == 400
    assert words[4]["start_ms"] == 20000 and len(words) == 4 + 6


def test_parse_json3_empty_raises():
    with pytest.raises(yf.NoCaptionsError):
        yf.parse_json3(json.dumps({"events": [{"tStartMs": 0, "segs": [{"utf8": "\n"}]}]}))


def test_pick_track_prefers_manual_then_auto_orig():
    info = {"subtitles": {}, "automatic_captions": {
        "en": [{"ext": "vtt", "url": "u-vtt"}, {"ext": "json3", "url": "u-en"}],
        "hi-orig": [{"ext": "json3", "url": "u-hi"}]}}
    assert yf._pick_caption_track(info) == ("en", "u-en")
    info2 = {"subtitles": {"en": [{"ext": "json3", "url": "u-manual"}]}, "automatic_captions": info["automatic_captions"]}
    assert yf._pick_caption_track(info2)[1] == "u-manual"
    with pytest.raises(yf.NoCaptionsError):
        yf._pick_caption_track({"subtitles": {}, "automatic_captions": {}})


def test_section_bounds_whole_seconds_with_padding():
    assert yf.section_bounds(65_300, 90_000) == (63_000, 91_500)
    assert yf.section_bounds(500, 9_000) == (0, 10_500)


def test_fast_endpoint_creates_remote_source_and_discovers(client, auth_headers, config, monkeypatch):
    segs, words = yf.parse_json3(_big_json3())
    monkeypatch.setattr(yf, "fetch_video_and_captions", lambda url: {
        "video_id": "abcdefghijk", "title": "T", "duration_ms": 300_000, "lang": "en",
        "segments": segs, "words": words})
    pid = client.post("/projects", json={"title": "p"}, headers=auth_headers).json()["id"]
    assert client.post(f"/projects/{pid}/sources/youtube/fast",
                       json={"url": "https://youtu.be/abcdefghijk", "rights_confirmed": False},
                       headers=auth_headers).status_code == 400
    r = client.post(f"/projects/{pid}/sources/youtube/fast",
                    json={"url": "https://youtu.be/abcdefghijk", "rights_confirmed": True},
                    headers=auth_headers)
    assert r.status_code == 202
    dl = r.json()["id"]
    for _ in range(50):
        d = client.get(f"/downloads/{dl}", headers=auth_headers).json()
        if d["status"] != "downloading":
            break
        time.sleep(0.1)
    assert d["status"] == "done", d
    from clipforge.pipeline.discovery import discover_candidates

    cands = discover_candidates(config.db_path, d["source_id"], pid, max_candidates=5)
    assert cands and all(c.end_ms - c.start_ms >= 12_000 for c in cands)
    conn = connect(config.db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM remote_sources").fetchone()[0] == 1
    finally:
        conn.close()


def _big_json3():
    events = []
    for i in range(60):  # 5 minutes of captions, one line every 5s
        events.append({"tStartMs": i * 5000, "dDurationMs": 4500, "segs": [
            {"utf8": "wow", "tOffsetMs": 0}, {"utf8": " look", "tOffsetMs": 500},
            {"utf8": " at", "tOffsetMs": 1000}, {"utf8": " this", "tOffsetMs": 1500},
            {"utf8": " thing", "tOffsetMs": 2000}, {"utf8": " here", "tOffsetMs": 2500}]})
    return json.dumps({"events": events})


def test_export_downloads_section_for_remote_source(client, auth_headers, config, monkeypatch, tmp_path):
    from clipforge.pipeline import stages_export

    calls = {}
    cut = {}

    def fake_download(url, start_ms, end_ms, dest_dir):
        calls["args"] = (url, start_ms, end_ms)
        f = tmp_path / "section.mp4"
        f.write_bytes(b"x")
        return f, 63_000

    def fake_cut(src, dest, **kw):
        cut.update(kw)
        dest.write_bytes(b"out")
        return dest

    monkeypatch.setattr(yf, "download_section", fake_download)
    monkeypatch.setattr(stages_export, "cut_clip", fake_cut)

    pid = client.post("/projects", json={"title": "p"}, headers=auth_headers).json()["id"]
    segs, words = yf.parse_json3(_big_json3())
    monkeypatch.setattr(yf, "fetch_video_and_captions", lambda url: {
        "video_id": "abcdefghijk", "title": "T", "duration_ms": 300_000, "lang": "en",
        "segments": segs, "words": words})
    dl = client.post(f"/projects/{pid}/sources/youtube/fast",
                     json={"url": "https://youtu.be/abcdefghijk", "rights_confirmed": True},
                     headers=auth_headers).json()["id"]
    for _ in range(50):
        d = client.get(f"/downloads/{dl}", headers=auth_headers).json()
        if d["status"] != "downloading":
            break
        time.sleep(0.1)
    src_id = d["source_id"]

    from clipforge.jobs.stages import StageContext
    from clipforge.db.connection import connect as _c
    conn = _c(config.db_path)
    now = "2026-01-01T00:00:00.000000Z"
    conn.execute("INSERT INTO exports (id,source_video_id,project_id,aspect_ratio,start_ms,end_ms,status,"
                 "burn_subtitles,created_at,updated_at) VALUES ('ex1',?,?, '9:16',65000,95000,'pending',0,?,?)",
                 (src_id, pid, now, now))
    conn.commit(); conn.close()

    ctx = StageContext(
        job_id="j", stage_name="export", params={
            "export_id": "ex1", "source_video_id": src_id, "project_id": pid,
            "source_path": "youtube:abcdefghijk", "start_ms": 65000, "end_ms": 95000,
            "aspect_ratio": "9:16", "burn_subtitles": False},
        checkpoint={}, db_path=config.db_path, data_dir=config.data_dir,
        cancel_check=lambda: False,
    )
    res = stages_export.ExportStage().run(ctx)
    assert res.done, res.error
    assert calls["args"] == ("https://youtu.be/abcdefghijk", 65000, 95000)
    assert (cut["start_ms"], cut["end_ms"]) == (2000, 32000)  # offset into the section file


# ---- yt-dlp caption download: retries + 429 handling (fake yt_dlp) ----------

class _FakeYDL:
    """Fake yt_dlp.YoutubeDL: writes a json3 file only on attempt number `ok_on`."""
    calls = 0
    ok_on = 1
    info = {"id": "abcdefghijk", "title": "T", "duration": 120,
            "automatic_captions": {"en": [{"ext": "json3", "url": "u"}]}, "subtitles": {}}

    def __init__(self, opts):
        self.opts = opts

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def extract_info(self, url, download=False):
        return dict(self.info)

    def process_ie_result(self, info, download=True):
        type(self).calls += 1
        if type(self).calls >= type(self).ok_on:
            out = self.opts["outtmpl"].replace("%(id)s.%(ext)s", "abcdefghijk.en.json3")
            open(out, "w").write(_json3())
        else:
            self.opts["logger"].warning("Unable to download video subtitles: HTTP Error 429: Too Many Requests")


def _install_fake(monkeypatch, ok_on):
    import sys
    import types

    _FakeYDL.calls = 0
    _FakeYDL.ok_on = ok_on
    mod = types.ModuleType("yt_dlp")
    mod.YoutubeDL = _FakeYDL
    monkeypatch.setitem(sys.modules, "yt_dlp", mod)


def test_captions_retry_after_429_then_succeed(monkeypatch, tmp_path):
    _install_fake(monkeypatch, ok_on=2)
    waits = []
    data = yf.fetch_video_and_captions("https://youtu.be/abcdefghijk", tmp_path, sleep=waits.append)
    assert data["lang"] == "en" and data["words"][0]["word"] == "so"
    assert waits == [4] and _FakeYDL.calls == 2


def test_captions_give_up_with_rate_limit_error(monkeypatch, tmp_path):
    _install_fake(monkeypatch, ok_on=99)
    waits = []
    with pytest.raises(yf.RateLimitedError):
        yf.fetch_video_and_captions("https://youtu.be/abcdefghijk", tmp_path, sleep=waits.append)
    assert waits == [4, 12]


def test_parse_vtt_inline_timestamps_and_dedup():
    vtt = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:04.000\n"
        "Wait <00:00:01.400><c> look</c><00:00:02.100><c> at this</c>\n\n"
        "00:00:04.000 --> 00:00:05.000\n"
        "Wait look at this\n\n"
        "00:00:06.000 --> 00:00:09.000\n"
        "Second &amp; final line.\n"
    )
    segs, words = yf.parse_vtt(vtt)
    assert len(segs) == 2
    assert segs[0]["text"] == "Wait look at this"
    assert segs[1]["text"] == "Second & final line."
    assert [w["word"] for w in words[:4]] == ["Wait", "look", "at", "this"]
    assert words[1]["start_ms"] == 1400


def test_parse_srv3_xml_formats():
    xml_p = (
        '<?xml version="1.0" encoding="utf-8" ?><timedtext format="3"><body>'
        '<p t="1000" d="2500"><s>Hello </s><s t="500">world</s></p>'
        '</body></timedtext>'
    )
    segs, words = yf.parse_srv3(xml_p)
    assert segs[0]["start_ms"] == 1000 and segs[0]["text"] == "Hello world"
    assert words[1]["start_ms"] == 1500 and words[1]["word"] == "world"


def test_fast_endpoint_uses_audio_whisper_fallback_on_rate_limit(client, auth_headers, config, monkeypatch):
    from clipforge.remote import youtube_fast as _yf

    segs, words = yf.parse_json3(_big_json3())
    monkeypatch.setattr(_yf, "fetch_video_and_captions", lambda *a, **kw: (_ for _ in ()).throw(_yf.RateLimitedError("429")))
    monkeypatch.setattr(_yf, "fetch_audio_and_transcribe_fallback", lambda url, wd, **kw: {
        "video_id": "oGzY5wlbEvA",
        "title": "Recovered clip",
        "duration_ms": 300_000,
        "lang": "en",
        "segments": segs,
        "words": words,
    })

    pid = client.post("/projects", json={"title": "p-429"}, headers=auth_headers).json()["id"]
    r = client.post(
        f"/projects/{pid}/sources/youtube/fast",
        json={"url": "https://youtu.be/oGzY5wlbEvA", "rights_confirmed": True},
        headers=auth_headers,
    )
    assert r.status_code == 202
    dl = r.json()["id"]
    for _ in range(50):
        d = client.get(f"/downloads/{dl}", headers=auth_headers).json()
        if d["status"] != "downloading":
            break
        time.sleep(0.05)
    assert d["status"] == "done", d

    conn = connect(config.db_path)
    try:
        row = conn.execute("SELECT model, status FROM transcripts WHERE source_video_id=?", (d["source_id"],)).fetchone()
        assert row["status"] == "done" and row["model"] == "youtube-audio-whisper"
    finally:
        conn.close()
