"""Robust per-ROI empty-board reference model."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import time
from typing import Iterable

import cv2
import numpy as np

from .standard_grid import StandardGridModel


FEATURE_NAMES = (
    "gray_mean",
    "gray_std",
    "gray_median",
    "gray_p10",
    "gray_p90",
    "saturation_mean",
)


@dataclass(frozen=True)
class EmptyBoardModel:
    reference_image: np.ndarray
    roi_features: np.ndarray
    roi_feature_mad: np.ndarray
    frame_count: int
    created_at: float
    grid_signature: str
    source_board_corners: np.ndarray | None = None

    def __post_init__(self) -> None:
        if self.reference_image.ndim not in (2, 3) or self.reference_image.size == 0:
            raise ValueError("empty-board reference image is invalid")
        expected = (15, 15, len(FEATURE_NAMES))
        if self.roi_features.shape != expected or self.roi_feature_mad.shape != expected:
            raise ValueError(f"empty ROI features must have shape {expected}")
        if self.frame_count < 1:
            raise ValueError("empty-board frame_count must be positive")
        if self.source_board_corners is not None:
            corners = np.asarray(self.source_board_corners, dtype=np.float64)
            if corners.shape != (4, 2):
                raise ValueError("source_board_corners must have shape (4,2)")
            object.__setattr__(self, "source_board_corners", corners)

    @classmethod
    def capture(
        cls,
        frames: Iterable[np.ndarray],
        grid: StandardGridModel,
        *,
        minimum_frames: int = 5,
        source_board_corners: np.ndarray | None = None,
        created_at: float | None = None,
    ) -> "EmptyBoardModel":
        images = [np.asarray(frame) for frame in frames]
        if len(images) < minimum_frames:
            raise ValueError(
                f"EMPTY_BACKGROUND_FRAMES_INSUFFICIENT: required={minimum_frames}, got={len(images)}"
            )
        expected_shape = images[0].shape
        if any(image.shape != expected_shape for image in images):
            raise ValueError("EMPTY_BACKGROUND_FRAME_SHAPE_MISMATCH")
        if expected_shape[:2] != (grid.height, grid.width):
            raise ValueError("EMPTY_BACKGROUND_GRID_SIZE_MISMATCH")

        stack = np.stack(images).astype(np.float32)
        reference = np.median(stack, axis=0).astype(np.uint8)
        samples = np.stack([extract_roi_feature_matrix(image, grid) for image in images])
        robust_features = np.median(samples, axis=0)
        mad = np.median(np.abs(samples - robust_features), axis=0)
        return cls(
            reference_image=reference,
            roi_features=robust_features,
            roi_feature_mad=mad,
            frame_count=len(images),
            created_at=time.time() if created_at is None else float(created_at),
            grid_signature=grid_signature(grid),
            source_board_corners=source_board_corners,
        )

    def feature_delta(self, image: np.ndarray, grid: StandardGridModel) -> np.ndarray:
        warning = self.validate_grid(grid)
        if warning is not None:
            raise ValueError(warning)
        return extract_roi_feature_matrix(image, grid) - self.roi_features

    def validate_grid(self, grid: StandardGridModel) -> str | None:
        if grid_signature(grid) != self.grid_signature:
            return "EMPTY_BACKGROUND_GRID_CHANGED"
        return None

    def movement_warning(
        self,
        current_board_corners: np.ndarray | None,
        *,
        threshold_px: float,
    ) -> str | None:
        if self.source_board_corners is None or current_board_corners is None:
            return None
        current = np.asarray(current_board_corners, dtype=np.float64)
        if current.shape != (4, 2):
            return "EMPTY_BACKGROUND_CONTEXT_INVALID"
        jump = float(np.max(np.linalg.norm(current - self.source_board_corners, axis=1)))
        if jump > threshold_px:
            return "EMPTY_BACKGROUND_RECAPTURE_REQUIRED"
        return None

    def save(self, path: str | Path) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        metadata = {
            "schema_version": 1,
            "feature_names": FEATURE_NAMES,
            "frame_count": self.frame_count,
            "created_at": self.created_at,
            "grid_signature": self.grid_signature,
            "source_board_corners": (
                None
                if self.source_board_corners is None
                else self.source_board_corners.tolist()
            ),
        }
        np.savez_compressed(
            destination,
            reference_image=self.reference_image,
            roi_features=self.roi_features,
            roi_feature_mad=self.roi_feature_mad,
            metadata=np.asarray(json.dumps(metadata, ensure_ascii=False)),
        )

    @classmethod
    def load(cls, path: str | Path) -> "EmptyBoardModel":
        with np.load(Path(path), allow_pickle=False) as archive:
            metadata = json.loads(str(archive["metadata"].item()))
            if metadata.get("schema_version") != 1:
                raise ValueError("EMPTY_BACKGROUND_SCHEMA_UNSUPPORTED")
            if tuple(metadata.get("feature_names", ())) != FEATURE_NAMES:
                raise ValueError("EMPTY_BACKGROUND_FEATURE_SCHEMA_MISMATCH")
            return cls(
                reference_image=archive["reference_image"].copy(),
                roi_features=archive["roi_features"].copy(),
                roi_feature_mad=archive["roi_feature_mad"].copy(),
                frame_count=int(metadata["frame_count"]),
                created_at=float(metadata["created_at"]),
                grid_signature=str(metadata["grid_signature"]),
                source_board_corners=(
                    None
                    if metadata.get("source_board_corners") is None
                    else np.asarray(metadata["source_board_corners"], dtype=np.float64)
                ),
            )


class EmptyBoardModelService:
    """Auto-loading model holder with explicit non-fatal warnings."""

    def __init__(self, model_path: str | Path) -> None:
        self.model_path = Path(model_path)
        self.model: EmptyBoardModel | None = None
        self.warnings: list[str] = []
        self.reload()

    def reload(self) -> None:
        self.model = None
        self.warnings = []
        if not self.model_path.exists():
            self.warnings.append("EMPTY_BACKGROUND_MISSING")
            return
        try:
            self.model = EmptyBoardModel.load(self.model_path)
        except (OSError, KeyError, TypeError, ValueError, json.JSONDecodeError):
            self.warnings.append("EMPTY_BACKGROUND_INVALID")

    @property
    def available(self) -> bool:
        return self.model is not None


def extract_roi_feature_matrix(
    image: np.ndarray,
    grid: StandardGridModel,
    *,
    gray_image: np.ndarray | None = None,
    hsv_image: np.ndarray | None = None,
) -> np.ndarray:
    if image.shape[:2] != (grid.height, grid.width):
        raise ValueError("ROI_FEATURE_IMAGE_SIZE_MISMATCH")
    gray_full = (
        gray_image
        if gray_image is not None
        else (cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image)
    )
    hsv_full = (
        hsv_image
        if hsv_image is not None
        else (cv2.cvtColor(image, cv2.COLOR_BGR2HSV) if image.ndim == 3 else None)
    )
    if gray_full.shape[:2] != image.shape[:2]:
        raise ValueError("ROI_FEATURE_GRAY_SIZE_MISMATCH")
    if hsv_full is not None and hsv_full.shape[:2] != image.shape[:2]:
        raise ValueError("ROI_FEATURE_HSV_SIZE_MISMATCH")
    result = np.zeros((15, 15, len(FEATURE_NAMES)), dtype=np.float64)
    for roi in grid.rois:
        gray_patch = gray_full[roi.y0 : roi.y1, roi.x0 : roi.x1]
        mask = grid.roi_mask(roi.row, roi.col)
        pixels = gray_patch[mask > 0].astype(np.float64)
        if hsv_full is not None:
            hsv_patch = hsv_full[roi.y0 : roi.y1, roi.x0 : roi.x1]
            saturation = hsv_patch[:, :, 1][mask > 0].astype(np.float64)
        else:
            saturation = np.zeros_like(pixels)
        result[roi.row, roi.col] = (
            np.mean(pixels),
            np.std(pixels),
            np.median(pixels),
            np.percentile(pixels, 10),
            np.percentile(pixels, 90),
            np.mean(saturation),
        )
    return result


def grid_signature(grid: StandardGridModel) -> str:
    payload = np.concatenate(
        [
            grid.points.astype(np.float32).reshape(-1),
            np.asarray([roi.radius for roi in grid.rois], dtype=np.float32),
            np.asarray([grid.width, grid.height], dtype=np.float32),
        ]
    )
    return hashlib.sha256(payload.tobytes()).hexdigest()
