"""Generate Stage 12 evidence that DONE requires independent visual proof."""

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
    AiMoveVerificationConfig,
    AiMoveVerifier,
    BoardSnapshot,
    CellState,
    ExpectedAiMove,
)


def _board(white_at_target: bool) -> BoardSnapshot:
    rows = [[CellState.EMPTY for _ in range(15)] for _ in range(15)]
    rows[7][7] = CellState.BLACK
    if white_at_target:
        rows[7][8] = CellState.WHITE
    return BoardSnapshot.from_rows(rows, captured_at=0.0, confidence=0.90)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    before = _board(False)
    placed = _board(True)
    verifier = AiMoveVerifier(
        AiMoveVerificationConfig.from_file(
            PROJECT_ROOT / "config/ai_move_verification.json"
        )
    )
    verifier.start(ExpectedAiMove(7, 8, CellState.WHITE, 0.0), before)
    results = [verifier.observe(placed, observed_at=value) for value in (0.1, 0.2, 0.3)]
    boxes = [
        ("LOWER DONE", "not trusted", (150, 110, 55)),
        ("VISUAL FRAME 1", f"{results[0].status.value} 1/3", (150, 110, 55)),
        ("VISUAL FRAME 2", f"{results[1].status.value} 2/3", (150, 110, 55)),
        ("VISUAL FRAME 3", results[2].status.value, (65, 165, 80)),
        ("COMMIT", "verified_board updated", (65, 165, 80)),
    ]
    canvas = np.full((400, 1420, 3), 248, dtype=np.uint8)
    cv2.putText(canvas, "Stage 12 - arm DONE never commits a move without 3 consistent visual frames", (28, 40), cv2.FONT_HERSHEY_SIMPLEX, 0.82, (30, 30, 30), 2, cv2.LINE_AA)
    positions = [35, 310, 585, 860, 1135]
    for index, (title, subtitle, color) in enumerate(boxes):
        x, y = positions[index], 90
        cv2.rectangle(canvas, (x, y), (x + 245, y + 105), color, -1)
        cv2.rectangle(canvas, (x, y), (x + 245, y + 105), (45, 45, 45), 2)
        cv2.putText(canvas, title, (x + 10, y + 40), cv2.FONT_HERSHEY_SIMPLEX, 0.57, (255, 255, 255), 1, cv2.LINE_AA)
        cv2.putText(canvas, subtitle, (x + 10, y + 72), cv2.FONT_HERSHEY_SIMPLEX, 0.39, (245, 245, 245), 1, cv2.LINE_AA)
        if index < len(boxes) - 1:
            cv2.arrowedLine(canvas, (x + 245, y + 52), (positions[index + 1], y + 52), (70, 70, 70), 2, cv2.LINE_AA, tipLength=0.18)
    failures = ["TARGET_EMPTY", "WRONG_COLOR", "UNEXPECTED_BOARD_CHANGE", "BOARD_OCCLUDED", "VERIFY_TIMEOUT"]
    cv2.putText(canvas, "Explicit non-commit outcomes", (35, 265), cv2.FONT_HERSHEY_SIMPLEX, 0.62, (55, 55, 55), 2, cv2.LINE_AA)
    for index, label in enumerate(failures):
        x = 35 + index * 275
        cv2.rectangle(canvas, (x, 290), (x + 245, 345), (50, 75, 220), -1)
        cv2.putText(canvas, label, (x + 9, 325), cv2.FONT_HERSHEY_SIMPLEX, 0.45 if len(label) > 18 else 0.52, (255, 255, 255), 1, cv2.LINE_AA)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), canvas):
        raise OSError(f"could not write {output}")
    print(f"output={output}")
    print("success=" + results[-1].status.value)


if __name__ == "__main__":
    main()
