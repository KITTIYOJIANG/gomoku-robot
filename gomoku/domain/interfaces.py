"""AI and high-level robot interface contracts for the upper host."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import time
import uuid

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


@dataclass(frozen=True)
class ArmCommand:
    """High-level command; servo/PWM details must stay below this boundary."""

    command_type: ArmCommandType
    target: Coord
    command_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    created_at: float = field(default_factory=time.time)

    def __post_init__(self) -> None:
        object.__setattr__(self, "command_type", ArmCommandType(self.command_type))
        validate_coord(self.target)
        if not self.command_id:
            raise ValueError("arm command_id must not be empty")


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
