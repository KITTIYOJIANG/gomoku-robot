"""Board-difference validation and formal human-move events."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import Enum
import json
from pathlib import Path
from typing import Any, Callable, Mapping, Sequence

from .board import (
    BoardDelta,
    BoardSnapshot,
    CellObservation,
    CellState,
    Coord,
    validate_coord,
)


class MoveEvent(str, Enum):
    NO_CHANGE = "NO_CHANGE"
    ONE_LEGAL_MOVE = "ONE_LEGAL_MOVE"
    MULTIPLE_CHANGES = "MULTIPLE_CHANGES"
    PIECE_DISAPPEARED = "PIECE_DISAPPEARED"
    COLOR_CHANGED = "COLOR_CHANGED"
    TURN_INVALID = "TURN_INVALID"
    BOARD_UNSTABLE = "BOARD_UNSTABLE"
    BOARD_OCCLUDED = "BOARD_OCCLUDED"


@dataclass(frozen=True)
class MoveValidationConfig:
    maximum_unknown_cells: int = 0
    minimum_move_confidence: float = 0.60
    enforce_black_starts_count_relation: bool = True

    @classmethod
    def from_file(cls, path: str | Path) -> "MoveValidationConfig":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "MoveValidationConfig":
        config = cls(
            maximum_unknown_cells=int(data.get("maximum_unknown_cells", 0)),
            minimum_move_confidence=float(data.get("minimum_move_confidence", 0.60)),
            enforce_black_starts_count_relation=bool(
                data.get("enforce_black_starts_count_relation", True)
            ),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if self.maximum_unknown_cells < 0:
            raise ValueError("maximum_unknown_cells must not be negative")
        if not 0.0 <= self.minimum_move_confidence <= 1.0:
            raise ValueError("minimum_move_confidence must be in [0,1]")


@dataclass(frozen=True)
class HumanMove:
    row: int
    col: int
    color: CellState
    confidence: float
    timestamp: float

    def __post_init__(self) -> None:
        validate_coord((self.row, self.col))
        object.__setattr__(self, "color", CellState(self.color))
        if self.color not in (CellState.BLACK, CellState.WHITE):
            raise ValueError("human move color must be BLACK or WHITE")
        if not 0.0 <= self.confidence <= 1.0:
            raise ValueError("human move confidence must be in [0,1]")

    @property
    def coord(self) -> Coord:
        return self.row, self.col


@dataclass(frozen=True)
class MoveValidationResult:
    event: MoveEvent
    accepted: bool
    move: HumanMove | None
    delta: BoardDelta
    previous_board: BoardSnapshot
    candidate_board: BoardSnapshot
    verified_board: BoardSnapshot
    reasons: tuple[str, ...]


class FormalBoardVerifier:
    """Keep candidate observations separate from the last verified board."""

    def __init__(
        self,
        config: MoveValidationConfig,
        *,
        initial_board: BoardSnapshot | None = None,
    ) -> None:
        config.validate()
        self.config = config
        self._verified_board = initial_board or BoardSnapshot.empty()
        self._previous_board = self._verified_board
        self._candidate_board = self._verified_board

    @property
    def verified_board(self) -> BoardSnapshot:
        return self._verified_board

    @property
    def previous_board(self) -> BoardSnapshot:
        return self._previous_board

    @property
    def candidate_board(self) -> BoardSnapshot:
        return self._candidate_board

    def get_board(self) -> BoardSnapshot:
        return self._verified_board

    def get_cell(self, row: int, col: int) -> CellState:
        return self._verified_board.get_cell(row, col)

    def get_diff(self, candidate: BoardSnapshot) -> BoardDelta:
        return self._verified_board.get_diff(candidate)

    def count_black(self) -> int:
        return self._verified_board.count_black()

    def count_white(self) -> int:
        return self._verified_board.count_white()

    def evaluate(
        self,
        candidate: BoardSnapshot,
        *,
        human_color: CellState,
        is_human_turn: bool,
        observations: Sequence[CellObservation] | None = None,
        board_stable: bool = True,
        board_occluded: bool = False,
        arm_busy: bool = False,
    ) -> MoveValidationResult:
        self._candidate_board = candidate
        result = self.inspect(
            self._verified_board,
            candidate,
            human_color=human_color,
            is_human_turn=is_human_turn,
            observations=observations,
            board_stable=board_stable,
            board_occluded=board_occluded,
            arm_busy=arm_busy,
        )
        if result.accepted:
            self._previous_board = self._verified_board
            self._verified_board = candidate
            result = replace(result, verified_board=self._verified_board)
        return result

    def inspect(
        self,
        previous: BoardSnapshot,
        candidate: BoardSnapshot,
        *,
        human_color: CellState,
        is_human_turn: bool,
        observations: Sequence[CellObservation] | None = None,
        board_stable: bool = True,
        board_occluded: bool = False,
        arm_busy: bool = False,
    ) -> MoveValidationResult:
        human_color = CellState(human_color)
        if human_color not in (CellState.BLACK, CellState.WHITE):
            raise ValueError("human_color must be BLACK or WHITE")
        delta = BoardDelta.between(previous, candidate)

        def rejected(event: MoveEvent, *reasons: str) -> MoveValidationResult:
            return MoveValidationResult(
                event=event,
                accepted=False,
                move=None,
                delta=delta,
                previous_board=previous,
                candidate_board=candidate,
                verified_board=previous,
                reasons=tuple(reasons),
            )

        if board_occluded or arm_busy:
            return rejected(
                MoveEvent.BOARD_OCCLUDED,
                "BOARD_OCCLUDED" if board_occluded else "ARM_BUSY",
            )
        if not board_stable:
            return rejected(MoveEvent.BOARD_UNSTABLE, "TEMPORAL_BOARD_NOT_STABLE")
        if previous.count(CellState.UNKNOWN) > self.config.maximum_unknown_cells:
            return rejected(MoveEvent.BOARD_UNSTABLE, "VERIFIED_BOARD_CONTAINS_UNKNOWN")
        if candidate.count(CellState.UNKNOWN) > self.config.maximum_unknown_cells:
            return rejected(MoveEvent.BOARD_UNSTABLE, "TOO_MANY_UNKNOWN_CELLS")
        if not delta.changes:
            return rejected(MoveEvent.NO_CHANGE, "NO_BOARD_DIFFERENCE")

        if any(
            change.before in (CellState.BLACK, CellState.WHITE)
            and change.after in (CellState.EMPTY, CellState.UNKNOWN)
            for change in delta.changes
        ):
            return rejected(MoveEvent.PIECE_DISAPPEARED, "EXISTING_PIECE_DISAPPEARED")
        if any(
            change.before in (CellState.BLACK, CellState.WHITE)
            and change.after in (CellState.BLACK, CellState.WHITE)
            and change.before != change.after
            for change in delta.changes
        ):
            return rejected(MoveEvent.COLOR_CHANGED, "EXISTING_PIECE_COLOR_CHANGED")
        if len(delta.changes) != 1:
            return rejected(MoveEvent.MULTIPLE_CHANGES, "EXPECTED_EXACTLY_ONE_CHANGE")

        change = delta.changes[0]
        if not (
            change.before == CellState.EMPTY
            and change.after in (CellState.BLACK, CellState.WHITE)
        ):
            return rejected(MoveEvent.BOARD_UNSTABLE, "UNSUPPORTED_CELL_TRANSITION")
        if not is_human_turn:
            return rejected(MoveEvent.TURN_INVALID, "NOT_HUMAN_TURN")
        if change.after != human_color:
            return rejected(MoveEvent.TURN_INVALID, "UNEXPECTED_HUMAN_COLOR")
        if self.config.enforce_black_starts_count_relation:
            if not _valid_gomoku_counts(previous):
                return rejected(MoveEvent.BOARD_UNSTABLE, "PREVIOUS_COLOR_COUNTS_INVALID")
            expected_before = (
                previous.count_black() == previous.count_white()
                if human_color == CellState.BLACK
                else previous.count_black() == previous.count_white() + 1
            )
            if not expected_before or not _valid_gomoku_counts(candidate):
                return rejected(MoveEvent.TURN_INVALID, "COLOR_COUNT_OR_TURN_ORDER_INVALID")

        confidence = candidate.confidence
        if observations is not None:
            by_coord = {observation.coord: observation for observation in observations}
            observation = by_coord.get(change.coord)
            if observation is None or observation.state != change.after:
                return rejected(MoveEvent.BOARD_UNSTABLE, "MOVE_OBSERVATION_MISSING")
            confidence = observation.confidence
        if confidence < self.config.minimum_move_confidence:
            return rejected(MoveEvent.BOARD_UNSTABLE, "MOVE_CONFIDENCE_TOO_LOW")

        move = HumanMove(
            row=change.coord[0],
            col=change.coord[1],
            color=change.after,
            confidence=confidence,
            timestamp=candidate.captured_at,
        )
        return MoveValidationResult(
            event=MoveEvent.ONE_LEGAL_MOVE,
            accepted=True,
            move=move,
            delta=delta,
            previous_board=previous,
            candidate_board=candidate,
            verified_board=candidate,
            reasons=("ONE_EMPTY_TO_HUMAN_COLOR",),
        )

    def transition_guard(
        self,
        *,
        human_color: CellState,
        is_human_turn: bool,
        board_stable: bool = True,
        board_occluded: bool = False,
        arm_busy: bool = False,
    ) -> Callable[[BoardSnapshot, BoardSnapshot], tuple[bool, str]]:
        def guard(previous: BoardSnapshot, candidate: BoardSnapshot) -> tuple[bool, str]:
            result = self.inspect(
                previous,
                candidate,
                human_color=human_color,
                is_human_turn=is_human_turn,
                board_stable=board_stable,
                board_occluded=board_occluded,
                arm_busy=arm_busy,
            )
            return (
                result.event in (MoveEvent.NO_CHANGE, MoveEvent.ONE_LEGAL_MOVE),
                result.event.value,
            )

        return guard

    def reset_board(self, board: BoardSnapshot | None = None) -> None:
        replacement = board or BoardSnapshot.empty()
        self._verified_board = replacement
        self._previous_board = replacement
        self._candidate_board = replacement

    def save_board(self, path: str | Path) -> None:
        self._verified_board.save_board(path)

    def load_board(self, path: str | Path) -> BoardSnapshot:
        loaded = BoardSnapshot.load_board(path)
        self.reset_board(loaded)
        return loaded


def _valid_gomoku_counts(board: BoardSnapshot) -> bool:
    black = board.count_black()
    white = board.count_white()
    return black == white or black == white + 1
