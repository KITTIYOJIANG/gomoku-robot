"""Per-cell temporal fusion for safe formal Gomoku board updates."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import json
from pathlib import Path
import time
from typing import Any, Callable, Mapping, Sequence

import numpy as np

from gomoku.domain import BOARD_SIZE, BoardSnapshot, CellObservation, CellState


BoardTransitionGuard = Callable[
    [BoardSnapshot, BoardSnapshot],
    bool | tuple[bool, str],
]


@dataclass(frozen=True)
class TemporalFusionConfig:
    window_size: int = 7
    minimum_consistent_frames: int = 3
    removal_consistent_frames: int = 5
    minimum_vote_ratio: float = 0.65
    minimum_average_confidence: float = 0.60

    @classmethod
    def from_file(cls, path: str | Path) -> "TemporalFusionConfig":
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "TemporalFusionConfig":
        config = cls(
            window_size=int(data.get("window_size", 7)),
            minimum_consistent_frames=int(data.get("minimum_consistent_frames", 3)),
            removal_consistent_frames=int(data.get("removal_consistent_frames", 5)),
            minimum_vote_ratio=float(data.get("minimum_vote_ratio", 0.65)),
            minimum_average_confidence=float(
                data.get("minimum_average_confidence", 0.60)
            ),
        )
        config.validate()
        return config

    def validate(self) -> None:
        if self.window_size < 1:
            raise ValueError("window_size must be positive")
        if not 1 <= self.minimum_consistent_frames <= self.window_size:
            raise ValueError("minimum_consistent_frames must fit in window_size")
        if not self.minimum_consistent_frames <= self.removal_consistent_frames <= self.window_size:
            raise ValueError("removal_consistent_frames must fit in window_size")
        for name, value in (
            ("minimum_vote_ratio", self.minimum_vote_ratio),
            ("minimum_average_confidence", self.minimum_average_confidence),
        ):
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be in [0,1]")


@dataclass(frozen=True)
class TemporalCellStatus:
    coord: tuple[int, int]
    raw_state: CellState
    stable_state: CellState
    confidence: float
    stable_count: int
    last_change_time: float | None
    vote_ratio: float
    average_confidence: float
    valid_sample_count: int
    unknown_sample_count: int


@dataclass(frozen=True)
class TemporalFusionResult:
    stable_snapshot: BoardSnapshot
    cell_statuses: tuple[TemporalCellStatus, ...]
    updated_coords: tuple[tuple[int, int], ...]
    held: bool
    reason: str
    warnings: tuple[str, ...]
    arm_busy: bool
    recovery_pending: bool

    def cell(self, row: int, col: int) -> TemporalCellStatus:
        return self.cell_statuses[row * BOARD_SIZE + col]


@dataclass
class _Vote:
    state: CellState
    ratio: float
    average_confidence: float
    count: int
    consecutive_count: int
    unknown_count: int


@dataclass
class _CellTracker:
    history: deque[CellObservation]
    raw_state: CellState = CellState.UNKNOWN
    stable_state: CellState = CellState.UNKNOWN
    confidence: float = 0.0
    stable_count: int = 0
    last_change_time: float | None = None
    vote: _Vote | None = None


class TemporalBoardFusion:
    """Fuse noisy frame classifications without exposing one-frame changes."""

    def __init__(
        self,
        config: TemporalFusionConfig,
        *,
        initial_snapshot: BoardSnapshot | None = None,
        transition_guard: BoardTransitionGuard | None = None,
    ) -> None:
        config.validate()
        self.config = config
        self.transition_guard = transition_guard
        initial = initial_snapshot or BoardSnapshot.from_rows(
            [[CellState.UNKNOWN for _ in range(BOARD_SIZE)] for _ in range(BOARD_SIZE)]
        )
        self._trackers = {
            (row, col): _CellTracker(
                history=deque(maxlen=config.window_size),
                stable_state=initial.at(row, col),
                confidence=initial.confidence if initial.at(row, col) != CellState.UNKNOWN else 0.0,
                last_change_time=initial.captured_at,
            )
            for row in range(BOARD_SIZE)
            for col in range(BOARD_SIZE)
        }
        self._stable_snapshot = initial
        self._arm_busy = False
        self._recovery_pending = False

    @property
    def stable_snapshot(self) -> BoardSnapshot:
        return self._stable_snapshot

    @property
    def arm_busy(self) -> bool:
        return self._arm_busy

    @property
    def recovery_pending(self) -> bool:
        return self._recovery_pending

    def set_arm_busy(self, busy: bool) -> None:
        busy = bool(busy)
        if self._arm_busy and not busy:
            self._clear_histories()
            self._recovery_pending = True
        self._arm_busy = busy

    def reset(self, snapshot: BoardSnapshot | None = None) -> None:
        replacement = snapshot or BoardSnapshot.from_rows(
            [[CellState.UNKNOWN for _ in range(BOARD_SIZE)] for _ in range(BOARD_SIZE)]
        )
        self._stable_snapshot = replacement
        for coord, tracker in self._trackers.items():
            tracker.history.clear()
            tracker.raw_state = CellState.UNKNOWN
            tracker.stable_state = replacement.at(*coord)
            tracker.confidence = (
                replacement.confidence
                if tracker.stable_state != CellState.UNKNOWN
                else 0.0
            )
            tracker.stable_count = 0
            tracker.last_change_time = replacement.captured_at
            tracker.vote = None
        self._recovery_pending = False

    def update(
        self,
        snapshot: BoardSnapshot,
        observations: Sequence[CellObservation] | None = None,
        *,
        board_valid: bool = True,
        occluded: bool = False,
        transition_guard: BoardTransitionGuard | None = None,
    ) -> TemporalFusionResult:
        observation_map = self._normalize_observations(snapshot, observations)
        for coord, observation in observation_map.items():
            self._trackers[coord].raw_state = observation.state

        if self._arm_busy:
            return self._result(True, "ARM_BUSY", ("TEMPORAL_ARM_BUSY",))
        if occluded:
            return self._result(True, "OCCLUDED", ("TEMPORAL_OCCLUDED",))
        if not board_valid:
            return self._result(True, "BOARD_INVALID", ("TEMPORAL_BOARD_INVALID",))

        for coord, observation in observation_map.items():
            tracker = self._trackers[coord]
            tracker.history.append(observation)
            tracker.vote = self._vote(tracker)

        candidates: dict[tuple[int, int], _Vote] = {}
        for coord, tracker in self._trackers.items():
            vote = tracker.vote
            if vote is None:
                continue
            required = self.config.minimum_consistent_frames
            if tracker.stable_state in (CellState.BLACK, CellState.WHITE) and vote.state == CellState.EMPTY:
                required = self.config.removal_consistent_frames
            if (
                vote.count >= required
                and vote.consecutive_count >= required
                and vote.ratio >= self.config.minimum_vote_ratio
                and vote.average_confidence >= self.config.minimum_average_confidence
            ):
                candidates[coord] = vote

        if self._recovery_pending and len(candidates) != BOARD_SIZE * BOARD_SIZE:
            return self._result(True, "ARM_RECOVERY_WARMUP", ("TEMPORAL_RECOVERY_PENDING",))

        rows = [list(row) for row in self._stable_snapshot.cells]
        changed: list[tuple[int, int]] = []
        for coord, vote in candidates.items():
            row, col = coord
            if rows[row][col] != vote.state:
                rows[row][col] = vote.state
                changed.append(coord)
        proposed = BoardSnapshot.from_rows(
            rows,
            captured_at=snapshot.captured_at,
            confidence=self._proposed_confidence(candidates),
            frame_id=snapshot.frame_id,
        )

        guard = transition_guard or self.transition_guard
        if changed and guard is not None:
            accepted, reason = _run_guard(guard, self._stable_snapshot, proposed)
            if not accepted:
                return self._result(True, reason or "TRANSITION_REJECTED", ("TEMPORAL_TRANSITION_REJECTED",))

        changed_set = set(changed)
        for coord, vote in candidates.items():
            tracker = self._trackers[coord]
            tracker.stable_count = vote.consecutive_count
            tracker.confidence = vote.average_confidence
            if coord in changed_set:
                tracker.stable_state = vote.state
                tracker.last_change_time = snapshot.captured_at
        self._stable_snapshot = proposed
        if self._recovery_pending:
            self._recovery_pending = False
        return self._result(False, "UPDATED" if changed else "STABLE", (), changed)

    def _normalize_observations(
        self,
        snapshot: BoardSnapshot,
        observations: Sequence[CellObservation] | None,
    ) -> dict[tuple[int, int], CellObservation]:
        if observations is None:
            observations = tuple(
                CellObservation(
                    (row, col),
                    snapshot.at(row, col),
                    snapshot.confidence,
                    {},
                )
                for row in range(BOARD_SIZE)
                for col in range(BOARD_SIZE)
            )
        result = {observation.coord: observation for observation in observations}
        if len(observations) != BOARD_SIZE * BOARD_SIZE or len(result) != BOARD_SIZE * BOARD_SIZE:
            raise ValueError("TEMPORAL_OBSERVATIONS_MUST_COVER_225_UNIQUE_CELLS")
        for row in range(BOARD_SIZE):
            for col in range(BOARD_SIZE):
                if (row, col) not in result:
                    raise ValueError("TEMPORAL_OBSERVATIONS_MUST_COVER_225_UNIQUE_CELLS")
                if result[(row, col)].state != snapshot.at(row, col):
                    raise ValueError(f"TEMPORAL_OBSERVATION_SNAPSHOT_MISMATCH:{row},{col}")
        return result

    def _vote(self, tracker: _CellTracker) -> _Vote | None:
        valid = [item for item in tracker.history if item.state != CellState.UNKNOWN]
        unknown_count = len(tracker.history) - len(valid)
        if not valid:
            return None
        weights = {state: 0.0 for state in (CellState.EMPTY, CellState.BLACK, CellState.WHITE)}
        for item in valid:
            weights[item.state] += item.confidence
        winner = max(weights, key=lambda state: (weights[state], -int(state)))
        winner_samples = [item for item in valid if item.state == winner]
        total_weight = sum(weights.values())
        ratio = weights[winner] / total_weight if total_weight > 0.0 else 0.0
        consecutive = 0
        for item in reversed(tracker.history):
            if item.state == CellState.UNKNOWN:
                continue
            if item.state != winner:
                break
            consecutive += 1
        return _Vote(
            state=winner,
            ratio=float(ratio),
            average_confidence=float(np.mean([item.confidence for item in winner_samples])),
            count=len(winner_samples),
            consecutive_count=consecutive,
            unknown_count=unknown_count,
        )

    def _proposed_confidence(self, candidates: Mapping[tuple[int, int], _Vote]) -> float:
        confidences = []
        for coord, tracker in self._trackers.items():
            vote = candidates.get(coord)
            confidences.append(vote.average_confidence if vote is not None else tracker.confidence)
        return float(np.mean(confidences))

    def _result(
        self,
        held: bool,
        reason: str,
        warnings: tuple[str, ...],
        changed: Sequence[tuple[int, int]] = (),
    ) -> TemporalFusionResult:
        statuses = []
        for coord, tracker in self._trackers.items():
            vote = tracker.vote
            statuses.append(
                TemporalCellStatus(
                    coord=coord,
                    raw_state=tracker.raw_state,
                    stable_state=tracker.stable_state,
                    confidence=tracker.confidence,
                    stable_count=tracker.stable_count,
                    last_change_time=tracker.last_change_time,
                    vote_ratio=0.0 if vote is None else vote.ratio,
                    average_confidence=0.0 if vote is None else vote.average_confidence,
                    valid_sample_count=0 if vote is None else vote.count,
                    unknown_sample_count=(
                        len(tracker.history) if vote is None else vote.unknown_count
                    ),
                )
            )
        return TemporalFusionResult(
            stable_snapshot=self._stable_snapshot,
            cell_statuses=tuple(statuses),
            updated_coords=tuple(changed),
            held=held,
            reason=reason,
            warnings=warnings,
            arm_busy=self._arm_busy,
            recovery_pending=self._recovery_pending,
        )

    def _clear_histories(self) -> None:
        for tracker in self._trackers.values():
            tracker.history.clear()
            tracker.vote = None
            tracker.stable_count = 0


def _run_guard(
    guard: BoardTransitionGuard,
    before: BoardSnapshot,
    proposed: BoardSnapshot,
) -> tuple[bool, str]:
    result = guard(before, proposed)
    if isinstance(result, tuple):
        return bool(result[0]), str(result[1])
    return bool(result), ""
