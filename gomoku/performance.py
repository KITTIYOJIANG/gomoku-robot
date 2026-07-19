"""Bounded timing and non-blocking frame-loop resilience primitives."""

from __future__ import annotations

from collections import deque
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from enum import Enum
import json
from pathlib import Path
import time
from typing import Any, Callable, Iterator, Mapping


class PipelineStage(str, Enum):
    CAMERA_CAPTURE = "camera_capture_ms"
    BOARD_DETECTION = "board_detection_ms"
    WARP = "warp_ms"
    ROI_CLASSIFICATION = "roi_classification_ms"
    TEMPORAL_FUSION = "temporal_fusion_ms"
    BOARD_VALIDATION = "board_validation_ms"
    AI_SEARCH = "ai_search_ms"
    UI_RENDER = "ui_render_ms"
    TOTAL_FRAME = "total_frame_ms"


@dataclass(frozen=True)
class StageTimingSummary:
    count: int
    average_ms: float
    p95_ms: float
    maximum_ms: float
    error_count: int


@dataclass(frozen=True)
class PerformanceReport:
    stages: Mapping[str, StageTimingSummary]
    disconnect_count: int
    reconnect_attempt_count: int
    frame_error_count: int
    processed_frame_count: int
    duration_seconds: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "stages": {
                name: asdict(summary) for name, summary in self.stages.items()
            },
            "disconnect_count": self.disconnect_count,
            "reconnect_attempt_count": self.reconnect_attempt_count,
            "frame_error_count": self.frame_error_count,
            "processed_frame_count": self.processed_frame_count,
            "duration_seconds": self.duration_seconds,
        }

    def save(self, path: str | Path) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


class PerformanceMonitor:
    """Keep bounded samples so long-running diagnostics cannot leak memory."""

    def __init__(
        self,
        *,
        maximum_samples_per_stage: int = 2000,
        clock: Callable[[], float] = time.perf_counter,
    ) -> None:
        if maximum_samples_per_stage < 1:
            raise ValueError("maximum_samples_per_stage must be positive")
        self._clock = clock
        self._started = clock()
        self._samples = {
            stage: deque(maxlen=maximum_samples_per_stage) for stage in PipelineStage
        }
        self._errors = {stage: 0 for stage in PipelineStage}
        self.disconnect_count = 0
        self.reconnect_attempt_count = 0
        self.frame_error_count = 0
        self.processed_frame_count = 0

    @contextmanager
    def measure(self, stage: PipelineStage) -> Iterator[None]:
        started = self._clock()
        try:
            yield
        except Exception:
            self._errors[stage] += 1
            raise
        finally:
            self.record(stage, (self._clock() - started) * 1000.0)

    def record(self, stage: PipelineStage, elapsed_ms: float) -> None:
        if elapsed_ms < 0.0:
            raise ValueError("stage elapsed_ms must not be negative")
        self._samples[PipelineStage(stage)].append(float(elapsed_ms))

    def report(self, *, duration_seconds: float | None = None) -> PerformanceReport:
        duration = (
            max(0.0, self._clock() - self._started)
            if duration_seconds is None
            else max(0.0, duration_seconds)
        )
        stages = {}
        for stage in PipelineStage:
            samples = list(self._samples[stage])
            stages[stage.value] = StageTimingSummary(
                count=len(samples),
                average_ms=_mean(samples),
                p95_ms=_percentile(samples, 0.95),
                maximum_ms=max(samples, default=0.0),
                error_count=self._errors[stage],
            )
        return PerformanceReport(
            stages=stages,
            disconnect_count=self.disconnect_count,
            reconnect_attempt_count=self.reconnect_attempt_count,
            frame_error_count=self.frame_error_count,
            processed_frame_count=self.processed_frame_count,
            duration_seconds=duration,
        )


@dataclass(frozen=True)
class FrameExecutionResult:
    ok: bool
    code: str
    reconnect_attempted: bool = False


class ResilientFrameExecutor:
    """Catch per-frame failures and schedule reconnects without blocking sleep."""

    def __init__(
        self,
        monitor: PerformanceMonitor,
        *,
        reconnect: Callable[[], bool],
        reconnect_interval_seconds: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if reconnect_interval_seconds < 0.0:
            raise ValueError("reconnect interval must not be negative")
        self.monitor = monitor
        self._reconnect = reconnect
        self._reconnect_interval_seconds = reconnect_interval_seconds
        self._clock = clock
        self._next_reconnect_at = 0.0

    def run_once(
        self,
        capture: Callable[[], Any | None],
        process: Callable[[Any], None],
    ) -> FrameExecutionResult:
        total_started = self._clock()
        try:
            with self.monitor.measure(PipelineStage.CAMERA_CAPTURE):
                frame = capture()
            if frame is None:
                self.monitor.disconnect_count += 1
                attempted = False
                now = self._clock()
                if now >= self._next_reconnect_at:
                    attempted = True
                    self.monitor.reconnect_attempt_count += 1
                    try:
                        self._reconnect()
                    except Exception:
                        self.monitor.frame_error_count += 1
                    self._next_reconnect_at = now + self._reconnect_interval_seconds
                return FrameExecutionResult(False, "CAMERA_DISCONNECTED", attempted)
            process(frame)
            self.monitor.processed_frame_count += 1
            return FrameExecutionResult(True, "OK")
        except Exception as exc:
            self.monitor.frame_error_count += 1
            return FrameExecutionResult(False, f"FRAME_ERROR:{type(exc).__name__}")
        finally:
            self.monitor.record(
                PipelineStage.TOTAL_FRAME,
                max(0.0, (self._clock() - total_started) * 1000.0),
            )


def _mean(values: list[float]) -> float:
    return float(sum(values) / len(values)) if values else 0.0


def _percentile(values: list[float], quantile: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    position = (len(ordered) - 1) * quantile
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return float(ordered[lower] * (1.0 - weight) + ordered[upper] * weight)
