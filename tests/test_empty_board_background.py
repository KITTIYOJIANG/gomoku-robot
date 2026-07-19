from __future__ import annotations

import numpy as np
import pytest

from vision.background_model import EmptyBoardModel, EmptyBoardModelService, FEATURE_NAMES
from vision.standard_grid import StandardGridConfig, StandardGridModel


def _grid(margin: float = 1.0) -> StandardGridModel:
    config = StandardGridConfig.from_dict(
        {
            "board_size": 15,
            "board_margin_x": margin,
            "board_margin_y": margin,
            "grid_offset_x": 0,
            "grid_offset_y": 0,
            "grid_scale_x": 1,
            "grid_scale_y": 1,
            "roi_radius": 14,
            "center_radius": 3,
            "edge_radius": 12,
            "cell_overrides": {},
        }
    )
    return StandardGridModel(600, 600, config)


def _frame(value: int, shape=(600, 600, 3)) -> np.ndarray:
    return np.full(shape, value, dtype=np.uint8)


def test_capture_uses_median_and_builds_all_225_roi_references() -> None:
    frames = [_frame(value) for value in (100, 101, 99, 100, 250, 100, 98)]
    corners = np.array([[10, 10], [590, 10], [590, 590], [10, 590]], dtype=float)

    model = EmptyBoardModel.capture(
        frames,
        _grid(),
        minimum_frames=7,
        source_board_corners=corners,
        created_at=123.0,
    )

    assert model.reference_image.shape == (600, 600, 3)
    assert np.all(model.reference_image == 100)
    assert model.roi_features.shape == (15, 15, len(FEATURE_NAMES))
    assert model.roi_features[7, 7, 0] == pytest.approx(100.0)
    assert model.roi_feature_mad[7, 7, 0] == pytest.approx(1.0)
    assert model.frame_count == 7


def test_feature_delta_is_relative_to_each_cells_own_background() -> None:
    grid = _grid()
    model = EmptyBoardModel.capture([_frame(100)] * 5, grid, minimum_frames=5)
    current = _frame(100)
    current[285:315, 285:315] = 40

    delta = model.feature_delta(current, grid)

    assert delta[7, 7, 0] < -40
    assert delta[2, 2, 0] == pytest.approx(0.0)


def test_save_load_and_service_auto_load(tmp_path) -> None:
    path = tmp_path / "calibration" / "empty_board.npz"
    model = EmptyBoardModel.capture([_frame(110)] * 5, _grid(), minimum_frames=5)
    model.save(path)

    service = EmptyBoardModelService(path)

    assert service.available
    assert service.warnings == []
    assert service.model.frame_count == 5
    assert np.array_equal(service.model.reference_image, model.reference_image)


def test_missing_model_is_nonfatal_and_explicit(tmp_path) -> None:
    service = EmptyBoardModelService(tmp_path / "missing.npz")

    assert not service.available
    assert service.warnings == ["EMPTY_BACKGROUND_MISSING"]


def test_grid_change_and_board_movement_request_recapture() -> None:
    corners = np.array([[10, 10], [590, 10], [590, 590], [10, 590]], dtype=float)
    model = EmptyBoardModel.capture(
        [_frame(100)] * 5,
        _grid(),
        minimum_frames=5,
        source_board_corners=corners,
    )

    assert model.validate_grid(_grid()) is None
    assert model.validate_grid(_grid(margin=2.0)) == "EMPTY_BACKGROUND_GRID_CHANGED"
    assert model.movement_warning(corners + 10, threshold_px=25) is None
    assert (
        model.movement_warning(corners + np.array([30, 0]), threshold_px=25)
        == "EMPTY_BACKGROUND_RECAPTURE_REQUIRED"
    )


def test_capture_rejects_too_few_or_mismatched_frames() -> None:
    with pytest.raises(ValueError, match="FRAMES_INSUFFICIENT"):
        EmptyBoardModel.capture([_frame(100)] * 4, _grid(), minimum_frames=5)
    with pytest.raises(ValueError, match="SHAPE_MISMATCH"):
        EmptyBoardModel.capture(
            [_frame(100)] * 4 + [_frame(100, (500, 600, 3))],
            _grid(),
            minimum_frames=5,
        )
