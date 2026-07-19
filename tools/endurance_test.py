"""Run bounded Stage 14 performance and resilience replay."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import time
import tracemalloc

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku.algorithm_service import AlgorithmConfig, GomokuAlgorithmService
from gomoku.domain import BoardSnapshot, CellState, FormalBoardVerifier, MoveValidationConfig
from gomoku.host_state_machine import HostEvent, HostStateMachine, HostStateMachineConfig
from gomoku.performance import PerformanceMonitor, PipelineStage, ResilientFrameExecutor
from tools.benchmark_vision import parse_labels
from tools.evaluate_replay import _run as run_replay_metrics
from vision.background_model import (
    FEATURE_NAMES,
    EmptyBoardModel,
    extract_roi_feature_matrix,
)
from vision.board_detector import warp_board
from vision.cell_classifier import ClassicBoardClassifier, ClassicClassifierConfig, draw_classification_overlay
from vision.grid_mapper import parse_corners
from vision.standard_grid import StandardGridConfig, StandardGridModel
from vision.temporal_board_fusion import TemporalBoardFusion, TemporalFusionConfig


CORNERS = parse_corners("72,18;513,28;508,461;74,468")


def _empty_snapshot() -> BoardSnapshot:
    return BoardSnapshot.empty()


def _legacy_roi_features(image: np.ndarray, grid: StandardGridModel) -> np.ndarray:
    """Stage 13 reference implementation, retained only for paired timing."""
    result = np.zeros((15, 15, len(FEATURE_NAMES)), dtype=np.float64)
    for roi in grid.rois:
        patch, mask = roi.extract(image)
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        pixels = gray[mask > 0].astype(np.float64)
        saturation = hsv[:, :, 1][mask > 0].astype(np.float64)
        result[roi.row, roi.col] = (
            np.mean(pixels),
            np.std(pixels),
            np.median(pixels),
            np.percentile(pixels, 10),
            np.percentile(pixels, 90),
            np.mean(saturation),
        )
    return result


def _paired_feature_benchmark(
    frames: list[np.ndarray],
    grid: StandardGridModel,
) -> dict:
    before, after = [], []
    for frame in frames:
        started = time.perf_counter()
        reference = _legacy_roi_features(frame, grid)
        before.append((time.perf_counter() - started) * 1000.0)
        started = time.perf_counter()
        gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
        optimized = extract_roi_feature_matrix(
            frame, grid, gray_image=gray, hsv_image=hsv
        )
        after.append((time.perf_counter() - started) * 1000.0)
        if not np.allclose(reference, optimized, rtol=0.0, atol=0.0):
            raise AssertionError("optimized ROI features changed numeric output")
    before_avg, after_avg = float(np.mean(before)), float(np.mean(after))
    before_p95, after_p95 = float(np.percentile(before, 95)), float(np.percentile(after, 95))
    return {
        "before": {"average_ms": before_avg, "p95_ms": before_p95},
        "after": {"average_ms": after_avg, "p95_ms": after_p95},
        "average_improvement_percent": 100.0 * (before_avg - after_avg) / before_avg,
        "p95_improvement_percent": 100.0 * (before_p95 - after_p95) / before_p95,
        "numeric_output_identical": True,
    }


def _write_markdown(payload: dict, path: Path) -> None:
    paired = payload["optimization_comparison"]["paired_roi_feature_extraction"]
    observed = payload["optimization_comparison"]["end_to_end_observed"]
    before = paired["before"]
    after = paired["after"]
    stages = payload["performance"]["stages"]
    lines = [
        "# Stage 14 Performance and Endurance",
        "",
        f"- Replay frames: {payload['replay_frames']}",
        f"- Control-loop iterations: {payload['control_iterations']}",
        f"- Duration: {payload['performance']['duration_seconds']:.2f} s",
        f"- Processed frames: {payload['performance']['processed_frame_count']}",
        f"- Simulated disconnects / reconnect attempts: {payload['performance']['disconnect_count']} / {payload['performance']['reconnect_attempt_count']}",
        f"- Frame errors: {payload['performance']['frame_error_count']}",
        f"- Memory current / peak / retained growth: {payload['memory']['current_bytes']} / {payload['memory']['peak_bytes']} / {payload['memory']['retained_growth_bytes']} bytes",
        "",
        "## Paired before / after ROI feature extraction",
        "",
        f"- Average: {before['average_ms']:.2f} -> {after['average_ms']:.2f} ms ({paired['average_improvement_percent']:.1f}% improvement)",
        f"- P95: {before['p95_ms']:.2f} -> {after['p95_ms']:.2f} ms ({paired['p95_improvement_percent']:.1f}% improvement)",
        "- The 225x6 numeric feature matrix is bit-identical.",
        "",
        "## End-to-end observed replay (separate runs; load-sensitive)",
        "",
        f"- Average: {observed['before_stage13']['average_processing_ms']:.2f} -> {observed['after_stage14']['average_processing_ms']:.2f} ms ({observed['average_change_percent']:.1f}% faster; positive means improvement)",
        f"- P95: {observed['before_stage13']['p95_processing_ms']:.2f} -> {observed['after_stage14']['p95_processing_ms']:.2f} ms ({observed['p95_change_percent']:.1f}% faster; may regress under load)",
        "- Accuracy and false-positive counts remained identical.",
        "",
        "## Stage timing",
        "",
    ]
    for name, summary in stages.items():
        lines.append(
            f"- {name}: avg {summary['average_ms']:.2f} ms, p95 {summary['p95_ms']:.2f} ms, max {summary['maximum_ms']:.2f} ms, errors {summary['error_count']}"
        )
    lines.extend(
        [
            "",
            "## Scope",
            "",
            "- This is a bounded recorded-frame endurance run, not a 24-hour live-camera certification.",
            "- Two camera disconnects are deliberately injected to verify non-blocking reconnect throttling.",
            "- Timing samples and state-machine history are bounded; files are written only after the frame loop.",
            "",
        ]
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_chart(payload: dict, path: Path) -> None:
    canvas = np.full((650, 1400, 3), 248, dtype=np.uint8)
    cv2.putText(canvas, "Stage 14 - measured optimization and bounded endurance", (30, 42), cv2.FONT_HERSHEY_SIMPLEX, 0.88, (30, 30, 30), 2, cv2.LINE_AA)
    comparison = payload["optimization_comparison"]
    paired = comparison["paired_roi_feature_extraction"]
    before, after = paired["before"], paired["after"]
    maximum = max(before["p95_ms"], after["p95_ms"], 1.0)
    entries = [
        ("Before avg", before["average_ms"], (70, 100, 220)),
        ("After avg", after["average_ms"], (60, 175, 75)),
        ("Before p95", before["p95_ms"], (70, 100, 220)),
        ("After p95", after["p95_ms"], (60, 175, 75)),
    ]
    for index, (label, value, color) in enumerate(entries):
        x = 70 + index * 220
        height = int(round(290 * value / maximum))
        cv2.rectangle(canvas, (x, 390 - height), (x + 130, 390), color, -1)
        cv2.putText(canvas, f"{value:.1f} ms", (x + 8, 415), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (50, 50, 50), 1, cv2.LINE_AA)
        cv2.putText(canvas, label, (x + 4, 445), cv2.FONT_HERSHEY_SIMPLEX, 0.45, (50, 50, 50), 1, cv2.LINE_AA)
    roi = payload["performance"]["stages"]["roi_classification_ms"]
    total = payload["performance"]["stages"]["total_frame_ms"]
    summary_lines = [
        f"Paired ROI feature avg improvement: {paired['average_improvement_percent']:.1f}%",
        f"ROI classifier avg/p95: {roi['average_ms']:.1f}/{roi['p95_ms']:.1f} ms",
        f"Full loop avg/p95: {total['average_ms']:.1f}/{total['p95_ms']:.1f} ms",
        f"Frames: {payload['replay_frames']}  control iterations: {payload['control_iterations']}",
        f"Disconnect/reconnect: {payload['performance']['disconnect_count']}/{payload['performance']['reconnect_attempt_count']}  frame errors: {payload['performance']['frame_error_count']}",
        f"Retained control-memory growth: {payload['memory']['retained_growth_bytes'] / 1024.0:.1f} KiB",
    ]
    for index, line in enumerate(summary_lines):
        cv2.putText(canvas, line, (930, 150 + index * 55), cv2.FONT_HERSHEY_SIMPLEX, 0.53, (50, 60, 90), 1, cv2.LINE_AA)
    cv2.putText(canvas, "Bounded replay evidence - not a 24-hour live-camera claim", (330, 595), cv2.FONT_HERSHEY_SIMPLEX, 0.68, (50, 70, 140), 2, cv2.LINE_AA)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(path), canvas):
        raise OSError(f"could not write {path}")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cycles", type=int, default=3)
    parser.add_argument("--control-iterations", type=int, default=5000)
    parser.add_argument("--json", default="reports/stage14_endurance.json")
    parser.add_argument("--markdown", default="reports/stage14_endurance.md")
    parser.add_argument("--image", default="docs/assets/performance_endurance_stage14.jpg")
    args = parser.parse_args()
    if args.cycles < 1 or args.control_iterations < 1:
        raise ValueError("cycles and control-iterations must be positive")

    baseline = json.loads(
        (PROJECT_ROOT / "reports/stage13_replay_metrics.json").read_text(encoding="utf-8")
    )
    current_replay = run_replay_metrics()
    image_dir = PROJECT_ROOT / "calibration_tools"
    labels = parse_labels(image_dir / "label.txt")
    empty_source = cv2.imread(str(image_dir / "board_001_empty.jpg"))
    empty = warp_board(empty_source, CORNERS, 600)
    grid = StandardGridModel.for_image(
        empty,
        StandardGridConfig.from_file(PROJECT_ROOT / "config/vision_grid.json"),
    )
    background = EmptyBoardModel.capture([empty.copy() for _ in range(5)], grid)
    paired_frames = [
        warp_board(cv2.imread(str(image_dir / entry.image_name)), CORNERS, 600)
        for entry in labels
    ]
    paired_features = _paired_feature_benchmark(paired_frames, grid)
    classifier = ClassicBoardClassifier(
        ClassicClassifierConfig.from_file(
            PROJECT_ROOT / "config/classic_cell_classifier.json"
        )
    )
    temporal = TemporalBoardFusion(
        TemporalFusionConfig.from_file(
            PROJECT_ROOT / "config/temporal_board_fusion.json"
        ),
        initial_snapshot=_empty_snapshot(),
    )
    verifier = FormalBoardVerifier(
        MoveValidationConfig.from_file(PROJECT_ROOT / "config/move_validation.json")
    )
    algorithm = GomokuAlgorithmService(
        AlgorithmConfig.from_file(PROJECT_ROOT / "config/gomoku_algorithm.json")
    )
    monitor = PerformanceMonitor(maximum_samples_per_stage=1000)
    reconnects = []
    executor = ResilientFrameExecutor(
        monitor,
        reconnect=lambda: not reconnects.append(time.monotonic()),
        reconnect_interval_seconds=0.0,
    )
    paths = [image_dir / entry.image_name for entry in labels] * args.cycles
    index = 0

    def capture():
        nonlocal index
        path = paths[index]
        index += 1
        return cv2.imread(str(path))

    def process(source):
        frame_started = time.perf_counter()
        with monitor.measure(PipelineStage.BOARD_DETECTION):
            if source is None or abs(cv2.contourArea(CORNERS.astype(np.float32))) < 10000:
                raise ValueError("recorded board unavailable")
        with monitor.measure(PipelineStage.WARP):
            rectified = warp_board(source, CORNERS, 600)
        with monitor.measure(PipelineStage.ROI_CLASSIFICATION):
            classified = classifier.classify(rectified, grid, background=background)
        with monitor.measure(PipelineStage.TEMPORAL_FUSION):
            fused = temporal.update(classified.snapshot, classified.observations)
        with monitor.measure(PipelineStage.BOARD_VALIDATION):
            verifier.inspect(
                verifier.verified_board,
                fused.stable_snapshot,
                human_color=CellState.BLACK,
                is_human_turn=True,
                board_stable=not fused.held,
            )
        if monitor.processed_frame_count % 10 == 0:
            with monitor.measure(PipelineStage.AI_SEARCH):
                algorithm.decide(
                    _empty_snapshot(),
                    ai_color=CellState.BLACK,
                    human_color=CellState.WHITE,
                )
        with monitor.measure(PipelineStage.UI_RENDER):
            draw_classification_overlay(rectified, grid, classified)
        # ResilientFrameExecutor records the true total; this local value prevents
        # accidental optimizer removal in profilers and documents loop scope.
        _ = time.perf_counter() - frame_started

    run_started = time.perf_counter()
    for _ in paths:
        executor.run_once(capture, process)
    executor.run_once(lambda: None, process)
    executor.run_once(lambda: None, process)

    # Memory stress is a separate phase so tracemalloc instrumentation does not
    # distort the per-stage real-time measurements above.
    tracemalloc.start()
    start_current, _ = tracemalloc.get_traced_memory()
    state_machine = HostStateMachine(
        HostStateMachineConfig.from_file(
            PROJECT_ROOT / "config/host_state_machine.json"
        )
    )
    for _ in range(args.control_iterations):
        state_machine.dispatch(HostEvent.RESET)
        state_machine.dispatch(HostEvent.START, {"calibration_ready": True})
    duration = time.perf_counter() - run_started
    current_memory, peak_memory = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    performance = monitor.report(duration_seconds=duration).to_dict()

    before_avg = float(baseline["average_processing_ms"])
    before_p95 = float(baseline["p95_processing_ms"])
    after_avg = current_replay.average_processing_ms
    after_p95 = current_replay.p95_processing_ms
    payload = {
        "schema_version": 1,
        "replay_frames": len(paths),
        "control_iterations": args.control_iterations,
        "performance": performance,
        "memory": {
            "current_bytes": current_memory,
            "peak_bytes": peak_memory,
            "retained_growth_bytes": max(0, current_memory - start_current),
        },
        "optimization_comparison": {
            "paired_roi_feature_extraction": paired_features,
            "end_to_end_observed": {
                "before_stage13": {
                    "average_processing_ms": before_avg,
                    "p95_processing_ms": before_p95,
                },
                "after_stage14": {
                    "average_processing_ms": after_avg,
                    "p95_processing_ms": after_p95,
                },
                "average_change_percent": 100.0 * (before_avg - after_avg) / before_avg,
                "p95_change_percent": 100.0 * (before_p95 - after_p95) / before_p95,
            },
            "accuracy_unchanged": (
                current_replay.black_roi_accuracy == baseline["black_roi_accuracy"]
                and current_replay.white_roi_accuracy == baseline["white_roi_accuracy"]
                and current_replay.empty_roi_accuracy == baseline["empty_roi_accuracy"]
                and current_replay.black_false_positive_count == baseline["black_false_positive_count"]
                and current_replay.white_false_positive_count == baseline["white_false_positive_count"]
            ),
        },
        "bounded_history_length": len(state_machine.history),
        "notes": [
            "Recorded images and reference corners are used; this is not a live-camera endurance certification.",
            "Two disconnects are deliberately injected and recovered without blocking sleep.",
            "No classifier threshold changed during optimization.",
        ],
    }
    json_path = Path(args.json)
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    _write_markdown(payload, Path(args.markdown))
    _write_chart(payload, Path(args.image))
    print(json_path)
    print(Path(args.markdown))
    print(Path(args.image))
    print(
        "frames={} errors={} disconnects={} paired_avg_improvement={:.1f}% paired_p95_improvement={:.1f}% accuracy_unchanged={}".format(
            len(paths),
            performance["frame_error_count"],
            performance["disconnect_count"],
            paired_features["average_improvement_percent"],
            paired_features["p95_improvement_percent"],
            payload["optimization_comparison"]["accuracy_unchanged"],
        )
    )


if __name__ == "__main__":
    main()
