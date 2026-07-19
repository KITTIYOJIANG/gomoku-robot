from __future__ import annotations

import cv2
import numpy as np

from localization import AprilTagBoardLayout, BoardLocalizationPipeline, BoardLocalizer
from localization.models import DetectionBatch, LocalizationStatus, TagDetection
from localization.temporal_localizer import TemporalBoardLocalizer
from tools.apriltag_stream_demo import iter_image_paths


IMAGE = np.zeros((900, 1100, 3), dtype=np.uint8)


def test_requires_three_consistent_frames_before_formal_commit() -> None:
    layout = _layout()
    tracker = TemporalBoardLocalizer(BoardLocalizer(layout))
    batch = _batch(layout, _homography())

    first = tracker.update(IMAGE, batch, timestamp=1.0)
    second = tracker.update(IMAGE, batch, timestamp=2.0)
    third = tracker.update(IMAGE, batch, timestamp=3.0)

    assert first.tag_status == LocalizationStatus.TAG_FULL
    assert first.formal_result is None
    assert second.stable_frame_count == 2
    assert third.committed
    assert third.board_localized
    assert third.recognition_allowed
    assert third.last_success_timestamp == 3.0


def test_insufficient_tags_keep_last_matrix_but_block_recognition() -> None:
    layout = _layout()
    tracker = TemporalBoardLocalizer(BoardLocalizer(layout))
    full_batch = _batch(layout, _homography())
    for timestamp in (1.0, 2.0, 3.0):
        tracker.update(IMAGE, full_batch, timestamp=timestamp)

    partial_batch = DetectionBatch(accepted=full_batch.accepted[:2])
    update = tracker.update(IMAGE, partial_batch, timestamp=4.0)

    assert update.tag_status == LocalizationStatus.TAG_INSUFFICIENT
    assert update.board_localized
    assert update.used_last_valid_localization
    assert not update.recognition_allowed
    assert update.transition_reason == "TAG_INSUFFICIENT"


def test_arm_busy_freezes_and_requires_restabilization_after_release() -> None:
    layout = _layout()
    tracker = TemporalBoardLocalizer(BoardLocalizer(layout))
    original_batch = _batch(layout, _homography())
    for timestamp in (1.0, 2.0, 3.0):
        tracker.update(IMAGE, original_batch, timestamp=timestamp)
    original_h = tracker.stable_homography.copy()

    moved_batch = _batch(layout, _homography(offset_x=80.0))
    tracker.set_arm_busy(True)
    busy = tracker.update(IMAGE, moved_batch, timestamp=4.0)

    assert busy.arm_busy
    assert busy.transition_reason == "ARM_BUSY_FROZEN"
    assert busy.used_last_valid_localization
    assert not busy.recognition_allowed
    assert np.allclose(tracker.stable_homography, original_h)

    tracker.set_arm_busy(False)
    recovery = [
        tracker.update(IMAGE, moved_batch, timestamp=timestamp)
        for timestamp in (5.0, 6.0, 7.0)
    ]

    assert not recovery[0].recognition_allowed
    assert not recovery[1].recognition_allowed
    assert recovery[2].committed
    assert recovery[2].recognition_allowed
    assert not np.allclose(tracker.stable_homography, original_h)


def test_large_single_frame_jump_never_overwrites_formal_localization() -> None:
    layout = _layout()
    tracker = TemporalBoardLocalizer(BoardLocalizer(layout))
    original_batch = _batch(layout, _homography())
    for timestamp in (1.0, 2.0, 3.0):
        tracker.update(IMAGE, original_batch, timestamp=timestamp)
    original_h = tracker.stable_homography.copy()

    jump = tracker.update(
        IMAGE,
        _batch(layout, _homography(offset_x=120.0)),
        timestamp=4.0,
    )

    assert not jump.committed
    assert jump.used_last_valid_localization
    assert not jump.recognition_allowed
    assert np.allclose(tracker.stable_homography, original_h)


def test_pipeline_outputs_fixed_board_only_after_stable_commit() -> None:
    layout = _layout()
    batches = [_batch(layout, _homography()) for _ in range(3)]
    pipeline = BoardLocalizationPipeline(
        layout,
        detector=_SequenceDetector(batches),
    )

    frames = [pipeline.process_frame(IMAGE, timestamp=float(index)) for index in range(3)]

    assert frames[0].standard_board_image is None
    assert frames[1].standard_board_image is None
    assert frames[2].standard_board_image.shape == (600, 600, 3)
    assert "CAMERA_INTRINSICS_MISSING" in frames[2].localization.raw_result.warnings


def test_frame_directory_source_is_sorted_and_filters_non_images(tmp_path) -> None:
    (tmp_path / "frame-10.jpg").write_bytes(b"not decoded in this listing test")
    (tmp_path / "frame-02.png").write_bytes(b"not decoded in this listing test")
    (tmp_path / "notes.txt").write_text("ignore", encoding="utf-8")

    paths = iter_image_paths(tmp_path)

    assert [path.name for path in paths] == ["frame-02.png", "frame-10.jpg"]


class _SequenceDetector:
    def __init__(self, batches: list[DetectionBatch]) -> None:
        self.batches = iter(batches)

    def detect(self, image: np.ndarray, timestamp: float | None = None) -> DetectionBatch:
        return next(self.batches)


def _layout() -> AprilTagBoardLayout:
    return AprilTagBoardLayout.from_dict(
        {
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
            "stable_frame_count": 3,
            "warp_width_px": 600,
            "warp_height_px": 600,
        }
    )


def _homography(offset_x: float = 0.0) -> np.ndarray:
    return np.array(
        [[780.0, 35.0, 100.0 + offset_x], [20.0, 650.0, 80.0], [0.02, 0.01, 1.0]],
        dtype=np.float64,
    )


def _batch(layout: AprilTagBoardLayout, homography: np.ndarray) -> DetectionBatch:
    detections = []
    for tag_id in sorted(layout.allowed_tag_ids):
        object_corners = layout.tag_object_corners(tag_id)
        image_corners = cv2.perspectiveTransform(
            object_corners.reshape(1, -1, 2), homography
        ).reshape(4, 2)
        center = cv2.perspectiveTransform(
            np.asarray(layout.tags[tag_id].center_board, dtype=np.float64).reshape(1, 1, 2),
            homography,
        ).reshape(2)
        detections.append(TagDetection(tag_id, center, image_corners, 80.0, 0, 1.0))
    return DetectionBatch(accepted=detections)
