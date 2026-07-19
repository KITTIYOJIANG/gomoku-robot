"""Generate a visual event sequence for Stage 8 legal move validation."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gomoku.domain import (
    BoardSnapshot,
    CellState,
    FormalBoardVerifier,
    MoveValidationConfig,
)


def _board(stones: dict[tuple[int, int], CellState]) -> BoardSnapshot:
    rows = [[CellState.EMPTY for _ in range(15)] for _ in range(15)]
    for (row, col), state in stones.items():
        rows[row][col] = state
    return BoardSnapshot.from_rows(rows, confidence=0.90)


def _panel(board: BoardSnapshot, title: str, event: str, accepted: bool) -> np.ndarray:
    panel = np.full((300, 230, 3), (185, 215, 225), dtype=np.uint8)
    cv2.rectangle(panel, (0, 0), (229, 58), (28, 28, 28), -1)
    cv2.putText(panel, title, (8, 20), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (235, 235, 235), 1, cv2.LINE_AA)
    color = (45, 175, 45) if accepted else (35, 65, 225)
    cv2.putText(panel, event, (8, 45), cv2.FONT_HERSHEY_SIMPLEX, 0.47, color, 1, cv2.LINE_AA)
    left, top, step = 24, 76, 13
    for index in range(15):
        cv2.line(panel, (left, top + index * step), (left + 14 * step, top + index * step), (55, 65, 65), 1)
        cv2.line(panel, (left + index * step, top), (left + index * step, top + 14 * step), (55, 65, 65), 1)
    for row in range(15):
        for col in range(15):
            state = board.at(row, col)
            if state not in (CellState.BLACK, CellState.WHITE):
                continue
            center = (left + col * step, top + row * step)
            fill = (25, 25, 25) if state == CellState.BLACK else (245, 245, 245)
            cv2.circle(panel, center, 5, fill, -1, cv2.LINE_AA)
            cv2.circle(panel, center, 5, (70, 70, 70), 1, cv2.LINE_AA)
    footer = "COMMIT verified_board" if accepted else "REJECT - verified frozen"
    cv2.rectangle(panel, (0, 270), (229, 299), (28, 28, 28), -1)
    cv2.putText(panel, footer, (8, 290), cv2.FONT_HERSHEY_SIMPLEX, 0.40, color, 1, cv2.LINE_AA)
    return panel


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    initial_stones = {(7, 7): CellState.BLACK, (7, 8): CellState.WHITE}
    verifier = FormalBoardVerifier(
        MoveValidationConfig.from_file(PROJECT_ROOT / "config/move_validation.json"),
        initial_board=_board(initial_stones),
    )
    cases = []

    same = _board(initial_stones)
    cases.append(("No difference", same, verifier.evaluate(same, human_color=CellState.BLACK, is_human_turn=True)))

    black_stones = {**initial_stones, (8, 8): CellState.BLACK}
    legal_black = _board(black_stones)
    cases.append(("One black stone", legal_black, verifier.evaluate(legal_black, human_color=CellState.BLACK, is_human_turn=True)))

    multiple_board = _board({**black_stones, (8, 7): CellState.WHITE, (9, 9): CellState.WHITE})
    cases.append(("Two new stones", multiple_board, verifier.evaluate(multiple_board, human_color=CellState.WHITE, is_human_turn=True)))

    disappeared_stones = dict(black_stones)
    disappeared_stones.pop((7, 7))
    disappeared = _board(disappeared_stones)
    cases.append(("Stone removed", disappeared, verifier.evaluate(disappeared, human_color=CellState.WHITE, is_human_turn=True)))

    white_stones = {**black_stones, (8, 7): CellState.WHITE}
    white_board = _board(white_stones)
    cases.append(("Occluded frame", white_board, verifier.evaluate(white_board, human_color=CellState.WHITE, is_human_turn=True, board_occluded=True)))
    cases.append(("One white stone", white_board, verifier.evaluate(white_board, human_color=CellState.WHITE, is_human_turn=True)))

    panels = [
        _panel(board, title, result.event.value, result.accepted)
        for title, board, result in cases
    ]
    canvas = np.full((370, 1430, 3), 247, dtype=np.uint8)
    cv2.putText(canvas, "Stage 8 - only one legal EMPTY -> HUMAN_COLOR change enters verified_board", (24, 35), cv2.FONT_HERSHEY_SIMPLEX, 0.78, (35, 35, 35), 2, cv2.LINE_AA)
    for index, panel in enumerate(panels):
        canvas[55:355, 15 + index * 235 : 245 + index * 235] = panel
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), canvas):
        raise OSError(f"could not write {output}")
    print(f"output={output}")
    print("events=" + ",".join(result.event.value for _, _, result in cases))


if __name__ == "__main__":
    main()
