"""AI and high-level robot interface contracts for the upper host."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import time
import uuid
from typing import Protocol

from .board import Coord, validate_coord


@dataclass(frozen=True)
class MoveResult:
    """Standard result returned by any Gomoku AI implementation."""

    move: Coord | None
    ok: bool
    reason: str
    elapsed_ms: float
    score: float | None = None

    def __post_init__(self) -> None:
        if self.move is not None:
            validate_coord(self.move)
        if self.elapsed_ms < 0:
            raise ValueError("elapsed_ms must not be negative")
        if self.ok and self.move is None:
            raise ValueError("a successful AI result must contain a move")
        if not self.reason.strip():
            raise ValueError("AI result reason must not be empty")

    @property
    def valid(self) -> bool:
        return self.ok

    @property
    def row(self) -> int | None:
        return None if self.move is None else self.move[0]

    @property
    def col(self) -> int | None:
        return None if self.move is None else self.move[1]


class ArmCommandType(str, Enum):
    PLACE_STONE = "PLACE_STONE"
    PICK_PLACE = "PICK_PLACE"
    HOME = "HOME"
    OBSERVE = "OBSERVE"
    STOP = "STOP"
    STATUS = "STATUS"


@dataclass(frozen=True)
class ArmCommand:
    """High-level command; servo/PWM details must stay below this boundary."""

    command_type: ArmCommandType
    target: Coord | None = None
    command_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_type", ArmCommandType(self.command_type))
        needs_target = self.command_type in {
            ArmCommandType.PLACE_STONE,
            ArmCommandType.PICK_PLACE,
        }
        if needs_target and self.target is None:
            raise ValueError(f"{self.command_type.value} requires a board target")
        if self.target is not None:
            validate_coord(self.target)
        if not self.command_id:
            raise ValueError("arm command_id must not be empty")

    @property
    def sequence(self) -> str:
        return self.command_id

    @property
    def row(self) -> int | None:
        return None if self.target is None else self.target[0]

    @property
    def col(self) -> int | None:
        return None if self.target is None else self.target[1]


class ArmResponseStatus(str, Enum):
    ACCEPTED = "ACCEPTED"
    RUNNING = "RUNNING"
    SUCCEEDED = "SUCCEEDED"
    FAILED = "FAILED"
    TIMEOUT = "TIMEOUT"


@dataclass(frozen=True)
class ArmResponse:
    command_id: str
    status: ArmResponseStatus
    message: str = ""
    error_code: str | None = None
    received_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        object.__setattr__(self, "status", ArmResponseStatus(self.status))
        if not self.command_id:
            raise ValueError("arm response command_id must not be empty")

    @property
    def terminal(self) -> bool:
        return self.status in {
            ArmResponseStatus.SUCCEEDED,
            ArmResponseStatus.FAILED,
            ArmResponseStatus.TIMEOUT,
        }

    @property
    def ok(self) -> bool:
        return self.status == ArmResponseStatus.SUCCEEDED

    @property
    def sequence(self) -> str:
        return self.command_id


class ArmTransport(Protocol):
    """Shared high-level boundary for mock and future real transports."""

    def send(self, command: ArmCommand) -> ArmResponse:
        ...

    def poll(self, command_id: str) -> ArmResponse:
        ...
