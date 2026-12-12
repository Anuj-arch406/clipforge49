"""System endpoints: hardware, disk, preflight."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from clipforge.system.hardware import disk_preflight, probe_disk, probe_hardware


class DiskPreflightRequest(BaseModel):
    path: str
    required_bytes: int = Field(ge=0)
    margin: float = Field(default=1.2, ge=1.0)


class DiskPreflightResponse(BaseModel):
    ok: bool
    message: str


def create_system_router(data_dir: Path, auth_dep) -> APIRouter:
    router = APIRouter(prefix="/system", tags=["system"], dependencies=[Depends(auth_dep)])

    @router.get("/hardware")
    def hardware():
        return probe_hardware().to_dict()

    @router.get("/disk")
    def disk(path: str | None = None):
        target = Path(path) if path else data_dir
        return probe_disk(target).to_dict()

    @router.post("/disk/preflight", response_model=DiskPreflightResponse)
    def preflight(body: DiskPreflightRequest):
        ok, message = disk_preflight(body.path, body.required_bytes, margin=body.margin)
        return DiskPreflightResponse(ok=ok, message=message)

    return router
