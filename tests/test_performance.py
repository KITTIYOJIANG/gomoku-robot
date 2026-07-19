import pytest

from gomoku.performance import (
    PerformanceMonitor,
    PipelineStage,
    ResilientFrameExecutor,
)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_stage_samples_are_bounded_and_report_average_p95_max() -> None:
    monitor = PerformanceMonitor(maximum_samples_per_stage=3)
    for value in (1.0, 2.0, 3.0, 4.0):
        monitor.record(PipelineStage.WARP, value)
    summary = monitor.report(duration_seconds=1.0).stages["warp_ms"]
    assert summary.count == 3
    assert summary.average_ms == 3.0
    assert summary.p95_ms == pytest.approx(3.9)
    assert summary.maximum_ms == 4.0


def test_measure_records_time_and_error_without_swallowing_exception() -> None:
    clock = Clock()
    monitor = PerformanceMonitor(clock=clock)
    with monitor.measure(PipelineStage.AI_SEARCH):
        clock.advance(0.025)
    with pytest.raises(RuntimeError):
        with monitor.measure(PipelineStage.BOARD_VALIDATION):
            clock.advance(0.010)
            raise RuntimeError("test")
    report = monitor.report(duration_seconds=1.0)
    assert report.stages["ai_search_ms"].average_ms == 25.0
    assert report.stages["board_validation_ms"].error_count == 1


def test_successful_frame_records_capture_total_and_processed_count() -> None:
    clock = Clock()
    monitor = PerformanceMonitor(clock=clock)
    executor = ResilientFrameExecutor(
        monitor,
        reconnect=lambda: True,
        clock=clock,
    )

    def capture():
        clock.advance(0.010)
        return "frame"

    def process(frame):
        assert frame == "frame"
        clock.advance(0.020)

    result = executor.run_once(capture, process)
    report = monitor.report(duration_seconds=clock.now)
    assert result.ok
    assert report.processed_frame_count == 1
    assert report.stages["camera_capture_ms"].average_ms == 10.0
    assert report.stages["total_frame_ms"].average_ms == 30.0


def test_disconnect_reconnect_is_throttled_without_sleep() -> None:
    clock = Clock()
    attempts = []
    monitor = PerformanceMonitor(clock=clock)
    executor = ResilientFrameExecutor(
        monitor,
        reconnect=lambda: not attempts.append(clock.now),
        reconnect_interval_seconds=1.0,
        clock=clock,
    )
    first = executor.run_once(lambda: None, lambda _frame: None)
    second = executor.run_once(lambda: None, lambda _frame: None)
    clock.advance(1.0)
    third = executor.run_once(lambda: None, lambda _frame: None)
    assert first.reconnect_attempted
    assert not second.reconnect_attempted
    assert third.reconnect_attempted
    assert attempts == [0.0, 1.0]
    report = monitor.report(duration_seconds=1.0)
    assert report.disconnect_count == 3
    assert report.reconnect_attempt_count == 2


def test_frame_processing_exception_is_contained_and_counted() -> None:
    monitor = PerformanceMonitor()
    executor = ResilientFrameExecutor(monitor, reconnect=lambda: True)
    result = executor.run_once(
        lambda: object(),
        lambda _frame: (_ for _ in ()).throw(ValueError("bad frame")),
    )
    assert not result.ok
    assert result.code == "FRAME_ERROR:ValueError"
    assert monitor.report(duration_seconds=1.0).frame_error_count == 1
