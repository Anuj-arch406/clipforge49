"""Hardware and disk probes. Never raise when tools are missing."""

from __future__ import annotations

import logging
import os
import platform
import shutil
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)


@dataclass
class GPUInfo:
    name: str | None = None
    vendor: str | None = None  # nvidia | amd | intel | None
    vram_mb: int | None = None
    detected_by: str | None = None


@dataclass
class EncoderInfo:
    name: str
    available: bool
    verified: bool = False
    notes: str | None = None


@dataclass
class HardwareReport:
    cpu_count: int
    cpu_name: str | None
    ram_total_mb: int
    ram_available_mb: int
    platform: str
    gpus: list[GPUInfo] = field(default_factory=list)
    encoders: list[EncoderInfo] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class DiskReport:
    path: str
    total_bytes: int
    used_bytes: int
    free_bytes: int
    free_pct: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def probe_hardware() -> HardwareReport:
    """Return a best-effort hardware report. Never raises."""
    notes: list[str] = []
    cpu_count = os.cpu_count() or 1
    cpu_name = platform.processor() or None
    if not cpu_name:
        cpu_name = platform.machine()

    ram_total_mb = 0
    ram_available_mb = 0
    try:
        import psutil

        vm = psutil.virtual_memory()
        ram_total_mb = int(vm.total / (1024 * 1024))
        ram_available_mb = int(vm.available / (1024 * 1024))
    except Exception as exc:
        notes.append(f"psutil unavailable: {exc}")

    gpus = _detect_gpus(notes)
    encoders = _detect_encoders(notes)

    return HardwareReport(
        cpu_count=cpu_count,
        cpu_name=cpu_name,
        ram_total_mb=ram_total_mb,
        ram_available_mb=ram_available_mb,
        platform=platform.platform(),
        gpus=gpus,
        encoders=encoders,
        notes=notes,
    )


def probe_disk(path: Path | str) -> DiskReport:
    """Disk usage for the filesystem containing `path`."""
    path = Path(path).resolve()
    path.mkdir(parents=True, exist_ok=True)
    usage = shutil.disk_usage(path)
    free_pct = (usage.free / usage.total * 100.0) if usage.total else 0.0
    return DiskReport(
        path=str(path),
        total_bytes=usage.total,
        used_bytes=usage.used,
        free_bytes=usage.free,
        free_pct=round(free_pct, 2),
    )


def disk_preflight(
    path: Path | str,
    required_bytes: int,
    *,
    margin: float = 1.2,
) -> tuple[bool, str]:
    """Return (ok, message). Fails if free space < required * margin."""
    report = probe_disk(path)
    needed = int(required_bytes * margin)
    if report.free_bytes < needed:
        return (
            False,
            f"Insufficient disk space on {report.path}: "
            f"need ~{needed} bytes (including margin), have {report.free_bytes} free",
        )
    return True, f"OK: {report.free_bytes} free, need ~{needed}"


def _detect_gpus(notes: list[str]) -> list[GPUInfo]:
    gpus: list[GPUInfo] = []

    # nvidia-smi
    try:
        out = subprocess.run(
            [
                "nvidia-smi",
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        )
        if out.returncode == 0 and out.stdout.strip():
            for line in out.stdout.strip().splitlines():
                parts = [p.strip() for p in line.split(",")]
                name = parts[0] if parts else None
                vram = None
                if len(parts) > 1:
                    try:
                        vram = int(float(parts[1]))
                    except ValueError:
                        pass
                gpus.append(
                    GPUInfo(
                        name=name,
                        vendor="nvidia",
                        vram_mb=vram,
                        detected_by="nvidia-smi",
                    )
                )
    except FileNotFoundError:
        notes.append("nvidia-smi not found")
    except Exception as exc:
        notes.append(f"nvidia-smi error: {exc}")

    if not gpus:
        notes.append("No GPU detected")
    return gpus


def _detect_encoders(notes: list[str]) -> list[EncoderInfo]:
    """Probe FFmpeg for hardware encoders. Does not run a full test encode in M0."""
    candidates = [
        ("h264_nvenc", "nvidia"),
        ("hevc_nvenc", "nvidia"),
        ("h264_qsv", "intel"),
        ("h264_amf", "amd"),
        ("libx264", "cpu"),
    ]
    available: set[str] = set()
    try:
        out = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        if out.returncode == 0:
            for line in out.stdout.splitlines():
                for name, _ in candidates:
                    if name in line:
                        available.add(name)
        else:
            notes.append("ffmpeg -encoders failed")
    except FileNotFoundError:
        notes.append("ffmpeg not found")
    except Exception as exc:
        notes.append(f"ffmpeg probe error: {exc}")

    return [
        EncoderInfo(
            name=name,
            available=name in available,
            verified=False,  # full test encode deferred to later milestones
            notes=None if name in available else "not reported by ffmpeg",
        )
        for name, _ in candidates
    ]
