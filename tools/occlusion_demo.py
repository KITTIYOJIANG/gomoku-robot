"""Generate a replay visualization for whole-board occlusion and recovery."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku.domain import BoardSnapshot, CellState
from vision.background_model import EmptyBoardModel
from vision.board_detector import warp_board
from vision.grid_mapper import parse_corners
from vision.occlusion_detector import BoardOcclusionDetector, OcclusionConfig
from vision.standard_grid import StandardGridConfig, StandardGridModel


STONES = {
    (7, 7): CellState.BLACK,
    (7, 8): CellState.BLACK,
    (8, 8): CellState.BLACK,
    (6, 6): CellState.BLACK,
    (9, 7): CellState.BLACK,
    (8, 7): CellState.WHITE,
    (6, 7): CellState.WHITE,
    (9, 8): CellState.WHITE,
    (5, 6): CellState.WHITE,
    (10, 7): CellState.WHITE,
}


def _snapshot(default: CellState, stones: bool) -> BoardSnapshot:
    rows = [[default for _ in range(15)] for _ in range(15)]
    if stones:
        for (row, col), state in STONES.items():
            rows[row][col] = state
    return BoardSnapshot.from_rows(rows, confidence=0.90)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    corners = parse_corners("72,18;513,28;508,461;74,468")
    board = warp_board(
        cv2.imread(str(PROJECT_ROOT / "calibration_tools/board_010_random_game.jpg")),
        corners,
        600,
    )
    empty = warp_board(
        cv2.imread(str(PROJECT_ROOT / "calibration_tools/board_001_empty.jpg")),
        corners,
        600,
    )
    grid = StandardGridModel.for_image(
        board,
        StandardGridConfig.from_file(PROJECT_ROOT / "config/vision_grid.json"),
    )
    background = EmptyBoardModel.capture([empty.copy() for _ in range(5)], grid)
    detector = BoardOcclusionDetector(
        OcclusionConfig.from_file(PROJECT_ROOT / "config/board_occlusion.json")
    )
    stable = _snapshot(CellState.EMPTY, True)
    raw_clear = stable
    raw_hidden = _snapshot(CellState.UNKNOWN, False)
    hidden = board.copy()
    overlay = hidden.copy()
    cv2.rectangle(overlay, (90, 95), (520, 510), (30, 45, 75), -1)
    hidden = cv2.addWeighted(overlay, 0.86, hidden, 0.14, 0.0)

    frames = []
    result = detector.update(
        board,
        grid,
        raw_snapshot=raw_clear,
        stable_snapshot=stable,
        background=background,
    )
    frames.append((board, result, "NORMAL"))
    detector.update(
        hidden,
        grid,
        raw_snapshot=raw_hidden,
        stable_snapshot=stable,
        background=background,
    )
    result = detector.update(
        hidden,
        grid,
        raw_snapshot=raw_hidden,
        stable_snapshot=stable,
        background=background,
    )
    frames.append((hidden, result, "HAND / ARM"))
    for index in range(1, 4):
        result = detector.update(
            board,
            grid,
            raw_snapshot=raw_clear,
            stable_snapshot=stable,
            background=background,
        )
        frames.append((board, result, f"CLEAR {index}/3"))

    panels = []
    for image, result, label in frames:
        panel = cv2.resize(image, (280, 280), interpolation=cv2.INTER_AREA)
        color = (40, 180, 40) if not result.occluded else (30, 60, 230)
        cv2.rectangle(panel, (0, 0), (279, 56), (25, 25, 25), -1)
        cv2.putText(panel, label, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (235, 235, 235), 1, cv2.LINE_AA)
        cv2.putText(panel, result.state.value, (8, 46), cv2.FONT_HERSHEY_SIMPLEX, 0.72, color, 2, cv2.LINE_AA)
        cv2.rectangle(panel, (0, 232), (279, 279), (25, 25, 25), -1)
        metrics = result.metrics
        text = "roi:{:.2f} bg:{:.2f} motion:{:.2f}".format(
            metrics.changed_roi_ratio,
            metrics.background_difference_ratio,
            metrics.motion_ratio,
        )
        cv2.putText(panel, text, (7, 252), cv2.FONT_HERSHEY_SIMPLEX, 0.39, (230, 230, 230), 1, cv2.LINE_AA)
        cv2.putText(panel, "formal board: FROZEN" if result.occluded else "formal board: ENABLED", (7, 272), cv2.FONT_HERSHEY_SIMPLEX, 0.42, color, 1, cv2.LINE_AA)
        panels.append(panel)
    canvas = np.full((350, 1460, 3), 245, dtype=np.uint8)
    cv2.putText(canvas, "Stage 7 - whole-board occlusion freezes formal state until 3 clear frames", (25, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.78, (35, 35, 35), 2, cv2.LINE_AA)
    for index, panel in enumerate(panels):
        canvas[55:335, 20 + index * 288 : 300 + index * 288] = panel

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), canvas):
        raise OSError(f"could not write {output}")
    print(f"output={output}")
    print("sequence=CLEAR,OCCLUDED,RECOVERING,RECOVERING,CLEAR")


if __name__ == "__main__":
    main()
