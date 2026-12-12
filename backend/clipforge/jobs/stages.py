"""Stage base class and built-in test stages used by M0 acceptance tests."""

from __future__ import annotations

import json
import time
from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Callable

from clipforge.jobs.models import StageResult


class StageContext:
    """Runtime context passed to every stage."""

    def __init__(
        self,
        *,
        job_id: str,
        stage_name: str,
        params: dict[str, Any],
        checkpoint: dict[str, Any],
        data_dir: Path,
        cancel_check: Callable[[], bool],
        db_path: Path | None = None,
    ):
        self.job_id = job_id
        self.stage_name = stage_name
        self.params = params
        self.checkpoint = dict(checkpoint)
        self.data_dir = data_dir
        self.db_path = db_path
        self._cancel_check = cancel_check

    def is_cancelled(self) -> bool:
        return self._cancel_check()


class Stage(ABC):
    name: str

    @abstractmethod
    def run(self, ctx: StageContext) -> StageResult:
        """Execute (or resume) the stage. Must be idempotent w.r.t. checkpoint."""


class TestCountingStage(Stage):
    """Deterministic stage used by M0-B3 / M0-B4 / M0-B5.

    params:
      units (int): total units to process (default 5)
      fail_times (int): number of transient failures before success (default 0)
      fail_deterministic (bool): if True, always fail with non-retryable error
      sleep_ms (int): sleep per unit (default 50)
      counter_file (str): optional path; increments a counter file per unit
    """

    name = "test_counting"

    def run(self, ctx: StageContext) -> StageResult:
        units_total = int(ctx.params.get("units", 5))
        fail_times = int(ctx.params.get("fail_times", 0))
        fail_deterministic = bool(ctx.params.get("fail_deterministic", False))
        sleep_ms = int(ctx.params.get("sleep_ms", 50))
        counter_file = ctx.params.get("counter_file")

        already_done = int(ctx.checkpoint.get("units_done", 0))
        attempts_so_far = int(ctx.checkpoint.get("fail_attempts", 0))

        if fail_deterministic:
            return StageResult(
                units_done=already_done,
                units_total=units_total,
                progress=already_done / max(units_total, 1),
                checkpoint=ctx.checkpoint,
                done=False,
                error="deterministic failure: unsupported input",
                transient=False,
            )

        # Transient failures
        if attempts_so_far < fail_times:
            ctx.checkpoint["fail_attempts"] = attempts_so_far + 1
            return StageResult(
                units_done=already_done,
                units_total=units_total,
                progress=already_done / max(units_total, 1),
                checkpoint=ctx.checkpoint,
                done=False,
                error=f"transient failure #{attempts_so_far + 1}",
                transient=True,
            )

        # Process remaining units one by one, checkpointing each
        for i in range(already_done, units_total):
            if ctx.is_cancelled():
                return StageResult(
                    units_done=i,
                    units_total=units_total,
                    progress=i / max(units_total, 1),
                    checkpoint={"units_done": i, "fail_attempts": attempts_so_far},
                    done=False,
                    error="cancelled",
                    transient=False,
                )

            if sleep_ms:
                time.sleep(sleep_ms / 1000.0)

            if counter_file:
                path = Path(counter_file)
                path.parent.mkdir(parents=True, exist_ok=True)
                current = 0
                if path.exists():
                    try:
                        current = int(path.read_text().strip() or "0")
                    except ValueError:
                        current = 0
                path.write_text(str(current + 1))

            # Checkpoint after each unit
            ctx.checkpoint["units_done"] = i + 1
            ctx.checkpoint["fail_attempts"] = attempts_so_far

            # Return intermediate progress so the worker can persist it
            # (worker will call us again if not done — but for simplicity
            # this stage finishes the remaining units in one call when no
            # cancel). For crash-recovery tests we rely on the counter file
            # and the checkpoint written by the worker after each call.

        return StageResult(
            units_done=units_total,
            units_total=units_total,
            progress=1.0,
            checkpoint={"units_done": units_total, "fail_attempts": attempts_so_far},
            done=True,
        )


class TestNoopStage(Stage):
    name = "test_noop"

    def run(self, ctx: StageContext) -> StageResult:
        return StageResult(
            units_done=1,
            units_total=1,
            progress=1.0,
            checkpoint={},
            done=True,
        )


STAGE_REGISTRY: dict[str, type[Stage]] = {
    TestCountingStage.name: TestCountingStage,
    TestNoopStage.name: TestNoopStage,
}


def get_stage(name: str) -> Stage:
    cls = STAGE_REGISTRY.get(name)
    if cls is None:
        raise KeyError(f"Unknown stage: {name}")
    return cls()
