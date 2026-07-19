import json

import pytest

from gomoku.domain import BoardSnapshot, CellState, MoveResult
from gomoku.evaluation import ReplayMetricAccumulator


def _board(stones=None, *, default=CellState.EMPTY) -> BoardSnapshot:
    rows = [[default for _ in range(15)] for _ in range(15)]
    for (row, col), state in (stones or {}).items():
        rows[row][col] = state
    return BoardSnapshot.from_rows(rows)


def test_frame_roi_whole_board_and_timing_metrics_are_exact() -> None:
    truth = _board({(7, 7): CellState.BLACK, (7, 8): CellState.WHITE})
    metrics = ReplayMetricAccumulator()
    metrics.record_frame(truth, truth, localized=True, processing_ms=10.0)
    missed_white = truth.with_cell((7, 8), CellState.UNKNOWN)
    metrics.record_frame(truth, missed_white, localized=True, processing_ms=30.0)
    summary = metrics.summary(continuous_run_seconds=2.0)
    assert summary.frame_count == 2
    assert summary.board_detection_success_rate == 1.0
    assert summary.black_roi_accuracy == 1.0
    assert summary.white_roi_accuracy == 0.5
    assert summary.empty_roi_accuracy == 1.0
    assert summary.whole_board_accuracy == 0.5
    assert summary.average_processing_ms == 20.0
    assert summary.p95_processing_ms == pytest.approx(29.0)
    assert summary.continuous_run_seconds == 2.0


def test_false_positive_move_occlusion_ai_and_crash_counts() -> None:
    truth = _board()
    prediction = _board({(0, 0): CellState.BLACK, (0, 1): CellState.WHITE})
    metrics = ReplayMetricAccumulator()
    metrics.record_frame(truth, prediction, localized=False, processing_ms=1.0)
    metrics.record_move_detection(expected=True, detected=True)
    metrics.record_move_detection(expected=True, detected=False)
    metrics.record_stabilization(66.0)
    metrics.record_stabilization(100.0)
    metrics.record_occlusion_update(False)
    metrics.record_occlusion_update(True)
    metrics.record_ai_decision(
        truth,
        MoveResult((0, 0), True, "legal", 1.0),
    )
    metrics.record_ai_decision(
        _board({(0, 0): CellState.BLACK}),
        MoveResult((0, 0), True, "occupied", 1.0),
    )
    metrics.record_ai_decision(
        _board({(2, 2): CellState.UNKNOWN}),
        MoveResult((0, 0), True, "invalid input accepted", 1.0),
    )
    metrics.record_crash()
    summary = metrics.summary(continuous_run_seconds=1.0)
    assert summary.black_false_positive_count == 1
    assert summary.white_false_positive_count == 1
    assert summary.new_move_detection_success_rate == 0.5
    assert summary.average_stabilization_ms == 83.0
    assert summary.occlusion_wrong_update_count == 1
    assert summary.ai_illegal_move_count == 1
    assert summary.invalid_board_ai_decision_count == 1
    assert summary.crash_count == 1


def test_metrics_save_versioned_json(tmp_path) -> None:
    accumulator = ReplayMetricAccumulator()
    accumulator.add_note("recorded corners, not automatic detection")
    path = tmp_path / "metrics.json"
    accumulator.summary(continuous_run_seconds=0.0).save(path)
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["notes"] == ["recorded corners, not automatic detection"]


def test_negative_durations_are_rejected() -> None:
    accumulator = ReplayMetricAccumulator()
    with pytest.raises(ValueError):
        accumulator.record_frame(_board(), _board(), localized=True, processing_ms=-1)
    with pytest.raises(ValueError):
        accumulator.record_stabilization(-1)
