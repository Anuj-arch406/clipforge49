"""Runtime configuration for the CLIPFORGE sidecar."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    """Immutable process configuration."""

    host: str
    port: int
    data_dir: Path
    token: str
    log_level: str
    worker_id: str
    lease_seconds: int = 30
    heartbeat_interval: float = 5.0
    max_workers: int = 1  # single worker loop for M0; concurrency later

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def logs_dir(self) -> Path:
        return self.data_dir / "logs"

    @property
    def tmp_dir(self) -> Path:
        return self.data_dir / "tmp"

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"


def load_config(
    *,
    port: int | None = None,
    data_dir: str | Path | None = None,
    token: str | None = None,
    host: str = "127.0.0.1",
    log_level: str = "INFO",
) -> Config:
    """Build Config from arguments and environment.

    Token is preferred from environment CLIPFORGE_TOKEN so it does not appear
    in process listings.
    """
    env_token = os.environ.get("CLIPFORGE_TOKEN")
    resolved_token = token or env_token
    if not resolved_token:
        raise ValueError(
            "Auth token is required. Pass --token or set CLIPFORGE_TOKEN."
        )

    if data_dir is None:
        data_dir = os.environ.get("CLIPFORGE_DATA_DIR", "./clipforge-data")
    data_path = Path(data_dir).resolve()
    data_path.mkdir(parents=True, exist_ok=True)

    resolved_port = port
    if resolved_port is None:
        resolved_port = int(os.environ.get("CLIPFORGE_PORT", "8741"))

    worker_id = os.environ.get("CLIPFORGE_WORKER_ID") or f"worker-{os.getpid()}"

    return Config(
        host=host,
        port=resolved_port,
        data_dir=data_path,
        token=resolved_token,
        log_level=log_level.upper(),
        worker_id=worker_id,
    )
