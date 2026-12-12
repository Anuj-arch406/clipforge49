"""Health endpoint — intentionally unauthenticated."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from clipforge import __version__

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: str
    version: str
    db: str


def create_health_router(db_ok: bool) -> APIRouter:
    @router.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        return HealthResponse(
            status="ok" if db_ok else "degraded",
            version=__version__,
            db="ok" if db_ok else "error",
        )

    return router
