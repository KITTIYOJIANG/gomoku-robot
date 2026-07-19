"""Whole-board occlusion detector with hysteretic recovery."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
from typing import Any, Mapping

import cv2
import numpy as np

from gomoku.domain import BOARD_SIZE, BoardSnapshot, CellState
from .background_model import EmptyBoardModel, extract_roi_feature_matrix
from .standard_grid import StandardGridModel


class OcclusionState(str, Enum):
    CLEAR = "CLEAR"
    OCCLUDED = "OCCLUDED"
    RECOVERING = "RECOVERING"


@dataclass(frozen=True)
class OcclusionConfig:
    roi_change_delta: float = 28.0
    changed_roi_ratio_threshold: float = 0.30
    background_pixel_delta: float = 35.0
    background_difference_ratio_threshold: float = 0.30
    motion_pixel_delta: float = 25.0
    motion_ratio_threshold: float = 0.15
    edge_motion_ratio_threshold: float = 0.20
    edge_fraction: float = 0.12
    disappeared_stone_ratio_threshold: float = 0.35
    minimum_stones_for_disappearance_check: int = 2
    blur_ratio_threshold: float = 0.35
    minimum_reference_blur_score: float = 40.0
    minimum_trigger_count: int = 2
    recovery_clear_frames: int = 3

    @classmethod
    def from_file(cls, path: str | Path) -> "OcclusionConfig":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "OcclusionConfig":
        config = cls(
            roi_change_delta=float(data.get("roi_change_delta", 28.0)),
            changed_roi_ratio_threshold=float(data.get("changed_roi_ratio_threshold", 0.30)),
            background_pixel_delta=float(data.get("background_pixel_delta", 35.0)),
            background_difference_ratio_threshold=float(
                data.get("background_difference_ratio_threshold", 0.30)
            ),
            motion_pixel_delta=float(data.get("motion_pixel_delta", 25.0)),
            motion_ratio_threshold=float(data.get("motion_ratio_threshold", 0.15)),
            edge_motion_ratio_threshold=float(data.get("edge_motion_ratio_threshold", 0.20)),
            edge_fraction=float(data.get("edge_fraction", 0.12)),
            disappeared_stone_ratio_threshold=float(
                data.get("disappeared_stone_ratio_threshold", 0.35)
            ),
            minimum_stones_for_disappearance_check=int(
                data.get("minimum_stones_for_disappearance_check", 2)
            ),
            blur_ratio_threshold=float(data.get("blur_ratio_threshold", 0.35)),
            minimum_reference_blur_score=float(
                data.get("minimum_reference_blur_score", 40.0)
            ),
            minimum_trigger_count=int(data.get("minimum_trigger_count", 2)),
            recovery_clear_frames=int(data.get("recovery_clear_frames", 3)),
        )
        config.validate()
        return config

    def validate(self) -> None:
        ratio_fields = (
            self.changed_roi_ratio_threshold,
            self.background_difference_ratio_threshold,
            self.motion_ratio_threshold,
            self.edge_motion_ratio_threshold,
            self.edge_fraction,
            self.disappeared_stone_ratio_threshold,
            self.blur_ratio_threshold,
        )
        if any(not 0.0 <= value <= 1.0 for value in ratio_fields):
            raise ValueError("occlusion ratio thresholds must be in [0,1]")
        if min(
            self.roi_change_delta,
            self.background_pixel_delta,
            self.motion_pixel_delta,
            self.minimum_reference_blur_score,
        ) < 0.0:
            raise ValueError("occlusion pixel and blur thresholds must not be negative")
        if min(
            self.minimum_stones_for_disappearance_check,
            self.minimum_trigger_count,
            self.recovery_clear_frames,
        ) < 1:
            raise ValueError("occlusion counts must be positive")


@dataclass(frozen=True)
class OcclusionMetrics:
    changed_roi_ratio: float
    background_difference_ratio: float
    motion_ratio: float
    edge_motion_ratio: float
    disappeared_stone_ratio: float
    stable_stone_count: int
    blur_score: float
    reference_blur_score: float
    blur_ratio: float


@dataclass(frozen=True)
class OcclusionResult:
    state: OcclusionState
    occluded: bool
    metrics: OcclusionMetrics
    reasons: tuple[str, ...]
    warnings: tuple[str, ...]
    clear_frame_count: int
    arm_busy: bool
    localization_valid: bool


class BoardOcclusionDetector:
    """Combine motion, background, stone-loss, blur, and localization signals."""

    def __init__(self, config: OcclusionConfig) -> None:
        config.validate()
        self.config = config
        self.state = OcclusionState.CLEAR
        self._previous_gray: np.ndarray | None = None
        self._clear_blur_reference: float | None = None
        self._clear_frame_count = 0
        self._arm_busy = False

    @property
    def arm_busy(self) -> bool:
        return self._arm_busy

    def set_arm_busy(self, busy: bool) -> None:
        self._arm_busy = bool(busy)
        if self._arm_busy:
            self.state = OcclusionState.OCCLUDED
            self._clear_frame_count = 0

    def reset(self) -> None:
        self.state = OcclusionState.CLEAR
        self._previous_gray = None
        self._clear_blur_reference = None
        self._clear_frame_count = 0

    def update(
        self,
        image: np.ndarray,
        grid: StandardGridModel,
        *,
        raw_snapshot: BoardSnapshot | None = None,
        stable_snapshot: BoardSnapshot | None = None,
        background: EmptyBoardModel | None = None,
        localization_valid: bool = True,
    ) -> OcclusionResult:
        if image is None or image.size == 0:
            raise ValueError("OCCLUSION_IMAGE_EMPTY")
        if image.shape[:2] != (grid.height, grid.width):
            raise ValueError("OCCLUSION_GRID_SIZE_MISMATCH")
        warnings: list[str] = []
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())

        background_valid = background is not None and background.validate_grid(grid) is None
        if not background_valid:
            warnings.append(
                "OCCLUSION_BACKGROUND_MISSING"
                if background is None
                else "OCCLUSION_BACKGROUND_GRID_CHANGED"
            )
        if raw_snapshot is None or stable_snapshot is None:
            warnings.append("OCCLUSION_BOARD_STATE_MISSING")

        changed_roi_ratio, background_difference_ratio, reference_blur = (
            self._background_metrics(image, gray, grid, background)
            if background_valid and background is not None
            else (0.0, 0.0, self._clear_blur_reference or blur_score)
        )
        motion_ratio, edge_motion_ratio = self._motion_metrics(gray)
        disappeared_ratio, stable_stone_count = self._disappearance_metrics(
            raw_snapshot, stable_snapshot
        )
        if reference_blur < self.config.minimum_reference_blur_score:
            reference_blur = self._clear_blur_reference or reference_blur
        blur_ratio = blur_score / reference_blur if reference_blur > 0.0 else 1.0

        metrics = OcclusionMetrics(
            changed_roi_ratio=changed_roi_ratio,
            background_difference_ratio=background_difference_ratio,
            motion_ratio=motion_ratio,
            edge_motion_ratio=edge_motion_ratio,
            disappeared_stone_ratio=disappeared_ratio,
            stable_stone_count=stable_stone_count,
            blur_score=blur_score,
            reference_blur_score=reference_blur,
            blur_ratio=blur_ratio,
        )
        reasons = self._trigger_reasons(metrics, localization_valid)
        critical = self._arm_busy or not localization_valid or any(
            reason in ("MANY_STONES_DISAPPEARED", "IMAGE_BLURRED")
            for reason in reasons
        )
        detected = critical or len(reasons) >= self.config.minimum_trigger_count
        if detected:
            self.state = OcclusionState.OCCLUDED
            self._clear_frame_count = 0
        elif self.state in (OcclusionState.OCCLUDED, OcclusionState.RECOVERING):
            self._clear_frame_count += 1
            if self._clear_frame_count >= self.config.recovery_clear_frames:
                self.state = OcclusionState.CLEAR
            else:
                self.state = OcclusionState.RECOVERING
                reasons.append("RECOVERY_STABILIZING")
        else:
            self.state = OcclusionState.CLEAR
            self._clear_frame_count = min(
                self.config.recovery_clear_frames, self._clear_frame_count + 1
            )

        occluded = self.state != OcclusionState.CLEAR
        if self.state == OcclusionState.CLEAR:
            if self._clear_blur_reference is None:
                self._clear_blur_reference = blur_score
            else:
                self._clear_blur_reference = 0.95 * self._clear_blur_reference + 0.05 * blur_score
        self._previous_gray = gray.copy()
        return OcclusionResult(
            state=self.state,
            occluded=occluded,
            metrics=metrics,
            reasons=tuple(reasons),
            warnings=tuple(warnings),
            clear_frame_count=self._clear_frame_count,
            arm_busy=self._arm_busy,
            localization_valid=localization_valid,
        )

    def _background_metrics(
        self,
        image: np.ndarray,
        gray: np.ndarray,
        grid: StandardGridModel,
        background: EmptyBoardModel,
    ) -> tuple[float, float, float]:
        current_features = extract_roi_feature_matrix(image, grid)
        roi_delta = current_features[:, :, 0] - background.roi_features[:, :, 0]
        roi_delta -= np.median(roi_delta)
        changed_roi_ratio = float(
            np.mean(np.abs(roi_delta) >= self.config.roi_change_delta)
        )
        reference_gray = (
            cv2.cvtColor(background.reference_image, cv2.COLOR_BGR2GRAY)
            if background.reference_image.ndim == 3
            else background.reference_image
        )
        signed_difference = gray.astype(np.float32) - reference_gray.astype(np.float32)
        signed_difference -= np.median(signed_difference)
        background_difference_ratio = float(
            np.mean(np.abs(signed_difference) >= self.config.background_pixel_delta)
        )
        reference_blur = float(cv2.Laplacian(reference_gray, cv2.CV_64F).var())
        return changed_roi_ratio, background_difference_ratio, reference_blur

    def _motion_metrics(self, gray: np.ndarray) -> tuple[float, float]:
        if self._previous_gray is None or self._previous_gray.shape != gray.shape:
            return 0.0, 0.0
        signed = gray.astype(np.float32) - self._previous_gray.astype(np.float32)
        signed -= np.median(signed)
        moving = np.abs(signed) >= self.config.motion_pixel_delta
        motion_ratio = float(np.mean(moving))
        edge = max(1, int(round(min(gray.shape) * self.config.edge_fraction)))
        edge_mask = np.zeros(gray.shape, dtype=bool)
        edge_mask[:edge, :] = True
        edge_mask[-edge:, :] = True
        edge_mask[:, :edge] = True
        edge_mask[:, -edge:] = True
        return motion_ratio, float(np.mean(moving[edge_mask]))

    def _disappearance_metrics(
        self,
        raw: BoardSnapshot | None,
        stable: BoardSnapshot | None,
    ) -> tuple[float, int]:
        if raw is None or stable is None:
            return 0.0, 0
        stone_coords = [
            (row, col)
            for row in range(BOARD_SIZE)
            for col in range(BOARD_SIZE)
            if stable.at(row, col) in (CellState.BLACK, CellState.WHITE)
        ]
        if len(stone_coords) < self.config.minimum_stones_for_disappearance_check:
            return 0.0, len(stone_coords)
        missing = sum(
            raw.at(row, col) in (CellState.EMPTY, CellState.UNKNOWN)
            for row, col in stone_coords
        )
        return float(missing / len(stone_coords)), len(stone_coords)

    def _trigger_reasons(
        self,
        metrics: OcclusionMetrics,
        localization_valid: bool,
    ) -> list[str]:
        reasons: list[str] = []
        if self._arm_busy:
            reasons.append("ARM_BUSY")
        if not localization_valid:
            reasons.append("LOCALIZATION_LOST")
        if metrics.changed_roi_ratio >= self.config.changed_roi_ratio_threshold:
            reasons.append("MANY_ROIS_CHANGED")
        if (
            metrics.background_difference_ratio
            >= self.config.background_difference_ratio_threshold
        ):
            reasons.append("LARGE_BACKGROUND_DIFFERENCE")
        if metrics.motion_ratio >= self.config.motion_ratio_threshold:
            reasons.append("BOARD_MOTION")
        if metrics.edge_motion_ratio >= self.config.edge_motion_ratio_threshold:
            reasons.append("EDGE_MOTION")
        if (
            metrics.stable_stone_count
            >= self.config.minimum_stones_for_disappearance_check
            and metrics.disappeared_stone_ratio
            >= self.config.disappeared_stone_ratio_threshold
        ):
            reasons.append("MANY_STONES_DISAPPEARED")
        if (
            metrics.reference_blur_score >= self.config.minimum_reference_blur_score
            and metrics.blur_ratio <= self.config.blur_ratio_threshold
        ):
            reasons.append("IMAGE_BLURRED")
        return reasons
