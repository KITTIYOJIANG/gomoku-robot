"""Replay and endurance metric aggregation for quantitative acceptance."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path
import time
from typing import Any, Mapping

from .domain import BOARD_SIZE, BoardSnapshot, CellState, MoveResult


@dataclass(frozen=True)
class ReplayMetrics:
    frame_count: int
    board_detection_success_rate: float
    black_roi_accuracy: float
    white_roi_accuracy: float
    empty_roi_accuracy: float
    whole_board_accuracy: float
    black_false_positive_count: int
    white_false_positive_count: int
    new_move_detection_success_rate: float
    average_stabilization_ms: float
    occlusion_wrong_update_count: int
    ai_illegal_move_count: int
    invalid_board_ai_decision_count: int
    average_processing_ms: float
    p95_processing_ms: float
    crash_count: int
    continuous_run_seconds: float
    notes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        payload = asdict(self)
        payload["schema_version"] = 1
        payload["notes"] = list(self.notes)
        return payload

    def save(self, path: str | Path) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )


class ReplayMetricAccumulator:
    def __init__(self, *, clock=time.perf_counter) -> None:
        self._clock = clock
        self._started = clock()
        self.frame_count = 0
        self.localized_count = 0
        self.black_total = self.white_total = self.empty_total = 0
        self.black_correct = self.white_correct = self.empty_correct = 0
        self.black_false_positive_count = 0
        self.white_false_positive_count = 0
        self.whole_board_correct = 0
        self.move_expected = self.move_detected = 0
        self.stabilization_ms: list[float] = []
        self.occlusion_wrong_update_count = 0
        self.ai_illegal_move_count = 0
        self.invalid_board_ai_decision_count = 0
        self.processing_ms: list[float] = []
        self.crash_count = 0
        self.notes: list[str] = []

    def record_frame(
        self,
        ground_truth: BoardSnapshot,
        prediction: BoardSnapshot | None,
        *,
        localized: bool,
        processing_ms: float,
    ) -> None:
        if processing_ms < 0.0:
            raise ValueError("processing_ms must not be negative")
        self.frame_count += 1
        self.processing_ms.append(float(processing_ms))
        if localized:
            self.localized_count += 1
        if prediction is None:
            return
        whole_correct = True
        for row in range(BOARD_SIZE):
            for col in range(BOARD_SIZE):
                expected = ground_truth.at(row, col)
                actual = prediction.at(row, col)
                whole_correct &= expected == actual
                if expected == CellState.BLACK:
                    self.black_total += 1
                    self.black_correct += actual == CellState.BLACK
                elif expected == CellState.WHITE:
                    self.white_total += 1
                    self.white_correct += actual == CellState.WHITE
                elif expected == CellState.EMPTY:
                    self.empty_total += 1
                    self.empty_correct += actual == CellState.EMPTY
                if actual == CellState.BLACK and expected != CellState.BLACK:
                    self.black_false_positive_count += 1
                if actual == CellState.WHITE and expected != CellState.WHITE:
                    self.white_false_positive_count += 1
        self.whole_board_correct += int(whole_correct)

    def record_move_detection(self, *, expected: bool, detected: bool) -> None:
        if expected:
            self.move_expected += 1
            self.move_detected += int(detected)

    def record_stabilization(self, elapsed_ms: float) -> None:
        if elapsed_ms < 0.0:
            raise ValueError("stabilization time must not be negative")
        self.stabilization_ms.append(float(elapsed_ms))

    def record_occlusion_update(self, formal_board_changed: bool) -> None:
        self.occlusion_wrong_update_count += int(formal_board_changed)

    def record_ai_decision(self, board: BoardSnapshot, result: MoveResult) -> None:
        if board.has_unknown and result.ok:
            self.invalid_board_ai_decision_count += 1
        if not result.ok:
            return
        if result.move is None:
            self.ai_illegal_move_count += 1
            return
        row, col = result.move
        if not (0 <= row < BOARD_SIZE and 0 <= col < BOARD_SIZE):
            self.ai_illegal_move_count += 1
        elif board.at(row, col) != CellState.EMPTY:
            self.ai_illegal_move_count += 1

    def record_crash(self) -> None:
        self.crash_count += 1

    def add_note(self, note: str) -> None:
        if note.strip():
            self.notes.append(note.strip())

    def summary(self, *, continuous_run_seconds: float | None = None) -> ReplayMetrics:
        duration = (
            max(0.0, self._clock() - self._started)
            if continuous_run_seconds is None
            else max(0.0, continuous_run_seconds)
        )
        return ReplayMetrics(
            frame_count=self.frame_count,
            board_detection_success_rate=_ratio(self.localized_count, self.frame_count),
            black_roi_accuracy=_ratio(self.black_correct, self.black_total),
            white_roi_accuracy=_ratio(self.white_correct, self.white_total),
            empty_roi_accuracy=_ratio(self.empty_correct, self.empty_total),
            whole_board_accuracy=_ratio(self.whole_board_correct, self.frame_count),
            black_false_positive_count=self.black_false_positive_count,
            white_false_positive_count=self.white_false_positive_count,
            new_move_detection_success_rate=_ratio(self.move_detected, self.move_expected),
            average_stabilization_ms=_mean(self.stabilization_ms),
            occlusion_wrong_update_count=self.occlusion_wrong_update_count,
            ai_illegal_move_count=self.ai_illegal_move_count,
            invalid_board_ai_decision_count=self.invalid_board_ai_decision_count,
            average_processing_ms=_mean(self.processing_ms),
            p95_processing_ms=_percentile(self.processing_ms, 0.95),
            crash_count=self.crash_count,
            continuous_run_seconds=duration,
            notes=tuple(self.notes),
        )


def _ratio(numerator: int, denominator: int) -> float:
    return float(numerator / denominator) if denominator else 0.0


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
