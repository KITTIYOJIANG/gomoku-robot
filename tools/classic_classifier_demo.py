"""Run MODE_CLASSIC on one saved frame and export an explainable overlay."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku.domain import CellState
from vision.background_model import EmptyBoardModel
from vision.board_detector import warp_board
from vision.cell_classifier import (
    ClassicBoardClassifier,
    ClassicClassifierConfig,
    draw_classification_overlay,
)
from vision.grid_mapper import parse_corners
from vision.standard_grid import StandardGridConfig, StandardGridModel


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, help="Current board image")
    parser.add_argument("--empty-image", required=True, help="Empty-board reference image")
    parser.add_argument(
        "--corners",
        required=True,
        help='Source corners in "tl_x,tl_y;tr_x,tr_y;br_x,br_y;bl_x,bl_y" order',
    )
    parser.add_argument("--output", required=True, help="Overlay output path")
    parser.add_argument("--size", type=int, default=600)
    parser.add_argument("--grid-config", default="config/vision_grid.json")
    parser.add_argument("--classifier-config", default="config/classic_cell_classifier.json")
    return parser


def main() -> None:
    args = build_parser().parse_args()
    corners = parse_corners(args.corners)
    source = cv2.imread(args.image)
    empty_source = cv2.imread(args.empty_image)
    if source is None:
        raise FileNotFoundError(args.image)
    if empty_source is None:
        raise FileNotFoundError(args.empty_image)

    image = warp_board(source, corners, args.size)
    empty = warp_board(empty_source, corners, args.size)
    grid_config = StandardGridConfig.from_file(args.grid_config)
    grid = StandardGridModel.for_image(image, grid_config)
    background = EmptyBoardModel.capture([empty.copy() for _ in range(5)], grid)
    classifier = ClassicBoardClassifier(
        ClassicClassifierConfig.from_file(args.classifier_config)
    )
    result = classifier.classify(image, grid, background=background, frame_id=args.image)
    overlay = draw_classification_overlay(image, grid, result)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), overlay):
        raise OSError(f"could not write {output}")
    print(f"output={output}")
    print(
        "black={} white={} unknown={} confidence={:.3f} warnings={}".format(
            result.snapshot.count(CellState.BLACK),
            result.snapshot.count(CellState.WHITE),
            result.snapshot.count(CellState.UNKNOWN),
            result.snapshot.confidence,
            list(result.warnings),
        )
    )


if __name__ == "__main__":
    main()
