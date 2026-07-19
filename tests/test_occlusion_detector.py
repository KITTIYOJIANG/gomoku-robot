from pathlib import Path

import cv2
import numpy as np

from gomoku.domain import BoardSnapshot, CellState
from vision.background_model import EmptyBoardModel
from vision.occlusion_detector import BoardOcclusionDetector, OcclusionConfig, OcclusionState
from vision.standard_grid import StandardGridConfig, StandardGridModel
from vision.temporal_board_fusion import TemporalBoardFusion, TemporalFusionConfig


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _scene() -> tuple[np.ndarray, StandardGridModel]:
    rng = np.random.default_rng(7)
    base = np.full((600, 600, 3), (120, 170, 190), dtype=np.int16)
    noise = rng.integers(-5, 6, size=base.shape[:2], dtype=np.int16)[:, :, None]
    image = np.clip(base + noise, 0, 255).astype(np.uint8)
    grid = StandardGridModel.for_image(
        image,
        StandardGridConfig.from_dict(
            {
                "board_size": 15,
                "board_margin_x": 30,
                "board_margin_y": 30,
                "roi_radius": 14,
                "center_radius": 3,
                "edge_radius": 12,
            }
        ),
    )
    for row in range(15):
        cv2.line(
            image,
            tuple(int(round(v)) for v in grid.point(row, 0)),
            tuple(int(round(v)) for v in grid.point(row, 14)),
            (65, 85, 95),
            2,
        )
    for col in range(15):
        cv2.line(
            image,
            tuple(int(round(v)) for v in grid.point(0, col)),
            tuple(int(round(v)) for v in grid.point(14, col)),
            (65, 85, 95),
            2,
        )
    return image, grid


def _snapshot(
    overrides: dict[tuple[int, int], CellState] | None = None,
) -> BoardSnapshot:
    rows = [[CellState.EMPTY for _ in range(15)] for _ in range(15)]
    for (row, col), state in (overrides or {}).items():
        rows[row][col] = state
    return BoardSnapshot.from_rows(rows, captured_at=1.0, confidence=0.90)


def _detector() -> BoardOcclusionDetector:
    return BoardOcclusionDetector(
        OcclusionConfig.from_file(PROJECT_ROOT / "config/board_occlusion.json")
    )


def _background(image: np.ndarray, grid: StandardGridModel) -> EmptyBoardModel:
    return EmptyBoardModel.capture([image.copy() for _ in range(5)], grid)


def test_clear_board_and_global_brightness_shift_are_not_occluded() -> None:
    image, grid = _scene()
    background = _background(image, grid)
    detector = _detector()
    clear = detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    brighter = np.clip(image.astype(np.int16) + 30, 0, 255).astype(np.uint8)
    shifted = detector.update(
        brighter,
        grid,
        raw_snapshot=_snapshot(),
        stable_snapshot=_snapshot(),
        background=background,
    )
    assert clear.state == OcclusionState.CLEAR
    assert shifted.state == OcclusionState.CLEAR
    assert not shifted.occluded


def test_large_static_occluder_is_detected_and_stays_occluded() -> None:
    image, grid = _scene()
    background = _background(image, grid)
    detector = _detector()
    detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    hand = image.copy()
    cv2.rectangle(hand, (120, 100), (500, 500), (35, 55, 80), -1)
    first = detector.update(
        hand, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    second = detector.update(
        hand, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    assert first.state == OcclusionState.OCCLUDED
    assert second.state == OcclusionState.OCCLUDED
    assert {"MANY_ROIS_CHANGED", "LARGE_BACKGROUND_DIFFERENCE"} <= set(second.reasons)


def test_recovery_requires_consecutive_clear_frames() -> None:
    image, grid = _scene()
    background = _background(image, grid)
    detector = _detector()
    detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    hand = image.copy()
    cv2.rectangle(hand, (100, 100), (500, 500), (20, 30, 40), -1)
    detector.update(
        hand, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    one = detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    two = detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    three = detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    assert one.state == OcclusionState.RECOVERING
    assert two.state == OcclusionState.RECOVERING
    assert three.state == OcclusionState.CLEAR
    assert not three.occluded


def test_many_existing_stones_disappearing_is_a_critical_trigger() -> None:
    image, grid = _scene()
    stable = _snapshot(
        {(7, 7): CellState.BLACK, (7, 8): CellState.WHITE, (8, 7): CellState.BLACK}
    )
    result = _detector().update(
        image,
        grid,
        raw_snapshot=_snapshot(),
        stable_snapshot=stable,
        background=_background(image, grid),
    )
    assert result.occluded
    assert result.metrics.disappeared_stone_ratio == 1.0
    assert "MANY_STONES_DISAPPEARED" in result.reasons


def test_localization_loss_blur_and_arm_busy_are_critical_triggers() -> None:
    image, grid = _scene()
    background = _background(image, grid)

    localization = _detector().update(
        image,
        grid,
        raw_snapshot=_snapshot(),
        stable_snapshot=_snapshot(),
        background=background,
        localization_valid=False,
    )
    assert localization.occluded
    assert "LOCALIZATION_LOST" in localization.reasons

    blur_detector = _detector()
    blur_detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    blurred = cv2.GaussianBlur(image, (51, 51), 0)
    blur = blur_detector.update(
        blurred,
        grid,
        raw_snapshot=_snapshot(),
        stable_snapshot=_snapshot(),
        background=background,
    )
    assert blur.occluded
    assert "IMAGE_BLURRED" in blur.reasons

    arm_detector = _detector()
    arm_detector.set_arm_busy(True)
    arm = arm_detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    assert arm.occluded
    assert "ARM_BUSY" in arm.reasons


def test_occlusion_signal_freezes_temporal_formal_board() -> None:
    image, grid = _scene()
    background = _background(image, grid)
    detector = _detector()
    detector.update(
        image, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )
    hand = image.copy()
    cv2.rectangle(hand, (100, 100), (500, 500), (20, 30, 40), -1)
    occlusion = detector.update(
        hand, grid, raw_snapshot=_snapshot(), stable_snapshot=_snapshot(), background=background
    )

    fusion = TemporalBoardFusion(
        TemporalFusionConfig.from_file(PROJECT_ROOT / "config/temporal_board_fusion.json"),
        initial_snapshot=_snapshot(),
    )
    fake_black = _snapshot({(7, 7): CellState.BLACK})
    for _ in range(5):
        temporal = fusion.update(fake_black, occluded=occlusion.occluded)
    assert temporal.reason == "OCCLUDED"
    assert temporal.stable_snapshot.at(7, 7) == CellState.EMPTY
