"""Shared fixtures for CLIPFORGE backend tests."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from clipforge.app import create_app
from clipforge.config import Config
from clipforge.logging_setup import setup_logging


@pytest.fixture
def tmp_data_dir(tmp_path: Path) -> Path:
    d = tmp_path / "clipforge-data"
    d.mkdir()
    return d


@pytest.fixture
def test_token() -> str:
    return "test-token-m0-acceptance"


@pytest.fixture
def config(tmp_data_dir: Path, test_token: str) -> Config:
    return Config(
        host="127.0.0.1",
        port=18741,
        data_dir=tmp_data_dir,
        token=test_token,
        log_level="WARNING",
        worker_id="test-worker-1",
        lease_seconds=5,  # short leases for recovery tests
        heartbeat_interval=1.0,
    )


@pytest.fixture
def app(config: Config):
    setup_logging(config.logs_dir, "WARNING")
    application = create_app(config)
    yield application
    # Stop worker cleanly
    worker = getattr(application.state, "worker", None)
    if worker:
        worker.stop(timeout=3.0)


@pytest.fixture
def client(app):
    # Context manager form runs lifespan (starts/stops the worker)
    with TestClient(app) as c:
        yield c


@pytest.fixture
def auth_headers(test_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {test_token}"}
