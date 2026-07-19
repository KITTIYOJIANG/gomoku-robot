"""Stable domain contracts for the Gomoku robot upper host."""

from .adapters import snapshot_from_legacy_board, snapshot_to_legacy_board
from .ai_move_verification import (
    AiMoveVerificationConfig,
    AiMoveVerificationResult,
    AiMoveVerificationStatus,
    AiMoveVerifier,
    ExpectedAiMove,
)
from .board import (
    BOARD_SIZE,
    BoardDelta,
    BoardSnapshot,
    CellChange,
    CellObservation,
    CellState,
    Coord,
    rows_from_flat,
    validate_coord,
)
from .interfaces import (
    ArmCommand,
    ArmCommandType,
    ArmResponse,
    ArmResponseStatus,
    ArmTransport,
    MoveResult,
)
from .move_validation import (
    FormalBoardVerifier,
    HumanMove,
    MoveEvent,
    MoveValidationConfig,
    MoveValidationResult,
)
from .vision import LocalizationState, VisionBoardResult, VisionReadiness

__all__ = [
    "BOARD_SIZE",
    "AiMoveVerificationConfig",
    "AiMoveVerificationResult",
    "AiMoveVerificationStatus",
    "AiMoveVerifier",
    "ExpectedAiMove",
    "ArmCommand",
    "ArmCommandType",
    "ArmResponse",
    "ArmResponseStatus",
    "ArmTransport",
    "BoardDelta",
    "BoardSnapshot",
    "CellChange",
    "CellObservation",
    "CellState",
    "Coord",
    "LocalizationState",
    "MoveResult",
    "FormalBoardVerifier",
    "HumanMove",
    "MoveEvent",
    "MoveValidationConfig",
    "MoveValidationResult",
    "VisionBoardResult",
    "VisionReadiness",
    "rows_from_flat",
    "snapshot_from_legacy_board",
    "snapshot_to_legacy_board",
    "validate_coord",
]
