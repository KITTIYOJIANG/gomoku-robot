"""Deterministic 15x15 grid and circular ROIs for rectified board images."""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

import cv2
import numpy as np


@dataclass(frozen=True)
class CellOverride:
    offset_x: float = 0.0
    offset_y: float = 0.0
    roi_radius: int | None = None


@dataclass(frozen=True)
class StandardGridConfig:
    board_size: int
    board_margin_x: float
    board_margin_y: float
    grid_offset_x: float
    grid_offset_y: float
    grid_scale_x: float
    grid_scale_y: float
    roi_radius: int
    center_radius: int
    edge_radius: int
    cell_overrides: dict[tuple[int, int], CellOverride]

    @classmethod
    def from_file(cls, path: str | Path) -> "StandardGridConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "StandardGridConfig":
        overrides: dict[tuple[int, int], CellOverride] = {}
        for key, value in data.get("cell_overrides", {}).items():
            row_text, col_text = key.split(",", maxsplit=1)
            coord = (int(row_text), int(col_text))
            offset = value.get("offset", [0.0, 0.0])
            overrides[coord] = CellOverride(
                offset_x=float(offset[0]),
                offset_y=float(offset[1]),
                roi_radius=(
                    None if value.get("roi_radius") is None else int(value["roi_radius"])
                ),
            )
        config = cls(
            board_size=int(data.get("board_size", 15)),
            board_margin_x=float(data.get("board_margin_x", 0.0)),
            board_margin_y=float(data.get("board_margin_y", 0.0)),
            grid_offset_x=float(data.get("grid_offset_x", 0.0)),
            grid_offset_y=float(data.get("grid_offset_y", 0.0)),
            grid_scale_x=float(data.get("grid_scale_x", 1.0)),
            grid_scale_y=float(data.get("grid_scale_y", 1.0)),
            roi_radius=int(data.get("roi_radius", 14)),
            center_radius=int(data.get("center_radius", 3)),
            edge_radius=int(data.get("edge_radius", 12)),
            cell_overrides=overrides,
        )
        config.validate()
        return config

    def validate(self) -> None:
        if self.board_size != 15:
            raise ValueError("standard Gomoku grid must be exactly 15x15")
        if min(self.board_margin_x, self.board_margin_y) < 0:
            raise ValueError("board margins must not be negative")
        if min(self.grid_scale_x, self.grid_scale_y) <= 0:
            raise ValueError("grid scales must be positive")
        if min(self.roi_radius, self.center_radius, self.edge_radius) <= 0:
            raise ValueError("ROI radii must be positive")
        for coord, override in self.cell_overrides.items():
            _validate_coord(coord, self.board_size)
            if override.roi_radius is not None and override.roi_radius <= 0:
                raise ValueError(f"ROI radius override must be positive: {coord}")


