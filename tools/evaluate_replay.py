"""Run the recorded Stage 13 replay baseline and export auditable metrics."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku.algorithm_service import AlgorithmConfig, GomokuAlgorithmService
from gomoku.domain import BoardSnapshot, CellState, FormalBoardVerifier, MoveValidationConfig
from gomoku.evaluation import ReplayMetricAccumulator, ReplayMetrics
from tools.benchmark_vision import parse_labels
from vision.background_model import EmptyBoardModel
from vision.board_detector import warp_board
from vision.cell_classifier import ClassicBoardClassifier, ClassicClassifierConfig
from vision.grid_mapper import parse_corners
from vision.standard_grid import StandardGridConfig, StandardGridModel
from vision.temporal_board_fusion import TemporalBoardFusion, TemporalFusionConfig


CORNERS = parse_corners("72,18;513,28;508,461;74,468")


def _rectified(path: Path) -> np.ndarray:
    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    return warp_board(image, CORNERS, 600)


def _truth(black, white) -> BoardSnapshot:
    rows = [[CellState.EMPTY for _ in range(15)] for _ in range(15)]
    for row, col in black:
        rows[row][col] = CellState.BLACK
    for row, col in white:
        rows[row][col] = CellState.WHITE
    return BoardSnapshot.from_rows(rows)


def _run() -> ReplayMetrics:
    started = time.perf_counter()
    accumulator = ReplayMetricAccumulator()
    image_dir = PROJECT_ROOT / "calibration_tools"
    labels = parse_labels(image_dir / "label.txt")
    empty = _rectified(image_dir / "board_001_empty.jpg")
    grid = StandardGridModel.for_image(
        empty,
        StandardGridConfig.from_file(PROJECT_ROOT / "config/vision_grid.json"),
    )
    background = EmptyBoardModel.capture([empty.copy() for _ in range(5)], grid)
    classifier = ClassicBoardClassifier(
        ClassicClassifierConfig.from_file(
            PROJECT_ROOT / "config/classic_cell_classifier.json"
        )
    )
    for entry in labels:
        frame_started = time.perf_counter()
        try:
            result = classifier.classify(
                _rectified(image_dir / entry.image_name),
                grid,
                background=background,
                frame_id=entry.image_name,
            )
            processing_ms = (time.perf_counter() - frame_started) * 1000.0
            accumulator.record_frame(
                _truth(entry.black, entry.white),
                result.snapshot,
                localized=True,
                processing_ms=processing_ms,
            )
        except Exception:
            accumulator.record_crash()
            accumulator.record_frame(
                _truth(entry.black, entry.white),
                None,
                localized=False,
                processing_ms=(time.perf_counter() - frame_started) * 1000.0,
            )

    move_verifier = FormalBoardVerifier(
        MoveValidationConfig.from_file(PROJECT_ROOT / "config/move_validation.json")
    )
    black_board = _truth({(7, 7)}, set())
    black_move = move_verifier.evaluate(
        black_board, human_color=CellState.BLACK, is_human_turn=True
    )
    accumulator.record_move_detection(expected=True, detected=black_move.accepted)
    white_board = black_board.with_cell((7, 8), CellState.WHITE)
    white_move = move_verifier.evaluate(
        white_board, human_color=CellState.WHITE, is_human_turn=True
    )
    accumulator.record_move_detection(expected=True, detected=white_move.accepted)

    temporal = TemporalBoardFusion(
        TemporalFusionConfig.from_file(
            PROJECT_ROOT / "config/temporal_board_fusion.json"
        ),
        initial_snapshot=_truth(set(), set()),
    )
    for index in range(3):
        stable = temporal.update(black_board)
    if stable.stable_snapshot.at(7, 7) == CellState.BLACK:
        accumulator.record_stabilization(2 * (1000.0 / 30.0))
    frozen_before = temporal.stable_snapshot
    for _ in range(5):
        frozen = temporal.update(white_board, occluded=True)
    accumulator.record_occlusion_update(frozen.stable_snapshot != frozen_before)

    algorithm = GomokuAlgorithmService(
        AlgorithmConfig.from_file(PROJECT_ROOT / "config/gomoku_algorithm.json")
    )
    empty_board = _truth(set(), set())
    accumulator.record_ai_decision(
        empty_board,
        algorithm.decide(
            empty_board, ai_color=CellState.BLACK, human_color=CellState.WHITE
        ),
    )
    accumulator.record_ai_decision(
        black_board,
        algorithm.decide(
            black_board, ai_color=CellState.WHITE, human_color=CellState.BLACK
        ),
    )
    unknown = empty_board.with_cell((3, 3), CellState.UNKNOWN)
    accumulator.record_ai_decision(
        unknown,
        algorithm.decide(
            unknown, ai_color=CellState.BLACK, human_color=CellState.WHITE
        ),
    )
    accumulator.add_note(
        "Board detection rate in this recorded set means successful load and rectification with recorded reference corners; it is not an AprilTag detection-rate claim."
    )
    accumulator.add_note(
        "The low-light frame is intentionally degraded to UNKNOWN, so UNKNOWN counts as incorrect in ROI and whole-board accuracy."
    )
    accumulator.add_note(
        "Move, temporal, occlusion, and AI safety counters use deterministic replay scenarios alongside the 10 labeled images."
    )
    return accumulator.summary(
        continuous_run_seconds=time.perf_counter() - started
    )


def _write_markdown(metrics: ReplayMetrics, path: Path) -> None:
    lines = [
        "# Stage 13 Replay Metrics",
        "",
        f"- Frames: {metrics.frame_count}",
        f"- Board rectification success: {metrics.board_detection_success_rate:.2%}",
        f"- Black ROI recall: {metrics.black_roi_accuracy:.2%}",
        f"- White ROI recall: {metrics.white_roi_accuracy:.2%}",
        f"- Empty ROI accuracy: {metrics.empty_roi_accuracy:.2%}",
        f"- Whole-board exact accuracy: {metrics.whole_board_accuracy:.2%}",
        f"- False black / white: {metrics.black_false_positive_count} / {metrics.white_false_positive_count}",
        f"- New-move detection: {metrics.new_move_detection_success_rate:.2%}",
        f"- Average stabilization: {metrics.average_stabilization_ms:.2f} ms",
        f"- Occlusion wrong updates: {metrics.occlusion_wrong_update_count}",
        f"- AI illegal moves: {metrics.ai_illegal_move_count}",
        f"- Invalid-board AI decisions: {metrics.invalid_board_ai_decision_count}",
        f"- Processing average / p95: {metrics.average_processing_ms:.2f} / {metrics.p95_processing_ms:.2f} ms",
        f"- Crashes: {metrics.crash_count}",
        f"- Replay run duration: {metrics.continuous_run_seconds:.2f} s",
        "",
        "## Measurement notes",
        "",
        *[f"- {note}" for note in metrics.notes],
        "",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_chart(metrics: ReplayMetrics, path: Path) -> None:
    canvas = np.full((620, 1400, 3), 248, dtype=np.uint8)
    cv2.putText(canvas, "Stage 13 - recorded replay baseline (10 labeled frames)", (30, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.88, (30, 30, 30), 2, cv2.LINE_AA)
    bars = [
        ("Rectification", metrics.board_detection_success_rate),
        ("Black recall", metrics.black_roi_accuracy),
        ("White recall", metrics.white_roi_accuracy),
        ("Empty accuracy", metrics.empty_roi_accuracy),
        ("Whole board", metrics.whole_board_accuracy),
        ("Move detect", metrics.new_move_detection_success_rate),
    ]
    for index, (label, value) in enumerate(bars):
        x = 50 + index * 220
        cv2.rectangle(canvas, (x, 100), (x + 120, 410), (225, 225, 225), -1)
        height = int(round(300 * value))
        color = (60, 175, 75) if value >= 0.90 else (40, 150, 225)
        cv2.rectangle(canvas, (x, 400 - height), (x + 120, 400), color, -1)
        cv2.putText(canvas, f"{value:.1%}", (x + 15, 90), cv2.FONT_HERSHEY_SIMPLEX, 0.54, (45, 45, 45), 1, cv2.LINE_AA)
        cv2.putText(canvas, label, (x, 440), cv2.FONT_HERSHEY_SIMPLEX, 0.43, (55, 55, 55), 1, cv2.LINE_AA)
    safety = (
        f"Safety counters  false B/W={metrics.black_false_positive_count}/{metrics.white_false_positive_count}   "
        f"occlusion updates={metrics.occlusion_wrong_update_count}   AI illegal={metrics.ai_illegal_move_count}   "
        f"invalid-board AI={metrics.invalid_board_ai_decision_count}   crashes={metrics.crash_count}"
    )
    cv2.putText(canvas, safety, (45, 510), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (45, 70, 140), 1, cv2.LINE_AA)
    timing = (
        f"Classifier processing avg={metrics.average_processing_ms:.2f} ms  p95={metrics.p95_processing_ms:.2f} ms  "
        f"3-frame stabilization@30fps={metrics.average_stabilization_ms:.2f} ms"
    )
    cv2.putText(canvas, timing, (45, 555), cv2.FONT_HERSHEY_SIMPLEX, 0.56, (55, 55, 55), 1, cv2.LINE_AA)
    cv2.putText(canvas, "Low-light UNKNOWN is counted as incorrect; no accuracy is claimed by visual inspection alone.", (45, 595), cv2.FONT_HERSHEY_SIMPLEX, 0.50, (55, 55, 55), 1, cv2.LINE_AA)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), canvas):
        raise OSError(f"could not write {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", default="reports/stage13_replay_metrics.json")
    parser.add_argument("--markdown", default="reports/stage13_replay_metrics.md")
    parser.add_argument("--image", default="docs/assets/replay_metrics_stage13.jpg")
    args = parser.parse_args()
    metrics = _run()
    metrics.save(args.json)
    _write_markdown(metrics, Path(args.markdown))
    _write_chart(metrics, Path(args.image))
    print(Path(args.json))
    print(Path(args.markdown))
    print(Path(args.image))
    print(
        "black={:.2%} white={:.2%} empty={:.2%} whole={:.2%} false={}/{} crashes={}".format(
            metrics.black_roi_accuracy,
            metrics.white_roi_accuracy,
            metrics.empty_roi_accuracy,
            metrics.whole_board_accuracy,
            metrics.black_false_positive_count,
            metrics.white_false_positive_count,
            metrics.crash_count,
        )
    )


if __name__ == "__main__":
    main()
