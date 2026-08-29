from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np

from localization import AprilTagBoardLayout, AprilTagDetector, BoardLocalizer
from localization.models import DetectionBatch, LocalizationStatus, TagDetection
from tools.apriltag_localization_demo import run_demo


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def test_project_layout_uses_installed_tag_ids_in_fixed_role_order():
    layout = AprilTagBoardLayout.from_file(PROJECT_ROOT / "config" / "apriltag_board.json")

    assert layout.tag_family == "tag16h5"
    assert layout.allowed_tag_ids == {15, 16, 17, 18}
    assert layout.tags[15].role == "top_left"
    assert layout.tags[16].role == "top_right"
    assert layout.tags[17].role == "bottom_right"
    assert layout.tags[18].role == "bottom_left"


def test_localizer_recovers_known_planar_projection():
    layout = _test_layout()
    h_expected = np.array(
        [[780.0, 35.0, 100.0], [20.0, 650.0, 80.0], [0.02, 0.01, 1.0]],
        dtype=np.float64,
    )
    detections = []
    for tag_id in sorted(layout.allowed_tag_ids):
        object_corners = layout.tag_object_corners(tag_id)
        image_corners = cv2.perspectiveTransform(
            object_corners.reshape(1, -1, 2), h_expected
        ).reshape(4, 2)
        center = cv2.perspectiveTransform(
            np.asarray(layout.tags[tag_id].center_board, dtype=np.float64).reshape(1, 1, 2),
            h_expected,
        ).reshape(2)
        detections.append(
            TagDetection(tag_id, center, image_corners, 80.0, 0, 1.0)
        )

    image = np.zeros((900, 1100, 3), dtype=np.uint8)
    result = BoardLocalizer(layout).localize(image, DetectionBatch(accepted=detections))

    assert result.status == LocalizationStatus.BOARD_LOCALIZED
    assert result.reprojection_error is not None
    assert result.reprojection_error < 1e-4
    assert result.board_corners_image is not None
    assert result.board_corners_image.shape == (4, 2)


def test_localizer_refuses_one_or_two_tags():
    layout = _test_layout()
    one = TagDetection(
        15,
        np.array([100.0, 100.0]),
        np.array([[90.0, 110.0], [110.0, 110.0], [110.0, 90.0], [90.0, 90.0]]),
        80.0,
        0,
        1.0,
    )

    result = BoardLocalizer(layout).localize(
        np.zeros((400, 400, 3), dtype=np.uint8),
        DetectionBatch(accepted=[one]),
    )

    assert result.status == LocalizationStatus.TAG_INSUFFICIENT
    assert result.error_code == "TAG_INSUFFICIENT"


def test_detector_and_demo_find_four_generated_tag16h5_markers(tmp_path):
    layout = _test_layout()
    image = _generated_tag_image()
    detector = AprilTagDetector(layout)

    batch = detector.detect(image, timestamp=123.0)

    assert [item.tag_id for item in batch.accepted] == [15, 16, 17, 18]
    assert all(item.hamming == 0 for item in batch.accepted)

    image_path = tmp_path / "tags.png"
    layout_path = tmp_path / "layout.json"
    output_dir = tmp_path / "result"
    cv2.imwrite(str(image_path), image)
    layout_path.write_text(json.dumps(_test_layout_dict(), indent=2), encoding="utf-8")

    code, payload = run_demo(image_path, layout_path, output_dir)

    assert code == 0
    assert payload["status"] == "BOARD_LOCALIZED"
    assert "CAMERA_INTRINSICS_MISSING" in payload["warnings"]
    assert (output_dir / "annotated_tags.jpg").exists()
    warped = cv2.imread(str(output_dir / "warped_board.jpg"))
    assert warped.shape == (600, 600, 3)


def _test_layout() -> AprilTagBoardLayout:
    return AprilTagBoardLayout.from_dict(_test_layout_dict())


def _test_layout_dict() -> dict:
    return {
        "tag_family": "tag16h5",
        "tag_size_mm": None,
        "board_width_mm": None,
        "board_height_mm": None,
        "tag_size_board_units": [0.1, 0.125],
        "tags": {
            "15": {"role": "top_left", "center_board": [0.0, 0.0]},
            "16": {"role": "top_right", "center_board": [1.0, 0.0]},
            "17": {"role": "bottom_right", "center_board": [1.0, 1.0]},
            "18": {"role": "bottom_left", "center_board": [0.0, 1.0]},
        },
        "playable_corners_board": [[0.0, 0.0], [1.0, 0.0], [1.0, 1.0], [0.0, 1.0]],
        "minimum_tag_count": 3,
        "minimum_decision_margin": 20.0,
        "maximum_hamming": 0,
        "maximum_reprojection_error": 3.0,
        "minimum_board_area_ratio": 0.05,
        "maximum_board_area_ratio": 0.95,
        "pose_jump_threshold": 15.0,
        "homography_jump_threshold": 25.0,
        "warp_width_px": 600,
        "warp_height_px": 600,
    }


def _generated_tag_image() -> np.ndarray:
    canvas = np.full((1200, 1400, 3), 255, dtype=np.uint8)
    dictionary = cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_APRILTAG_16H5)
    size = 100
    placements = {
        15: (150, 150),
        16: (1150, 150),
        17: (1150, 950),
        18: (150, 950),
    }
    for tag_id, (x, y) in placements.items():
        marker = cv2.aruco.generateImageMarker(dictionary, tag_id, size)
        # Match the physical board installation used by config/apriltag_board.json.
        marker = cv2.rotate(marker, cv2.ROTATE_180)
        canvas[y : y + size, x : x + size] = cv2.cvtColor(marker, cv2.COLOR_GRAY2BGR)
    return canvas