@dataclass(frozen=True)
class CircularRoi:
    row: int
    col: int
    center_x: float
    center_y: float
    radius: int
    x0: int
    y0: int
    x1: int
    y1: int

    @property
    def coord(self) -> tuple[int, int]:
        return self.row, self.col

    def extract(self, image: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        patch = image[self.y0 : self.y1, self.x0 : self.x1]
        if patch.size == 0:
            raise ValueError(f"empty ROI at {self.coord}")
        mask = np.zeros(patch.shape[:2], dtype=np.uint8)
        local_center = (
            int(round(self.center_x)) - self.x0,
            int(round(self.center_y)) - self.y0,
        )
        cv2.circle(mask, local_center, self.radius, 255, -1)
        return patch, mask


class StandardGridModel:
    def __init__(self, width: int, height: int, config: StandardGridConfig) -> None:
        if width < 15 or height < 15:
            raise ValueError("standard board image is too small")
        self.width = int(width)
        self.height = int(height)
        self.config = config
        self.points = self._generate_points()
        self._validate_spacing()
        self.rois = tuple(
            self._build_roi(row, col)
            for row in range(config.board_size)
            for col in range(config.board_size)
        )
        self._roi_masks = tuple(self._build_roi_mask(roi) for roi in self.rois)

    @classmethod
    def for_image(
        cls,
        image: np.ndarray,
        config: StandardGridConfig,
    ) -> "StandardGridModel":
        if image is None or image.size == 0:
            raise ValueError("standard board image is empty")
        height, width = image.shape[:2]
        return cls(width, height, config)

    def point(self, row: int, col: int) -> tuple[float, float]:
        _validate_coord((row, col), self.config.board_size)
        x, y = self.points[row, col]
        return float(x), float(y)

    def roi(self, row: int, col: int) -> CircularRoi:
        _validate_coord((row, col), self.config.board_size)
        return self.rois[row * self.config.board_size + col]

    def roi_mask(self, row: int, col: int) -> np.ndarray:
        """Return a cached read-only circular mask for repeated frame processing."""
        _validate_coord((row, col), self.config.board_size)
        return self._roi_masks[row * self.config.board_size + col]

    def nearest_coord(
        self,
        pixel_x: float,
        pixel_y: float,
        *,
        maximum_distance: float | None = None,
    ) -> tuple[int, int] | None:
        distances = np.linalg.norm(
            self.points - np.array([pixel_x, pixel_y], dtype=np.float32),
            axis=2,
        )
        flat_index = int(np.argmin(distances))
        row, col = np.unravel_index(flat_index, distances.shape)
        if maximum_distance is not None and distances[row, col] > maximum_distance:
            return None
        return int(row), int(col)

    def roi_statistics(self, image: np.ndarray, row: int, col: int) -> dict[str, float]:
        patch, mask = self.roi(row, col).extract(image)
        gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY) if patch.ndim == 3 else patch
        pixels = gray[mask > 0]
        if pixels.size == 0:
            raise ValueError(f"ROI mask contains no pixels at {(row, col)}")
        return {
            "gray_mean": float(np.mean(pixels)),
            "gray_std": float(np.std(pixels)),
            "gray_min": float(np.min(pixels)),
            "gray_max": float(np.max(pixels)),
            "pixel_count": float(pixels.size),
        }

    def _generate_points(self) -> np.ndarray:
        cfg = self.config
        left = cfg.board_margin_x
        right = self.width - 1.0 - cfg.board_margin_x
        top = cfg.board_margin_y
        bottom = self.height - 1.0 - cfg.board_margin_y
        if right <= left or bottom <= top:
            raise ValueError("board margins leave no usable grid area")

        center_x = (left + right) / 2.0
        center_y = (top + bottom) / 2.0
        left = center_x + (left - center_x) * cfg.grid_scale_x + cfg.grid_offset_x
        right = center_x + (right - center_x) * cfg.grid_scale_x + cfg.grid_offset_x
        top = center_y + (top - center_y) * cfg.grid_scale_y + cfg.grid_offset_y
        bottom = center_y + (bottom - center_y) * cfg.grid_scale_y + cfg.grid_offset_y

        xs = np.linspace(left, right, cfg.board_size, dtype=np.float32)
        ys = np.linspace(top, bottom, cfg.board_size, dtype=np.float32)
        points = np.stack(np.meshgrid(xs, ys), axis=-1)
        for (row, col), override in cfg.cell_overrides.items():
            points[row, col, 0] += override.offset_x
            points[row, col, 1] += override.offset_y
        return points

    def _validate_spacing(self) -> None:
        horizontal = np.linalg.norm(self.points[:, 1:] - self.points[:, :-1], axis=2)
        vertical = np.linalg.norm(self.points[1:] - self.points[:-1], axis=2)
        minimum_spacing = float(min(np.min(horizontal), np.min(vertical)))
        radii = [self.config.roi_radius, self.config.edge_radius]
        radii.extend(
            override.roi_radius
            for override in self.config.cell_overrides.values()
            if override.roi_radius is not None
        )
        if 2 * max(radii) >= minimum_spacing:
            raise ValueError(
                "ROI diameter must be smaller than minimum grid spacing: "
                f"diameter={2 * max(radii)}, spacing={minimum_spacing:.2f}"
            )

    def _build_roi(self, row: int, col: int) -> CircularRoi:
        x, y = self.point(row, col)
        override = self.config.cell_overrides.get((row, col))
        on_edge = row in (0, self.config.board_size - 1) or col in (
            0,
            self.config.board_size - 1,
        )
        radius = self.config.edge_radius if on_edge else self.config.roi_radius
        if override is not None and override.roi_radius is not None:
            radius = override.roi_radius
        return CircularRoi(
            row=row,
            col=col,
            center_x=x,
            center_y=y,
            radius=radius,
            x0=max(0, int(np.floor(x - radius))),
            y0=max(0, int(np.floor(y - radius))),
            x1=min(self.width, int(np.ceil(x + radius)) + 1),
            y1=min(self.height, int(np.ceil(y + radius)) + 1),
        )

    @staticmethod
    def _build_roi_mask(roi: CircularRoi) -> np.ndarray:
        mask = np.zeros((roi.y1 - roi.y0, roi.x1 - roi.x0), dtype=np.uint8)
        local_center = (
            int(round(roi.center_x)) - roi.x0,
            int(round(roi.center_y)) - roi.y0,
        )
        cv2.circle(mask, local_center, roi.radius, 255, -1)
        mask.setflags(write=False)
        return mask


def draw_grid_rois(
    image: np.ndarray,
    model: StandardGridModel,
    *,
    selected: tuple[int, int] | None = None,
    show_labels: bool = True,
) -> np.ndarray:
    output = image.copy()
    for roi in model.rois:
        center = (int(round(roi.center_x)), int(round(roi.center_y)))
        color = (0, 0, 255) if roi.coord == selected else (0, 255, 0)
        thickness = 2 if roi.coord == selected else 1
        cv2.circle(output, center, roi.radius, color, thickness, cv2.LINE_AA)
        cv2.circle(output, center, model.config.center_radius, (255, 0, 255), -1)
        if show_labels:
            cv2.putText(
                output,
                f"{roi.row},{roi.col}",
                (center[0] + 3, center[1] - 3),
                cv2.FONT_HERSHEY_PLAIN,
                0.55,
                (255, 80, 0),
                1,
                cv2.LINE_AA,
            )
    return output


def _validate_coord(coord: tuple[int, int], board_size: int) -> None:
    row, col = coord
    if not (0 <= row < board_size and 0 <= col < board_size):
        raise ValueError(f"grid coordinate outside {board_size}x{board_size}: {coord}")
