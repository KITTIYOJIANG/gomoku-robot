"""Post-arm visual verification before committing an AI move."""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from .board import BoardDelta, BoardSnapshot, CellObservation, CellState, validate_coord


class AiMoveVerificationStatus(str, Enum):
    WAITING_FOR_STABLE = "WAITING_FOR_STABLE"
    VERIFYING = "VERIFYING"
    VERIFIED = "VERIFIED"
    VERIFY_TIMEOUT = "VERIFY_TIMEOUT"
    TARGET_EMPTY = "TARGET_EMPTY"
    WRONG_COLOR = "WRONG_COLOR"
    UNEXPECTED_BOARD_CHANGE = "UNEXPECTED_BOARD_CHANGE"
    BOARD_OCCLUDED = "BOARD_OCCLUDED"


@dataclass(frozen=True)
class AiMoveVerificationConfig:
    required_consistent_frames: int = 3
    failure_consistent_frames: int = 3
    timeout_seconds: float = 5.0
    minimum_target_confidence: float = 0.60
    maximum_unknown_cells: int = 0

    @classmethod
    def from_file(cls, path: str | Path) -> "AiMoveVerificationConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        config = cls(
            required_consistent_frames=int(data.get("required_consistent_frames", 3)),
            failure_consistent_frames=int(data.get("failure_consistent_frames", 3)),
            timeout_seconds=float(data.get("timeout_seconds", 5.0)),
            minimum_target_confidence=float(data.get("minimum_target_confidence", 0.60)),
            maximum_unknown_cells=int(data.get("maximum_unknown_cells", 0)),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if min(self.required_consistent_frames, self.failure_consistent_frames) < 1:
            raise ValueError("AI verification frame counts must be positive")
        if self.timeout_seconds <= 0.0:
            raise ValueError("AI verification timeout must be positive")
        if not 0.0 <= self.minimum_target_confidence <= 1.0:
            raise ValueError("minimum_target_confidence must be in [0,1]")
        if self.maximum_unknown_cells < 0:
            raise ValueError("maximum_unknown_cells must not be negative")


@dataclass(frozen=True)
class ExpectedAiMove:
    row: int
    col: int
    color: CellState
    issued_at: float

    def __post_init__(self) -> None:
        validate_coord((self.row, self.col))
        object.__setattr__(self, "color", CellState(self.color))
        if self.color not in (CellState.BLACK, CellState.WHITE):
            raise ValueError("expected AI color must be BLACK or WHITE")

    @property
    def coord(self) -> tuple[int, int]:
        return self.row, self.col


@dataclass(frozen=True)
class AiMoveVerificationResult:
    status: AiMoveVerificationStatus
    terminal: bool
    verified: bool
    expected_move: ExpectedAiMove
    evidence_count: int
    elapsed_ms: float
    candidate_board: BoardSnapshot
    committed_board: BoardSnapshot
    delta: BoardDelta
    reasons: tuple[str, ...]


