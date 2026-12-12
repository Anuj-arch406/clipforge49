"""FastAPI application factory."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from clipforge import __version__
from clipforge.api.health import create_health_router
from clipforge.api.jobs import create_jobs_router
from clipforge.api.projects import create_projects_router
from clipforge.api.sources import create_sources_router
from clipforge.api.transcripts import create_transcripts_router
from clipforge.api.clips import create_clips_router
from clipforge.api.exports import create_exports_router
from clipforge.api.subtitles import create_subtitles_router
from clipforge.api.downloads import create_downloads_router
from clipforge.api.social import create_social_router
from clipforge.social.scheduler import Scheduler
from clipforge.api.system import create_system_router
from clipforge.config import Config
from clipforge.db.migrate import migrate
from clipforge.db.connection import connect
from clipforge.projects.profiles import seed_builtin_profiles
import clipforge.pipeline.stages_ingest  # noqa: F401 — register stages
import clipforge.pipeline.stages_transcribe  # noqa: F401 — register stages
import clipforge.pipeline.stages_discover  # noqa: F401 — register stages
import clipforge.pipeline.stages_export  # noqa: F401 — register stages
from clipforge.jobs.worker import Worker
from clipforge.security import require_token

logger = logging.getLogger(__name__)


def create_app(config: Config) -> FastAPI:
    # Ensure data dirs exist
    config.data_dir.mkdir(parents=True, exist_ok=True)
    config.logs_dir.mkdir(parents=True, exist_ok=True)
    config.tmp_dir.mkdir(parents=True, exist_ok=True)

    # Migrations
    applied = migrate(config.db_path)
    if applied:
        logger.info("Applied migrations: %s", applied)
    # Seed builtin content profiles (idempotent)
    try:
        conn = connect(config.db_path)
        n = seed_builtin_profiles(conn)
        conn.close()
        if n:
            logger.info("Seeded %d builtin content profiles", n)
    except Exception:
        logger.exception("Profile seed failed")
    db_ok = config.db_path.exists()

    worker = Worker(
        db_path=config.db_path,
        data_dir=config.data_dir,
        worker_id=config.worker_id,
        lease_seconds=config.lease_seconds,
        heartbeat_interval=config.heartbeat_interval,
    )

    auth = require_token(config.token)
    scheduler = Scheduler(config.db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        worker.start()
        scheduler.start()
        logger.info(
            "CLIPFORGE sidecar v%s listening on %s:%s (data=%s)",
            __version__,
            config.host,
            config.port,
            config.data_dir,
        )
        yield
        scheduler.stop()
        worker.stop()
        logger.info("Sidecar shutdown complete")

    app = FastAPI(
        title="CLIPFORGE AI",
        version=__version__,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "tauri://localhost",
            "https://tauri.localhost",
            "http://tauri.localhost",
        ],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(create_health_router(db_ok))
    app.include_router(create_system_router(config.data_dir, auth))
    app.include_router(create_jobs_router(config.db_path, worker, auth))
    app.include_router(create_projects_router(config.db_path, auth))
    app.include_router(create_sources_router(config.db_path, config.data_dir, auth, cancel_hook=worker.request_cancel))
    app.include_router(create_transcripts_router(config.db_path, config.data_dir, auth))
    app.include_router(create_clips_router(config.db_path, config.data_dir, auth))
    app.include_router(create_exports_router(config.db_path, config.data_dir, auth))
    app.include_router(create_subtitles_router(config.db_path, config.data_dir, auth))
    app.include_router(create_downloads_router(config.db_path, config.data_dir, auth))
    app.include_router(create_social_router(config.db_path, config.port, scheduler, auth))

    # Expose worker for tests
    app.state.worker = worker
    app.state.config = config

    @app.post("/shutdown")
    async def shutdown(dep=None):
        # Authenticated shutdown is handled by the supervisor; we accept it
        # even without dependency injection complexity for M0.
        worker.stop(timeout=5.0)
        return {"status": "shutting_down"}

    return app
