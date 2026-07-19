from pathlib import Path

import cv2
import numpy as np

from gomoku.domain import CellState
from tools.benchmark_vision import parse_labels
from vision.background_model import EmptyBoardModel
from vision.board_detector import warp_board
from vision.cell_classifier import ClassicBoardClassifier, ClassicClassifierConfig
from vision.grid_mapper import parse_corners
from vision.standard_grid import StandardGridConfig, StandardGridModel


PROJECT_ROOT = Path(__file__).resolve().parents[1]
BENCHMARK_CORNERS = parse_corners("72,18;513,28;508,461;74,468")


def _config() -> ClassicClassifierConfig:
    return ClassicClassifierConfig.from_file(PROJECT_ROOT / "config/classic_cell_classifier.json")


def _synthetic_grid() -> tuple[np.ndarray, StandardGridModel]:
    image = np.full((600, 600, 3), (115, 170, 190), dtype=np.uint8)
    config = StandardGridConfig.from_dict(
        {
            "board_size": 15,
            "board_margin_x": 30,
            "board_margin_y": 30,
            "roi_radius": 14,
            "center_radius": 3,
            "edge_radius": 12,
        }
    )
    grid = StandardGridModel.for_image(image, config)
    for row in range(15):
        cv2.line(
            image,
            tuple(int(round(v)) for v in grid.point(row, 0)),
            tuple(int(round(v)) for v in grid.point(row, 14)),
            (70, 95, 105),
            1,
        )
    for col in range(15):
        cv2.line(
            image,
            tuple(int(round(v)) for v in grid.point(0, col)),
            tuple(int(round(v)) for v in grid.point(14, col)),
            (70, 95, 105),
            1,
        )
    return image, grid


def _background(image: np.ndarray, grid: StandardGridModel) -> EmptyBoardModel:
    return EmptyBoardModel.capture([image.copy() for _ in range(5)], grid)


def _rectified(name: str) -> np.ndarray:
    source = cv2.imread(str(PROJECT_ROOT / "calibration_tools" / name))
    assert source is not None
    return warp_board(source, BENCHMARK_CORNERS, 600)


def test_classifier_emits_structured_four_state_observations() -> None:
    empty, grid = _synthetic_grid()
    current = empty.copy()
    cv2.circle(current, tuple(int(round(v)) for v in grid.point(7, 7)), 20, (25, 25, 25), -1)
    cv2.circle(current, tuple(int(round(v)) for v in grid.point(8, 7)), 20, (235, 235, 235), -1)

    result = ClassicBoardClassifier(_config()).classify(
        current,
        grid,
        background=_background(empty, grid),
        frame_id="synthetic",
    )

    assert len(result.observations) == 225
    assert result.snapshot.at(7, 7) == CellState.BLACK
    assert result.snapshot.at(8, 7) == CellState.WHITE
    assert result.snapshot.frame_id == "synthetic"
    assert result.mode == "MODE_CLASSIC"
    for observation in result.observations:
        assert 0.0 <= observation.confidence <= 1.0
        assert {
            "gray_mean",
            "center_gray_mean",
            "dark_ratio",
            "bright_ratio",
            "edge_strength",
            "background_delta_mean",
            "circularity",
            "lab_l_mean",
        } <= observation.features.keys()


def test_missing_background_runs_with_explicit_warning() -> None:
    empty, grid = _synthetic_grid()
    result = ClassicBoardClassifier(_config()).classify(empty, grid)
    assert "EMPTY_BACKGROUND_MISSING" in result.warnings
    assert len(result.observations) == 225


def test_spatially_unstable_lighting_degrades_entire_frame_to_unknown() -> None:
    empty, grid = _synthetic_grid()
    changed = empty.copy().astype(np.int16)
    changed[:, :300] -= 80
    changed[:, 300:] += 50
    changed = np.clip(changed, 0, 255).astype(np.uint8)

    result = ClassicBoardClassifier(_config()).classify(
        changed, grid, background=_background(empty, grid)
    )

    assert "FRAME_LIGHTING_UNSTABLE" in result.warnings
    assert result.snapshot.count(CellState.UNKNOWN) == 225


def test_edge_and_corner_rois_do_not_crash() -> None:
    empty, grid = _synthetic_grid()
    current = empty.copy()
    for coord, color in (
        ((0, 0), (20, 20, 20)),
        ((0, 14), (20, 20, 20)),
        ((14, 0), (240, 240, 240)),
        ((14, 14), (240, 240, 240)),
    ):
        cv2.circle(current, tuple(int(round(v)) for v in grid.point(*coord)), 20, color, -1)
    result = ClassicBoardClassifier(_config()).classify(
        current, grid, background=_background(empty, grid)
    )
    assert len(result.observations) == 225


def test_rectified_replay_is_false_positive_safe_and_low_light_is_unknown() -> None:
    labels = parse_labels(PROJECT_ROOT / "calibration_tools/label.txt")
    empty = _rectified("board_001_empty.jpg")
    grid_config = StandardGridConfig.from_file(PROJECT_ROOT / "config/vision_grid.json")
    grid = StandardGridModel.for_image(empty, grid_config)
    background = _background(empty, grid)
    classifier = ClassicBoardClassifier(_config())
    totals = {"black_hit": 0, "white_hit": 0, "black_gt": 0, "white_gt": 0}

    for entry in labels:
        result = classifier.classify(_rectified(entry.image_name), grid, background=background)
        predicted_black = {
            (row, col)
            for row in range(15)
            for col in range(15)
            if result.snapshot.at(row, col) == CellState.BLACK
        }
        predicted_white = {
            (row, col)
            for row in range(15)
            for col in range(15)
            if result.snapshot.at(row, col) == CellState.WHITE
        }
        assert not (predicted_black - entry.black), entry.image_name
        assert not (predicted_white - entry.white), entry.image_name
        if entry.image_name == "board_007_low_light.jpg":
            assert "FRAME_LIGHTING_UNSTABLE" in result.warnings
            assert result.snapshot.count(CellState.UNKNOWN) == 225
        totals["black_hit"] += len(predicted_black & entry.black)
        totals["white_hit"] += len(predicted_white & entry.white)
        totals["black_gt"] += len(entry.black)
        totals["white_gt"] += len(entry.white)

    assert totals == {"black_hit": 19, "white_hit": 11, "black_gt": 22, "white_gt": 15}
