"""Explainable four-state classifier for rectified board ROIs."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import time
from typing import Any, Mapping

import cv2
import numpy as np

from gomoku.domain import BoardSnapshot, CellObservation, CellState
from .background_model import EmptyBoardModel, extract_roi_feature_matrix
from .standard_grid import StandardGridModel
from .stone_detector import BLACK, EMPTY, WHITE, classify_grid_point


@dataclass(frozen=True)
class ClassicClassifierConfig:
    mode: str = "MODE_CLASSIC"
    center_radius: int = 6
    legacy_roi_radius: int = 14
    legacy_background_radius: int = 28
    legacy_white_disk_radius: int = 12
    dark_pixel_offset: float = 25.0
    bright_pixel_offset: float = 25.0
    empty_background_delta: float = 12.0
    ambiguous_background_delta: float = 30.0
    minimum_stone_confidence: float = 0.55
    missing_background_confidence: float = 0.55
    maximum_background_residual_p90: float = 35.0
    hough_black_max_gray: float = 120.0
    hough_white_min_gray: float = 165.0

    @classmethod
    def from_file(cls, path: str | Path) -> "ClassicClassifierConfig":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ClassicClassifierConfig":
        config = cls(
            mode=str(data.get("mode", "MODE_CLASSIC")),
            center_radius=int(data.get("center_radius", 6)),
            legacy_roi_radius=int(data.get("legacy_roi_radius", 14)),
            legacy_background_radius=int(data.get("legacy_background_radius", 28)),
            legacy_white_disk_radius=int(data.get("legacy_white_disk_radius", 12)),
            dark_pixel_offset=float(data.get("dark_pixel_offset", 25.0)),
            bright_pixel_offset=float(data.get("bright_pixel_offset", 25.0)),
            empty_background_delta=float(data.get("empty_background_delta", 12.0)),
            ambiguous_background_delta=float(data.get("ambiguous_background_delta", 30.0)),
            minimum_stone_confidence=float(data.get("minimum_stone_confidence", 0.55)),
            missing_background_confidence=float(data.get("missing_background_confidence", 0.55)),
            maximum_background_residual_p90=float(
                data.get("maximum_background_residual_p90", 35.0)
            ),
            hough_black_max_gray=float(data.get("hough_black_max_gray", 120.0)),
            hough_white_min_gray=float(data.get("hough_white_min_gray", 165.0)),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if self.mode != "MODE_CLASSIC":
            raise ValueError(f"unsupported classifier mode: {self.mode}")
        if min(
            self.center_radius,
            self.legacy_roi_radius,
            self.legacy_background_radius,
            self.legacy_white_disk_radius,
        ) < 1:
            raise ValueError("classifier radii must be positive")
        for name, value in (
            ("minimum_stone_confidence", self.minimum_stone_confidence),
            ("missing_background_confidence", self.missing_background_confidence),
        ):
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0,1]")
        if self.empty_background_delta >= self.ambiguous_background_delta:
            raise ValueError("empty_background_delta must be below ambiguous_background_delta")
        if self.hough_black_max_gray >= self.hough_white_min_gray:
            raise ValueError("Hough black threshold must be below white threshold")


@dataclass(frozen=True)
class CellClassificationResult:
    snapshot: BoardSnapshot
    observations: tuple[CellObservation, ...]
    diagnostics: Mapping[tuple[int, int], tuple[str, ...]]
    warnings: tuple[str, ...]
    mode: str
    elapsed_ms: float


@dataclass(frozen=True)
class _CircleCandidate:
    state: CellState
    center_gray: float
    x: float
    y: float
    radius: float


class ClassicBoardClassifier:
    """Combine tuned classic rules with safe UNKNOWN degradation."""

    def __init__(self, config: ClassicClassifierConfig) -> None:
        config.validate()
        self.config = config

    def classify(
        self,
        image: np.ndarray,
        grid: StandardGridModel,
        *,
        background: EmptyBoardModel | None = None,
        captured_at: float | None = None,
        frame_id: str | None = None,
    ) -> CellClassificationResult:
        started = time.perf_counter()
        if image is None or image.size == 0:
            raise ValueError("CLASSIFICATION_IMAGE_EMPTY")
        if image.shape[:2] != (grid.height, grid.width):
            raise ValueError("CLASSIFICATION_GRID_SIZE_MISMATCH")

        warnings: list[str] = []
        background_features: np.ndarray | None = None
        valid_background: EmptyBoardModel | None = None
        if background is None:
            warnings.append("EMPTY_BACKGROUND_MISSING")
        else:
            grid_warning = background.validate_grid(grid)
            if grid_warning:
                warnings.append(grid_warning)
            else:
                background_features = background.roi_features
                valid_background = background

        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY) if image.ndim == 3 else image
        hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV) if image.ndim == 3 else None
        lab_l = (
            cv2.cvtColor(image, cv2.COLOR_BGR2LAB)[:, :, 0]
            if image.ndim == 3
            else gray
        )
        sobel_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
        sobel_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
        edge_magnitude = cv2.magnitude(sobel_x, sobel_y)
        background_gray = None
        if valid_background is not None:
            background_gray = (
                cv2.cvtColor(valid_background.reference_image, cv2.COLOR_BGR2GRAY)
                if valid_background.reference_image.ndim == 3
                else valid_background.reference_image
            )
        current_features = extract_roi_feature_matrix(
            image,
            grid,
            gray_image=gray,
            hsv_image=hsv,
        )
        illumination_offset = 0.0
        residual_p90 = 0.0
        if background_features is not None:
            mean_delta = current_features[:, :, 0] - background_features[:, :, 0]
            illumination_offset = float(np.median(mean_delta))
            residual_p90 = float(np.percentile(np.abs(mean_delta - illumination_offset), 90))
        lighting_unstable = residual_p90 > self.config.maximum_background_residual_p90
        if lighting_unstable:
            warnings.append("FRAME_LIGHTING_UNSTABLE")

        circle_candidates = self._circle_candidates(gray, grid)
        observations: list[CellObservation] = []
        diagnostics: dict[tuple[int, int], tuple[str, ...]] = {}
        rows = [[CellState.UNKNOWN for _ in range(15)] for _ in range(15)]

        for roi in grid.rois:
            features = self._features(
                gray,
                lab_l,
                edge_magnitude,
                background_gray,
                grid,
                roi.row,
                roi.col,
                current_features,
                background_features,
                illumination_offset,
            )
            candidate = circle_candidates.get(roi.coord)
            if candidate is not None:
                features.update(
                    hough_detected=1.0,
                    hough_center_gray=candidate.center_gray,
                    hough_radius=candidate.radius,
                )
            else:
                features.update(hough_detected=0.0, hough_center_gray=-1.0, hough_radius=0.0)

            legacy = classify_grid_point(
                gray,
                roi.center_x,
                roi.center_y,
                roi_radius=self.config.legacy_roi_radius,
                bg_radius=self.config.legacy_background_radius,
                white_disk_radius=self.config.legacy_white_disk_radius,
                color_image=image if image.ndim == 3 else None,
            )
            features["legacy_state"] = float(legacy)
            state, confidence, codes = self._decide(
                legacy,
                features,
                background_features is not None,
                candidate,
            )
            if lighting_unstable:
                state = CellState.UNKNOWN
                confidence = min(confidence, 0.30)
                codes = ("FRAME_LIGHTING_UNSTABLE",)
            rows[roi.row][roi.col] = state
            observations.append(CellObservation(roi.coord, state, confidence, features))
            diagnostics[roi.coord] = codes

        overall_confidence = float(np.mean([item.confidence for item in observations]))
        snapshot = BoardSnapshot.from_rows(
            rows,
            captured_at=time.time() if captured_at is None else captured_at,
            confidence=overall_confidence,
            frame_id=frame_id,
        )
        return CellClassificationResult(
            snapshot=snapshot,
            observations=tuple(observations),
            diagnostics=diagnostics,
            warnings=tuple(warnings),
            mode=self.config.mode,
            elapsed_ms=(time.perf_counter() - started) * 1000.0,
        )

    def _circle_candidates(
        self,
        gray: np.ndarray,
        grid: StandardGridModel,
    ) -> dict[tuple[int, int], _CircleCandidate]:
        blurred = cv2.medianBlur(gray, 3)
        circles = cv2.HoughCircles(
            blurred,
            cv2.HOUGH_GRADIENT,
            dp=1.0,
            minDist=28.0,
            param1=50.0,
            param2=24.0,
            minRadius=14,
            maxRadius=24,
        )
        candidates: dict[tuple[int, int], _CircleCandidate] = {}
        if circles is None:
            return candidates
        for x, y, radius in circles[0]:
            coord = grid.nearest_coord(float(x), float(y), maximum_distance=18.0)
            if coord is None:
                continue
            x0, x1 = max(0, int(round(x)) - 3), min(gray.shape[1], int(round(x)) + 4)
            y0, y1 = max(0, int(round(y)) - 3), min(gray.shape[0], int(round(y)) + 4)
            center_gray = float(np.mean(gray[y0:y1, x0:x1]))
            if center_gray <= self.config.hough_black_max_gray:
                state = CellState.BLACK
            elif center_gray >= self.config.hough_white_min_gray:
                state = CellState.WHITE
            else:
                continue
            candidate = _CircleCandidate(state, center_gray, float(x), float(y), float(radius))
            previous = candidates.get(coord)
            if previous is None or abs(center_gray - 142.5) > abs(previous.center_gray - 142.5):
                candidates[coord] = candidate
        return candidates

    def _features(
        self,
        gray_image: np.ndarray,
        lab_l_image: np.ndarray,
        edge_magnitude: np.ndarray,
        background_gray: np.ndarray | None,
        grid: StandardGridModel,
        row: int,
        col: int,
        matrix: np.ndarray,
        background_features: np.ndarray | None,
        illumination_offset: float,
    ) -> dict[str, float]:
        roi = grid.roi(row, col)
        gray_patch = gray_image[roi.y0 : roi.y1, roi.x0 : roi.x1]
        mask = grid.roi_mask(row, col)
        pixels = gray_patch[mask > 0].astype(np.float64)
        local_center = (
            int(round(roi.center_x)) - roi.x0,
            int(round(roi.center_y)) - roi.y0,
        )
        center_mask = np.zeros(gray_patch.shape, dtype=np.uint8)
        cv2.circle(center_mask, local_center, self.config.center_radius, 255, -1)
        center_pixels = gray_patch[(center_mask > 0) & (mask > 0)].astype(np.float64)
        baseline = (
            float(background_features[row, col, 0])
            if background_features is not None
            else float(np.median(pixels))
        )
        edge_patch = edge_magnitude[roi.y0 : roi.y1, roi.x0 : roi.x1]
        edge = edge_patch[mask > 0]
        raw_delta = float(matrix[row, col, 0] - baseline)
        delta_median = (
            0.0
            if background_features is None
            else float(matrix[row, col, 2] - background_features[row, col, 2])
        )
        reference_patch = None
        if background_gray is not None:
            reference_patch = background_gray[roi.y0 : roi.y1, roi.x0 : roi.x1]
        circularity, difference_ratio, component_ratio = _difference_shape(
            gray_patch, mask, reference_patch
        )
        lab_l_patch = lab_l_image[roi.y0 : roi.y1, roi.x0 : roi.x1]
        lab_l = lab_l_patch[mask > 0]
        return {
            "gray_mean": float(matrix[row, col, 0]),
            "gray_std": float(matrix[row, col, 1]),
            "center_gray_mean": float(np.mean(center_pixels)),
            "dark_ratio": float(np.mean(pixels < baseline - self.config.dark_pixel_offset)),
            "bright_ratio": float(np.mean(pixels > baseline + self.config.bright_pixel_offset)),
            "edge_strength": float(np.mean(edge)),
            "background_delta_mean": raw_delta - illumination_offset,
            "background_delta_raw": raw_delta,
            "global_illumination_offset": illumination_offset,
            "background_delta_median": delta_median,
            "circularity": circularity,
            "difference_area_ratio": difference_ratio,
            "largest_component_ratio": component_ratio,
            "saturation_mean": float(matrix[row, col, 5]),
            "lab_l_mean": float(np.mean(lab_l)),
            "is_edge": float(row in (0, 14) or col in (0, 14)),
            "is_corner": float(row in (0, 14) and col in (0, 14)),
            "is_center_star": float((row, col) == (7, 7)),
        }

    def _decide(
        self,
        legacy: int,
        features: Mapping[str, float],
        has_background: bool,
        circle: _CircleCandidate | None,
    ) -> tuple[CellState, float, tuple[str, ...]]:
        if circle is not None:
            return circle.state, 0.93, (f"HOUGH_{circle.state.name}_CONFIRMED",)

        delta = features["background_delta_mean"]
        circularity = features["circularity"]
        if legacy == BLACK and (not has_background or delta <= -12.0):
            evidence = max(features["dark_ratio"], min(1.0, max(0.0, -delta) / 45.0))
            confidence = min(1.0, 0.65 + 0.25 * evidence + 0.10 * circularity)
            if confidence >= self.config.minimum_stone_confidence:
                return CellState.BLACK, confidence, ("LEGACY_BLACK_CONFIRMED",)
        if legacy == WHITE and (not has_background or delta >= -12.0):
            evidence = max(features["bright_ratio"], min(1.0, max(0.0, delta) / 45.0))
            confidence = min(1.0, 0.65 + 0.25 * evidence + 0.10 * circularity)
            if confidence >= self.config.minimum_stone_confidence:
                return CellState.WHITE, confidence, ("LEGACY_WHITE_CONFIRMED",)

        if not has_background:
            return CellState.EMPTY, self.config.missing_background_confidence, ("EMPTY_ABSOLUTE_ONLY",)

        if (
            features["is_center_star"] == 1.0
            and delta <= -8.0
            and features["dark_ratio"] >= 0.35
            and circularity >= 0.25
            and features["difference_area_ratio"] >= 0.45
        ):
            confidence = min(0.85, 0.55 + 0.25 * features["dark_ratio"])
            return CellState.BLACK, confidence, ("CENTER_STAR_BLACK_CONFIRMED",)
        if (
            features["is_corner"] == 1.0
            and delta >= 25.0
            and features["bright_ratio"] >= 0.85
            and features["gray_mean"] >= 145.0
            and features["difference_area_ratio"] >= 0.30
        ):
            confidence = min(0.90, 0.60 + 0.25 * features["bright_ratio"])
            return CellState.WHITE, confidence, ("CORNER_WHITE_COMPENSATED",)
        if features["is_edge"] == 1.0 and abs(delta) < self.config.ambiguous_background_delta:
            return CellState.EMPTY, 0.60, ("EDGE_EMPTY_COMPENSATED",)

        magnitude = abs(delta)
        if magnitude <= self.config.empty_background_delta:
            confidence = max(0.55, 1.0 - magnitude / (self.config.empty_background_delta * 2.0))
            return CellState.EMPTY, confidence, ("EMPTY_BACKGROUND_MATCH",)
        if magnitude >= self.config.ambiguous_background_delta:
            code = "SHADOW_OR_DARK_OBJECT" if delta < 0 else "GLARE_OR_BRIGHT_OBJECT"
            return CellState.UNKNOWN, min(0.49, magnitude / 100.0), (code,)
        return CellState.UNKNOWN, 0.50, ("BACKGROUND_CHANGE_AMBIGUOUS",)


def draw_classification_overlay(
    image: np.ndarray,
    grid: StandardGridModel,
    result: CellClassificationResult,
) -> np.ndarray:
    """Render all four states on a rectified board for inspection and replay."""
    output = image.copy()
    by_coord = {observation.coord: observation for observation in result.observations}
    for roi in grid.rois:
        observation = by_coord[roi.coord]
        center = (int(round(roi.center_x)), int(round(roi.center_y)))
        if observation.state == CellState.BLACK:
            cv2.circle(output, center, 11, (20, 20, 20), -1, cv2.LINE_AA)
            cv2.circle(output, center, 11, (255, 120, 0), 2, cv2.LINE_AA)
        elif observation.state == CellState.WHITE:
            cv2.circle(output, center, 11, (245, 245, 245), -1, cv2.LINE_AA)
            cv2.circle(output, center, 11, (0, 80, 255), 2, cv2.LINE_AA)
        elif observation.state == CellState.UNKNOWN:
            cv2.line(output, (center[0] - 7, center[1] - 7), (center[0] + 7, center[1] + 7), (0, 220, 255), 2, cv2.LINE_AA)
            cv2.line(output, (center[0] + 7, center[1] - 7), (center[0] - 7, center[1] + 7), (0, 220, 255), 2, cv2.LINE_AA)
        else:
            cv2.circle(output, center, 2, (40, 190, 40), -1, cv2.LINE_AA)
    cv2.rectangle(output, (0, 0), (output.shape[1] - 1, 31), (25, 25, 25), -1)
    summary = "MODE_CLASSIC  B:{} W:{} U:{}  confidence:{:.2f}".format(
        result.snapshot.count(CellState.BLACK),
        result.snapshot.count(CellState.WHITE),
        result.snapshot.count(CellState.UNKNOWN),
        result.snapshot.confidence,
    )
    cv2.putText(output, summary, (10, 22), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (240, 240, 240), 1, cv2.LINE_AA)
    return output


def _difference_shape(
    gray_patch: np.ndarray,
    mask: np.ndarray,
    reference_patch: np.ndarray | None,
) -> tuple[float, float, float]:
    if reference_patch is not None:
        reference_gray = (
            cv2.cvtColor(reference_patch, cv2.COLOR_BGR2GRAY)
            if reference_patch.ndim == 3
            else reference_patch
        )
        difference = cv2.absdiff(gray_patch, reference_gray)
    else:
        difference = cv2.absdiff(gray_patch, np.full_like(gray_patch, int(np.median(gray_patch))))
    binary = np.where((difference >= 18) & (mask > 0), 255, 0).astype(np.uint8)
    mask_area = float(np.count_nonzero(mask))
    difference_ratio = float(np.count_nonzero(binary) / max(mask_area, 1.0))
    contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not contours:
        return 0.0, difference_ratio, 0.0
    contour = max(contours, key=cv2.contourArea)
    area = float(cv2.contourArea(contour))
    perimeter = float(cv2.arcLength(contour, True))
    if area <= 0.0 or perimeter <= 0.0:
        return 0.0, difference_ratio, 0.0
    circularity = float(min(1.0, 4.0 * np.pi * area / (perimeter * perimeter)))
    return circularity, difference_ratio, float(area / max(mask_area, 1.0))
