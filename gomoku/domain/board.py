"""Canonical board-domain types shared by vision, game logic and control."""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
import json
from pathlib import Path
import time
from typing import Iterable, Mapping, Sequence, Tuple


BOARD_SIZE = 15
Coord = Tuple[int, int]


class CellState(IntEnum):
    """A cell classification produced by the host vision pipeline."""

    EMPTY = 0
    BLACK = 1
    WHITE = 2
    UNKNOWN = 3


def validate_coord(coord: Coord, size: int = BOARD_SIZE) -> Coord:
    row, col = coord
    if not (0 <= row < size and 0 <= col < size):
        raise ValueError(f"coordinate outside {size}x{size} board: {coord}")
    return row, col


@dataclass(frozen=True)
class CellObservation:
    """Classification and diagnostics for one board intersection."""

    coord: Coord
    state: CellState
    confidence: float
    features: Mapping[str, float]

    def __post_init__(self) -> None:
        validate_coord(self.coord)
        object.__setattr__(self, "state", CellState(self.state))
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("cell confidence must be in [0, 1]")
        object.__setattr__(self, "features", dict(self.features))


@dataclass(frozen=True)
class BoardSnapshot:
    """Immutable 15x15 observation used at subsystem boundaries."""

    cells: Tuple[Tuple[CellState, ...], ...]
    captured_at: float
    confidence: float = 1.0
    frame_id: str | None = None

    def __post_init__(self) -> None:
        normalized = tuple(tuple(CellState(cell) for cell in row) for row in self.cells)
        if len(normalized) != BOARD_SIZE or any(len(row) != BOARD_SIZE for row in normalized):
            raise ValueError(f"board snapshot must be exactly {BOARD_SIZE}x{BOARD_SIZE}")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("board confidence must be in [0, 1]")
        object.__setattr__(self, "cells", normalized)

    @classmethod
    def empty(
        cls,
        *,
        captured_at: float | None = None,
        frame_id: str | None = None,
    ) -> "BoardSnapshot":
        rows = tuple(
            tuple(CellState.EMPTY for _ in range(BOARD_SIZE))
            for _ in range(BOARD_SIZE)
        )
        return cls(rows, time.time() if captured_at is None else captured_at, frame_id=frame_id)

    @classmethod
    def from_rows(
        cls,
        rows: Sequence[Sequence[int | CellState]],
        *,
        captured_at: float | None = None,
        confidence: float = 1.0,
        frame_id: str | None = None,
    ) -> "BoardSnapshot":
        cells = tuple(tuple(CellState(cell) for cell in row) for row in rows)
        return cls(
            cells=cells,
            captured_at=time.time() if captured_at is None else captured_at,
            confidence=confidence,
            frame_id=frame_id,
        )

    def at(self, row: int, col: int) -> CellState:
        validate_coord((row, col))
        return self.cells[row][col]

    def get_board(self) -> Tuple[Tuple[CellState, ...], ...]:
        return self.cells

    def get_cell(self, row: int, col: int) -> CellState:
        return self.at(row, col)

    def count(self, state: CellState) -> int:
        target = CellState(state)
        return sum(cell == target for row in self.cells for cell in row)

    def count_black(self) -> int:
        return self.count(CellState.BLACK)

    def count_white(self) -> int:
        return self.count(CellState.WHITE)

    @property
    def has_unknown(self) -> bool:
        return self.count(CellState.UNKNOWN) > 0

    @property
    def is_decision_safe(self) -> bool:
        """Only complete observations may drive game or robot decisions."""

        return not self.has_unknown

    def with_cell(self, coord: Coord, state: CellState) -> "BoardSnapshot":
        row, col = validate_coord(coord)
        mutable = [list(board_row) for board_row in self.cells]
        mutable[row][col] = CellState(state)
        return BoardSnapshot.from_rows(
            mutable,
            captured_at=self.captured_at,
            confidence=self.confidence,
            frame_id=self.frame_id,
        )

    def get_diff(self, current: "BoardSnapshot") -> "BoardDelta":
        return BoardDelta.between(self, current)

    def to_dict(self) -> dict:
        return {
            "schema_version": 1,
            "board_size": BOARD_SIZE,
            "captured_at": self.captured_at,
            "confidence": self.confidence,
            "frame_id": self.frame_id,
            "cells": [[int(cell) for cell in row] for row in self.cells],
        }

    @classmethod
    def from_dict(cls, payload: Mapping) -> "BoardSnapshot":
        if payload.get("schema_version") != 1:
            raise ValueError("unsupported board snapshot schema_version")
        if payload.get("board_size") != BOARD_SIZE:
            raise ValueError(f"board_size must be {BOARD_SIZE}")
        return cls.from_rows(
            payload["cells"],
            captured_at=float(payload["captured_at"]),
            confidence=float(payload.get("confidence", 1.0)),
            frame_id=payload.get("frame_id"),
        )

    def save_board(self, path: str | Path) -> None:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    @classmethod
    def load_board(cls, path: str | Path) -> "BoardSnapshot":
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("board snapshot JSON root must be an object")
        return cls.from_dict(payload)

    @classmethod
    def reset_board(cls, *, captured_at: float | None = None) -> "BoardSnapshot":
        return cls.empty(captured_at=captured_at)


@dataclass(frozen=True)
class CellChange:
    coord: Coord
    before: CellState
    after: CellState

    def __post_init__(self) -> None:
        validate_coord(self.coord)
        object.__setattr__(self, "before", CellState(self.before))
        object.__setattr__(self, "after", CellState(self.after))


@dataclass(frozen=True)
class BoardDelta:
    """Structural difference between two immutable board snapshots."""

    changes: Tuple[CellChange, ...]

    @classmethod
    def between(cls, before: BoardSnapshot, after: BoardSnapshot) -> "BoardDelta":
        changes = tuple(
            CellChange((row, col), before.cells[row][col], after.cells[row][col])
            for row in range(BOARD_SIZE)
            for col in range(BOARD_SIZE)
            if before.cells[row][col] != after.cells[row][col]
        )
        return cls(changes)

    def additions(self) -> Tuple[CellChange, ...]:
        return tuple(
            change
            for change in self.changes
            if change.before == CellState.EMPTY
            and change.after in (CellState.BLACK, CellState.WHITE)
        )

    def contains_unknown(self) -> bool:
        return any(
            CellState.UNKNOWN in (change.before, change.after)
            for change in self.changes
        )


def rows_from_flat(states: Iterable[int | CellState]) -> Tuple[Tuple[CellState, ...], ...]:
    values = tuple(CellState(state) for state in states)
    expected = BOARD_SIZE * BOARD_SIZE
    if len(values) != expected:
        raise ValueError(f"expected {expected} cell states, got {len(values)}")
    return tuple(
        values[offset : offset + BOARD_SIZE]
        for offset in range(0, expected, BOARD_SIZE)
    )
