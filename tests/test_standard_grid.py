from __future__ import annotations

import numpy as np
import pytest

from vision.standard_grid import StandardGridConfig, StandardGridModel, draw_grid_rois


def _config(**updates) -> StandardGridConfig:
    data = {
        "board_size": 15,
        "board_margin_x": 1,
        "board_margin_y": 1,
        "grid_offset_x": 0,
        "grid_offset_y": 0,
        "grid_scale_x": 1,
        "grid_scale_y": 1,
        "roi_radius": 14,
        "center_radius": 3,
        "edge_radius": 12,
        "cell_overrides": {},
    }
    data.update(updates)
    return StandardGridConfig.from_dict(data)


def test_generates_225_points_with_canonical_coordinate_direction() -> None:
    model = StandardGridModel(600, 600, _config())

    assert model.points.shape == (15, 15, 2)
    assert len(model.rois) == 225
    assert model.point(0, 0) == pytest.approx((1.0, 1.0))
    assert model.point(14, 14) == pytest.approx((598.0, 598.0))
    assert model.point(0, 1)[0] > model.point(0, 0)[0]
    assert model.point(1, 0)[1] > model.point(0, 0)[1]


def test_margin_offset_scale_and_per_cell_override_are_applied() -> None:
    model = StandardGridModel(
        600,
        600,
        _config(
            board_margin_x=20,
            board_margin_y=30,
            grid_offset_x=5,
            grid_offset_y=-3,
            grid_scale_x=0.9,
            grid_scale_y=0.8,
            roi_radius=10,
            edge_radius=9,
            cell_overrides={"7,7": {"offset": [2, -4], "roi_radius": 10}},
        ),
    )

    center = model.point(7, 7)
    assert center == pytest.approx((306.5, 292.5))
    assert model.roi(7, 7).radius == 10
    assert model.roi(0, 0).radius == 9


def test_corner_roi_is_clipped_and_extracts_circular_mask() -> None:
    image = np.full((600, 600, 3), 127, dtype=np.uint8)
    model = StandardGridModel.for_image(image, _config())

    patch, mask = model.roi(0, 0).extract(image)
    stats = model.roi_statistics(image, 0, 0)

    assert patch.shape[:2] == mask.shape
    assert model.roi(0, 0).x0 == 0
    assert model.roi(0, 0).y0 == 0
    assert np.count_nonzero(mask) > 0
    assert stats["gray_mean"] == pytest.approx(127.0)


def test_repeated_frame_processing_reuses_read_only_roi_masks() -> None:
    model = StandardGridModel(600, 600, _config())
    first = model.roi_mask(7, 7)
    second = model.roi_mask(7, 7)
    assert first is second
    assert not first.flags.writeable
    assert np.array_equal(first, model.roi(7, 7).extract(np.zeros((600, 600), dtype=np.uint8))[1])


def test_roi_diameter_must_be_smaller_than_grid_spacing() -> None:
    with pytest.raises(ValueError, match="diameter"):
        StandardGridModel(300, 300, _config(roi_radius=15))


def test_nearest_point_and_debug_overlay() -> None:
    image = np.zeros((600, 600, 3), dtype=np.uint8)
    model = StandardGridModel.for_image(image, _config())
    x, y = model.point(9, 4)

    assert model.nearest_coord(x + 1, y - 1, maximum_distance=5) == (9, 4)
    assert model.nearest_coord(-100, -100, maximum_distance=5) is None
    overlay = draw_grid_rois(image, model, selected=(9, 4))
    assert overlay.shape == image.shape
    assert np.count_nonzero(overlay) > 0
