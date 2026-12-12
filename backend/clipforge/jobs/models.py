"""Job and stage data models (plain dataclasses / TypedDicts)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Job:
    id: str
    project_id: str | None
    kind: str
    status: str
    priority: int
    attempts: int
    max_attempts: int
    run_after: str
    lease_owner: str | None
    lease_expires_at: str | None
    last_error: str | None
    params_json: str
    created_at: str
    updated_at: str
    finished_at: str | None


@dataclass
class JobStage:
    id: str
    job_id: str
    stage: str
    ordinal: int
    status: str
    progress: float
    units_done: int
    units_total: int
    attempts: int
    checkpoint_json: str
    error: str | None
    started_at: str | None
    finished_at: str | None


@dataclass
class JobEvent:
    id: str
    job_id: str
    ts: str
    level: str
    message: str
    data_json: str = "{}"


# Stage interface used by the worker
@dataclass
class StageResult:
    """Returned by a stage after processing one or more units."""

    units_done: int
    units_total: int
    progress: float  # 0.0 – 1.0
    checkpoint: dict[str, Any] = field(default_factory=dict)
    done: bool = False  # True when the whole stage is finished
    error: str | None = None
    transient: bool = False  # True → retryable; False → deterministic failure
