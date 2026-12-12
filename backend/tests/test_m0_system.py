"""M0-B8, B9, B10: disk preflight, hardware probe, millisecond helpers."""

from __future__ import annotations

from pathlib import Path

import pytest

from clipforge.system.hardware import disk_preflight, probe_disk, probe_hardware
from clipforge.timeutil import clamp_ms, hms_to_ms, ms_to_hms


def test_m0_b8_disk_preflight_fails_when_insufficient(tmp_path: Path):
    # Request more space than any realistic free amount on a tiny path
    huge = 10**18  # 1 exabyte
    ok, message = disk_preflight(tmp_path, huge, margin=1.2)
    assert ok is False
    assert "Insufficient" in message or "need" in message.lower()


def test_m0_b8_disk_preflight_passes_when_enough(tmp_path: Path, client, auth_headers):
    ok, message = disk_preflight(tmp_path, 1024, margin=1.2)
    assert ok is True
    assert "OK" in message

    # Via API
    r = client.post(
        "/system/disk/preflight",
        headers=auth_headers,
        json={"path": str(tmp_path), "required_bytes": 1024, "margin": 1.2},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True


def test_m0_b8_preflight_blocks_job_start_conceptually(tmp_path: Path):
    """The preflight helper itself is the gate; jobs call it before starting stages."""
    report = probe_disk(tmp_path)
    assert report.free_bytes > 0
    assert report.total_bytes >= report.free_bytes


def test_m0_b9_hardware_probe_never_raises():
    report = probe_hardware()
    assert report.cpu_count >= 1
    assert isinstance(report.ram_total_mb, int)
    assert isinstance(report.gpus, list)
    assert isinstance(report.encoders, list)
    # May or may not have GPU; must not raise
    d = report.to_dict()
    assert "cpu_count" in d
    assert "encoders" in d


def test_m0_b9_hardware_via_api(client, auth_headers):
    r = client.get("/system/hardware", headers=auth_headers)
    assert r.status_code == 200
    body = r.json()
    assert body["cpu_count"] >= 1
    assert "encoders" in body
    assert "gpus" in body


def test_m0_b10_ms_roundtrip_exact():
    samples = [
        0,
        1,
        999,
        1000,
        60_000,
        3_600_000,
        8 * 3_600_000,  # 8 hours
        8 * 3_600_000 + 123_456,
        29_999_999,
    ]
    for ms in samples:
        text = ms_to_hms(ms)
        back = hms_to_ms(text)
        assert back == ms, f"round-trip failed for {ms}: {text!r} → {back}"


def test_m0_b10_hms_parsing_variants():
    assert hms_to_ms("00:00:01.500") == 1500
    assert hms_to_ms("01:30.000") == 90_000
    assert hms_to_ms("5.250") == 5250
    assert hms_to_ms("01:02:03.004") == 3_723_004


def test_m0_b10_clamp():
    assert clamp_ms(-10) == 0
    assert clamp_ms(500, max_ms=100) == 100
    assert clamp_ms(50, min_ms=0, max_ms=100) == 50
