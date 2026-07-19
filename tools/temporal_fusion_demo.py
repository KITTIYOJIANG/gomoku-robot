"""Generate a deterministic timeline illustrating Stage 6 temporal fusion."""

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
from vision.temporal_board_fusion import TemporalBoardFusion, TemporalFusionConfig


COLORS = {
    CellState.EMPTY: (80, 185, 80),
    CellState.BLACK: (35, 35, 35),
    CellState.WHITE: (235, 235, 235),
    CellState.UNKNOWN: (0, 200, 255),
}


def _snapshot(center: CellState, frame: int) -> BoardSnapshot:
    rows = [[CellState.EMPTY for _ in range(15)] for _ in range(15)]
    rows[7][7] = center
    return BoardSnapshot.from_rows(rows, captured_at=float(frame), confidence=0.90, frame_id=str(frame))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    fusion = TemporalBoardFusion(
        TemporalFusionConfig.from_file(PROJECT_ROOT / "config/temporal_board_fusion.json"),
        initial_snapshot=_snapshot(CellState.EMPTY, 0),
    )
    sequence = [
        CellState.BLACK,
        CellState.UNKNOWN,
        CellState.BLACK,
        CellState.BLACK,
        CellState.EMPTY,
        CellState.UNKNOWN,
        CellState.BLACK,
        CellState.EMPTY,
        CellState.EMPTY,
        CellState.BLACK,
        CellState.BLACK,
        CellState.BLACK,
    ]
    records = []
    for index, raw_state in enumerate(sequence, start=1):
        if index == 8:
            fusion.set_arm_busy(True)
        if index == 10:
            fusion.set_arm_busy(False)
        was_recovering = fusion.recovery_pending
        result = fusion.update(_snapshot(raw_state, index))
        reason = (
            "RECOVERED"
            if was_recovering and not result.recovery_pending
            else result.reason
        )
        records.append((raw_state, result.stable_snapshot.at(7, 7), reason))

    canvas = np.full((430, 1260, 3), 250, dtype=np.uint8)
    cv2.putText(canvas, "Stage 6 - per-cell temporal fusion", (30, 42), cv2.FONT_HERSHEY_SIMPLEX, 1.0, (30, 30, 30), 2, cv2.LINE_AA)
    cv2.putText(canvas, "Single-frame noise, UNKNOWN, and arm occlusion never delete the stable stone", (30, 76), cv2.FONT_HERSHEY_SIMPLEX, 0.58, (70, 70, 70), 1, cv2.LINE_AA)
    start_x, cell_w = 190, 84
    row_y = {"RAW": 135, "STABLE": 235, "STATUS": 335}
    for label, y in row_y.items():
        cv2.putText(canvas, label, (30, y + 31), cv2.FONT_HERSHEY_SIMPLEX, 0.65, (40, 40, 40), 2, cv2.LINE_AA)
    for index, (raw_state, stable_state, reason) in enumerate(records, start=1):
        x = start_x + (index - 1) * cell_w
        if index in (8, 9):
            cv2.rectangle(canvas, (x - 5, 92), (x + cell_w - 10, 405), (245, 225, 205), -1)
        cv2.putText(canvas, f"F{index}", (x + 13, 112), cv2.FONT_HERSHEY_SIMPLEX, 0.48, (60, 60, 60), 1, cv2.LINE_AA)
        for state, y in ((raw_state, row_y["RAW"]), (stable_state, row_y["STABLE"])):
            cv2.circle(canvas, (x + 30, y + 25), 22, COLORS[state], -1, cv2.LINE_AA)
            cv2.circle(canvas, (x + 30, y + 25), 22, (80, 80, 80), 1, cv2.LINE_AA)
            text_color = (255, 255, 255) if state == CellState.BLACK else (40, 40, 40)
            cv2.putText(canvas, state.name[0], (x + 23, y + 32), cv2.FONT_HERSHEY_SIMPLEX, 0.55, text_color, 2, cv2.LINE_AA)
        status = {
            "ARM_BUSY": "BUSY",
            "ARM_RECOVERY_WARMUP": "WARM",
            "UPDATED": "COMMIT",
            "STABLE": "HOLD",
            "RECOVERED": "READY",
        }.get(reason, reason[:5])
        cv2.putText(canvas, status, (x - 2, row_y["STATUS"] + 28), cv2.FONT_HERSHEY_SIMPLEX, 0.38, (40, 75, 135), 1, cv2.LINE_AA)
    cv2.putText(canvas, "arm_busy", (start_x + 7 * cell_w, 420), cv2.FONT_HERSHEY_SIMPLEX, 0.47, (120, 70, 30), 1, cv2.LINE_AA)

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(output), canvas):
        raise OSError(f"could not write {output}")
    print(f"output={output}")
    print("final_stable=BLACK; arm_busy_frames=8,9; recovery_complete_frame=12")


if __name__ == "__main__":
    main()
