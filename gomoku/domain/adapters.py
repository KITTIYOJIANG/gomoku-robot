"""Explicit compatibility adapters for the pre-domain-model host code."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .board import BOARD_SIZE, BoardSnapshot, CellState

if TYPE_CHECKING:
    from gomoku.core import GomokuBoard


def snapshot_from_legacy_board(
    board: "GomokuBoard",
    *,
    captured_at: float,
    frame_id: str | None = None,
) -> BoardSnapshot:
    if board.size != BOARD_SIZE:
        raise ValueError(f"legacy board must be {BOARD_SIZE}x{BOARD_SIZE}")
    return BoardSnapshot.from_rows(
        board.grid,
        captured_at=captured_at,
        frame_id=frame_id,
    )


def snapshot_to_legacy_board(snapshot: BoardSnapshot) -> "GomokuBoard":
    """Convert only complete observations; UNKNOWN is never treated as EMPTY."""

    if snapshot.has_unknown:
        raise ValueError("cannot convert a board containing UNKNOWN to GomokuBoard")

    from gomoku.core import GomokuBoard, Stone

    board = GomokuBoard(size=BOARD_SIZE)
    board.grid = [
        [Stone(int(cell)) for cell in row]
        for row in snapshot.cells
    ]
    board.move_count = sum(
        cell in (CellState.BLACK, CellState.WHITE)
        for row in snapshot.cells
        for cell in row
    )
    return board
