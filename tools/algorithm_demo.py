"""Generate Stage 9 AI decision-priority and safety evidence."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku.algorithm_service import AlgorithmConfig, GomokuAlgorithmService
from gomoku.domain import BoardSnapshot, CellState


def _board(stones: dict[tuple[int, int], CellState]) -> BoardSnapshot:
    rows = [[CellState.EMPTY for _ in range(15)] for _ in range(15)]
    for (row, col), state in stones.items():
        rows[row][col] = state
    return BoardSnapshot.from_rows(rows)


def _panel(title: str, board: BoardSnapshot, result) -> np.ndarray:
    panel = np.full((310, 275, 3), (185, 215, 225), dtype=np.uint8)
    cv2.rectangle(panel, (0, 0), (274, 67), (28, 28, 28), -1)
    cv2.putText(panel, title, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.52, (235, 235, 235), 1, cv2.LINE_AA)
    color = (45, 185, 45) if result.valid else (35, 65, 225)
    cv2.putText(panel, result.reason, (8, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.43, color, 1, cv2.LINE_AA)
    cv2.putText(panel, f"{result.elapsed_ms:.2f} ms", (8, 62), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (190, 190, 190), 1, cv2.LINE_AA)
    left, top, step = 42, 86, 14
    for index in range(15):
        cv2.line(panel, (left, top + index * step), (left + 14 * step, top + index * step), (55, 65, 65), 1)
        cv2.line(panel, (left + index * step, top), (left + index * step, top + 14 * step), (55, 65, 65), 1)
    for row in range(15):
        for col in range(15):
            state = board.at(row, col)
            center = (left + col * step, top + row * step)
            if state in (CellState.BLACK, CellState.WHITE):
                fill = (25, 25, 25) if state == CellState.BLACK else (245, 245, 245)
                cv2.circle(panel, center, 6, fill, -1, cv2.LINE_AA)
                cv2.circle(panel, center, 6, (70, 70, 70), 1, cv2.LINE_AA)
            elif state == CellState.UNKNOWN:
                cv2.line(panel, (center[0] - 5, center[1] - 5), (center[0] + 5, center[1] + 5), (0, 160, 255), 2)
                cv2.line(panel, (center[0] + 5, center[1] - 5), (center[0] - 5, center[1] + 5), (0, 160, 255), 2)
    if result.move is not None:
        center = (left + result.col * step, top + result.row * step)
        cv2.circle(panel, center, 9, (40, 210, 40), 2, cv2.LINE_AA)
        cv2.drawMarker(panel, center, (40, 210, 40), cv2.MARKER_CROSS, 12, 2)
    return panel


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    config = AlgorithmConfig.from_file(PROJECT_ROOT / "config/gomoku_algorithm.json")
    direct = {
        **{(7, col): CellState.BLACK for col in range(3, 7)},
        (0, 0): CellState.WHITE,
        (0, 2): CellState.WHITE,
        (0, 4): CellState.WHITE,
        (1, 0): CellState.WHITE,
    }
    block = {
        **{(7, col): CellState.BLACK for col in range(3, 7)},
        (6, 4): CellState.WHITE,
        (6, 5): CellState.WHITE,
        (8, 5): CellState.WHITE,
    }
    cases = []
    board = _board({})
    cases.append(("Empty board", board, GomokuAlgorithmService(config).decide(board, ai_color=CellState.BLACK, human_color=CellState.WHITE)))
    board = _board(direct)
    cases.append(("AI can win", board, GomokuAlgorithmService(config).decide(board, ai_color=CellState.BLACK, human_color=CellState.WHITE)))
    board = _board(block)
    cases.append(("Human can win", board, GomokuAlgorithmService(config).decide(board, ai_color=CellState.WHITE, human_color=CellState.BLACK)))
    board = _board({(7, 7): CellState.BLACK})
    cases.append(("0.001 ms limit", board, GomokuAlgorithmService(config).decide(board, ai_color=CellState.WHITE, human_color=CellState.BLACK, time_limit_ms=0.001)))
    board = _board({(7, 7): CellState.UNKNOWN})
    cases.append(("Unsafe input", board, GomokuAlgorithmService(config).decide(board, ai_color=CellState.BLACK, human_color=CellState.WHITE)))

    canvas = np.full((380, 1430, 3), 247, dtype=np.uint8)
    cv2.putText(canvas, "Stage 9 - validated input, tactical priority, deterministic timing, checked output", (24, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.78, (35, 35, 35), 2, cv2.LINE_AA)
    for index, (title, board, result) in enumerate(cases):
        canvas[55:365, 15 + index * 282 : 290 + index * 282] = _panel(title, board, result)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), canvas):
        raise OSError(f"could not write {output}")
    print(f"output={output}")
    print("results=" + ",".join(result.reason for _, _, result in cases))


if __name__ == "__main__":
    main()
