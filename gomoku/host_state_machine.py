"""Explicit orchestration state machine for the Gomoku robot upper host."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from enum import Enum
import json
from pathlib import Path
import time
from typing import Any, Callable, Mapping, Sequence


class HostState(str, Enum):
    INIT = "INIT"
    CALIBRATION_REQUIRED = "CALIBRATION_REQUIRED"
    OBSERVE = "OBSERVE"
    BOARD_UNSTABLE = "BOARD_UNSTABLE"
    WAIT_HUMAN = "WAIT_HUMAN"
    VALIDATE_HUMAN_MOVE = "VALIDATE_HUMAN_MOVE"
    AI_THINKING = "AI_THINKING"
    AI_MOVE_READY = "AI_MOVE_READY"
    WAIT_ARM_ACK = "WAIT_ARM_ACK"
    ARM_BUSY = "ARM_BUSY"
    VERIFY_AI_MOVE = "VERIFY_AI_MOVE"
    GAME_OVER = "GAME_OVER"
    ERROR = "ERROR"


class HostEvent(str, Enum):
    START = "START"
    CALIBRATION_READY = "CALIBRATION_READY"
    CALIBRATION_LOST = "CALIBRATION_LOST"
    BOARD_READY_HUMAN_TURN = "BOARD_READY_HUMAN_TURN"
    BOARD_READY_AI_TURN = "BOARD_READY_AI_TURN"
    BOARD_UNSTABLE = "BOARD_UNSTABLE"
    HUMAN_CHANGE_DETECTED = "HUMAN_CHANGE_DETECTED"
    HUMAN_MOVE_VALID = "HUMAN_MOVE_VALID"
    HUMAN_MOVE_INVALID = "HUMAN_MOVE_INVALID"
    AI_MOVE_COMPUTED = "AI_MOVE_COMPUTED"
    AI_FAILED = "AI_FAILED"
    ARM_COMMAND_SENT = "ARM_COMMAND_SENT"
    ARM_ACK = "ARM_ACK"
    ARM_DONE = "ARM_DONE"
    ARM_FAILED = "ARM_FAILED"
    AI_MOVE_VERIFIED = "AI_MOVE_VERIFIED"
    AI_MOVE_VERIFY_FAILED = "AI_MOVE_VERIFY_FAILED"
    GAME_FINISHED = "GAME_FINISHED"
    FATAL_ERROR = "FATAL_ERROR"
    RESET = "RESET"


@dataclass(frozen=True)
class HostStateMachineConfig:
    maximum_history: int = 500

    @classmethod
    def from_file(cls, path: str | Path) -> "HostStateMachineConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        config = cls(maximum_history=int(data.get("maximum_history", 500)))
        if config.maximum_history < 1:
            raise ValueError("maximum_history must be positive")
        return config


@dataclass(frozen=True)
class HostTransition:
    sequence: int
    from_state: HostState
    to_state: HostState
    event: HostEvent
    accepted: bool
    reason: str
    timestamp: float
    payload: Mapping[str, Any]


@dataclass(frozen=True)
class HostDispatchResult:
    state: HostState
    accepted: bool
    transition: HostTransition
    arm_busy: bool


TRANSITIONS: dict[tuple[HostState, HostEvent], HostState] = {
    (HostState.CALIBRATION_REQUIRED, HostEvent.CALIBRATION_READY): HostState.OBSERVE,
    (HostState.OBSERVE, HostEvent.BOARD_READY_HUMAN_TURN): HostState.WAIT_HUMAN,
    (HostState.OBSERVE, HostEvent.BOARD_READY_AI_TURN): HostState.AI_THINKING,
    (HostState.OBSERVE, HostEvent.BOARD_UNSTABLE): HostState.BOARD_UNSTABLE,
    (HostState.BOARD_UNSTABLE, HostEvent.BOARD_READY_HUMAN_TURN): HostState.WAIT_HUMAN,
    (HostState.BOARD_UNSTABLE, HostEvent.BOARD_READY_AI_TURN): HostState.AI_THINKING,
    (HostState.WAIT_HUMAN, HostEvent.HUMAN_CHANGE_DETECTED): HostState.VALIDATE_HUMAN_MOVE,
    (HostState.WAIT_HUMAN, HostEvent.BOARD_UNSTABLE): HostState.BOARD_UNSTABLE,
    (HostState.VALIDATE_HUMAN_MOVE, HostEvent.HUMAN_MOVE_VALID): HostState.AI_THINKING,
    (HostState.VALIDATE_HUMAN_MOVE, HostEvent.HUMAN_MOVE_INVALID): HostState.WAIT_HUMAN,
    (HostState.VALIDATE_HUMAN_MOVE, HostEvent.BOARD_UNSTABLE): HostState.BOARD_UNSTABLE,
    (HostState.AI_THINKING, HostEvent.AI_MOVE_COMPUTED): HostState.AI_MOVE_READY,
    (HostState.AI_THINKING, HostEvent.AI_FAILED): HostState.ERROR,
    (HostState.AI_MOVE_READY, HostEvent.ARM_COMMAND_SENT): HostState.WAIT_ARM_ACK,
    (HostState.WAIT_ARM_ACK, HostEvent.ARM_ACK): HostState.ARM_BUSY,
    (HostState.WAIT_ARM_ACK, HostEvent.ARM_FAILED): HostState.ERROR,
    (HostState.ARM_BUSY, HostEvent.ARM_DONE): HostState.VERIFY_AI_MOVE,
    (HostState.ARM_BUSY, HostEvent.ARM_FAILED): HostState.ERROR,
    (HostState.VERIFY_AI_MOVE, HostEvent.AI_MOVE_VERIFIED): HostState.WAIT_HUMAN,
    (HostState.VERIFY_AI_MOVE, HostEvent.AI_MOVE_VERIFY_FAILED): HostState.ERROR,
}


class HostStateMachine:
    """Reject invalid event order and propagate arm-busy freeze atomically."""

    def __init__(
        self,
        config: HostStateMachineConfig,
        *,
        arm_busy_setters: Sequence[Callable[[bool], None]] = (),
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.config = config
        self.state = HostState.INIT
        self._clock = clock
        self._arm_busy_setters = tuple(arm_busy_setters)
        self._arm_busy = False
        self._sequence = 0
        self._history: deque[HostTransition] = deque(maxlen=config.maximum_history)

    @property
    def arm_busy(self) -> bool:
        return self._arm_busy

    @property
    def history(self) -> tuple[HostTransition, ...]:
        return tuple(self._history)

    def dispatch(
        self,
        event: HostEvent,
        payload: Mapping[str, Any] | None = None,
    ) -> HostDispatchResult:
        event = HostEvent(event)
        data = dict(payload or {})
        source = self.state
        target: HostState | None = None
        reason = "TRANSITION_ACCEPTED"

        if event == HostEvent.RESET:
            target = HostState.INIT
            reason = "RESET"
        elif event == HostEvent.FATAL_ERROR:
            target = HostState.ERROR
            reason = str(data.get("reason", "FATAL_ERROR"))
        elif event == HostEvent.GAME_FINISHED:
            target = HostState.GAME_OVER
            reason = str(data.get("reason", "GAME_FINISHED"))
        elif event == HostEvent.CALIBRATION_LOST:
            target = HostState.CALIBRATION_REQUIRED
            reason = "CALIBRATION_LOST"
        elif source == HostState.INIT and event == HostEvent.START:
            target = (
                HostState.OBSERVE
                if bool(data.get("calibration_ready", False))
                else HostState.CALIBRATION_REQUIRED
            )
            reason = "CALIBRATION_READY" if target == HostState.OBSERVE else "CALIBRATION_REQUIRED"
        else:
            target = TRANSITIONS.get((source, event))

        if target is None:
            transition = self._record(
                source,
                source,
                event,
                False,
                "INVALID_EVENT_FOR_STATE",
                data,
            )
            return HostDispatchResult(self.state, False, transition, self._arm_busy)

        if not self._apply_arm_busy_boundary(source, target):
            self.state = HostState.ERROR
            transition = self._record(
                source,
                HostState.ERROR,
                event,
                False,
                "ARM_BUSY_PROPAGATION_FAILED",
                data,
            )
            return HostDispatchResult(self.state, False, transition, self._arm_busy)

        self.state = target
        transition = self._record(source, target, event, True, reason, data)
        return HostDispatchResult(self.state, True, transition, self._arm_busy)

    def _apply_arm_busy_boundary(self, source: HostState, target: HostState) -> bool:
        desired = target == HostState.ARM_BUSY
        if desired == self._arm_busy:
            return True
        applied: list[Callable[[bool], None]] = []
        try:
            for setter in self._arm_busy_setters:
                setter(desired)
                applied.append(setter)
        except Exception:
            for setter in reversed(applied):
                try:
                    setter(not desired)
                except Exception:
                    pass
            return False
        self._arm_busy = desired
        return True

    def _record(
        self,
        source: HostState,
        target: HostState,
        event: HostEvent,
        accepted: bool,
        reason: str,
        payload: Mapping[str, Any],
    ) -> HostTransition:
        self._sequence += 1
        transition = HostTransition(
            sequence=self._sequence,
            from_state=source,
            to_state=target,
            event=event,
            accepted=accepted,
            reason=reason,
            timestamp=self._clock(),
            payload=dict(payload),
        )
        self._history.append(transition)
        return transition