class AiMoveVerifier:
    """Require repeated visual proof; a lower-controller DONE is insufficient."""

    def __init__(self, config: AiMoveVerificationConfig) -> None:
        config.validate()
        self.config = config
        self._expected: ExpectedAiMove | None = None
        self._before: BoardSnapshot | None = None
        self._evidence_status: AiMoveVerificationStatus | None = None
        self._evidence_count = 0
        self._terminal_result: AiMoveVerificationResult | None = None

    @property
    def active(self) -> bool:
        return self._expected is not None and self._terminal_result is None

    def start(self, expected_move: ExpectedAiMove, before_board: BoardSnapshot) -> None:
        if before_board.at(*expected_move.coord) != CellState.EMPTY:
            raise ValueError("AI_VERIFY_TARGET_NOT_EMPTY_BEFORE_COMMAND")
        if before_board.has_unknown:
            raise ValueError("AI_VERIFY_BEFORE_BOARD_CONTAINS_UNKNOWN")
        self._expected = expected_move
        self._before = before_board
        self._evidence_status = None
        self._evidence_count = 0
        self._terminal_result = None

    def observe(
        self,
        candidate: BoardSnapshot,
        observations: Sequence[CellObservation] | None = None,
        *,
        board_stable: bool = True,
        board_occluded: bool = False,
        observed_at: float | None = None,
    ) -> AiMoveVerificationResult:
        if self._expected is None or self._before is None:
            raise RuntimeError("AI_VERIFY_SESSION_NOT_STARTED")
        if self._terminal_result is not None:
            return self._terminal_result
        timestamp = candidate.captured_at if observed_at is None else observed_at
        elapsed_ms = max(0.0, (timestamp - self._expected.issued_at) * 1000.0)
        delta = BoardDelta.between(self._before, candidate)
        if elapsed_ms >= self.config.timeout_seconds * 1000.0:
            return self._terminal(
                AiMoveVerificationStatus.VERIFY_TIMEOUT,
                candidate,
                delta,
                elapsed_ms,
                "AI_MOVE_VISUAL_VERIFY_TIMEOUT",
            )
        if board_occluded:
            self._reset_evidence()
            return self._result(
                AiMoveVerificationStatus.BOARD_OCCLUDED,
                False,
                False,
                candidate,
                delta,
                elapsed_ms,
                ("BOARD_OCCLUDED_DURING_AI_VERIFY",),
            )
        if (
            not board_stable
            or candidate.count(CellState.UNKNOWN) > self.config.maximum_unknown_cells
        ):
            self._reset_evidence()
            return self._result(
                AiMoveVerificationStatus.WAITING_FOR_STABLE,
                False,
                False,
                candidate,
                delta,
                elapsed_ms,
                ("AI_VERIFY_BOARD_NOT_STABLE",),
            )

        status, reason = self._classify(candidate, delta, observations)
        if status == AiMoveVerificationStatus.WAITING_FOR_STABLE:
            self._reset_evidence()
        elif status == self._evidence_status:
            self._evidence_count += 1
        else:
            self._evidence_status = status
            self._evidence_count = 1

        if (
            status == AiMoveVerificationStatus.VERIFYING
            and self._evidence_count >= self.config.required_consistent_frames
        ):
            return self._terminal(
                AiMoveVerificationStatus.VERIFIED,
                candidate,
                delta,
                elapsed_ms,
                "EXPECTED_AI_MOVE_VISUALLY_CONFIRMED",
                verified=True,
            )
        if (
            status
            in {
                AiMoveVerificationStatus.TARGET_EMPTY,
                AiMoveVerificationStatus.WRONG_COLOR,
                AiMoveVerificationStatus.UNEXPECTED_BOARD_CHANGE,
            }
            and self._evidence_count >= self.config.failure_consistent_frames
        ):
            return self._terminal(status, candidate, delta, elapsed_ms, reason)
        return self._result(
            status,
            False,
            False,
            candidate,
            delta,
            elapsed_ms,
            (reason,),
        )

    def _classify(
        self,
        candidate: BoardSnapshot,
        delta: BoardDelta,
        observations: Sequence[CellObservation] | None,
    ) -> tuple[AiMoveVerificationStatus, str]:
        assert self._expected is not None
        other_changes = [
            change for change in delta.changes if change.coord != self._expected.coord
        ]
        if other_changes:
            return (
                AiMoveVerificationStatus.UNEXPECTED_BOARD_CHANGE,
                "NON_TARGET_CELL_CHANGED",
            )
        target = candidate.at(*self._expected.coord)
        if target == CellState.EMPTY:
            return AiMoveVerificationStatus.TARGET_EMPTY, "AI_TARGET_REMAINS_EMPTY"
        if target != self._expected.color:
            return AiMoveVerificationStatus.WRONG_COLOR, "AI_TARGET_HAS_WRONG_COLOR"
        confidence = candidate.confidence
        if observations is not None:
            by_coord = {item.coord: item for item in observations}
            observation = by_coord.get(self._expected.coord)
            if observation is None or observation.state != self._expected.color:
                return (
                    AiMoveVerificationStatus.WAITING_FOR_STABLE,
                    "AI_TARGET_OBSERVATION_MISSING",
                )
            confidence = observation.confidence
        if confidence < self.config.minimum_target_confidence:
            return (
                AiMoveVerificationStatus.WAITING_FOR_STABLE,
                "AI_TARGET_CONFIDENCE_TOO_LOW",
            )
        return AiMoveVerificationStatus.VERIFYING, "EXPECTED_AI_MOVE_EVIDENCE"

    def _terminal(
        self,
        status: AiMoveVerificationStatus,
        candidate: BoardSnapshot,
        delta: BoardDelta,
        elapsed_ms: float,
        reason: str,
        *,
        verified: bool = False,
    ) -> AiMoveVerificationResult:
        result = self._result(
            status,
            True,
            verified,
            candidate,
            delta,
            elapsed_ms,
            (reason,),
        )
        self._terminal_result = result
        return result

    def _result(
        self,
        status: AiMoveVerificationStatus,
        terminal: bool,
        verified: bool,
        candidate: BoardSnapshot,
        delta: BoardDelta,
        elapsed_ms: float,
        reasons: tuple[str, ...],
    ) -> AiMoveVerificationResult:
        assert self._expected is not None and self._before is not None
        return AiMoveVerificationResult(
            status=status,
            terminal=terminal,
            verified=verified,
            expected_move=self._expected,
            evidence_count=self._evidence_count,
            elapsed_ms=elapsed_ms,
            candidate_board=candidate,
            committed_board=candidate if verified else self._before,
            delta=delta,
            reasons=reasons,
        )

    def _reset_evidence(self) -> None:
        self._evidence_status = None
        self._evidence_count = 0
